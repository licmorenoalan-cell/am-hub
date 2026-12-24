import Foundation
import CryptoKit
import SQLite3
import Darwin

enum DraftFailure: String, Error {
    case disabled = "draft_disabled"
    case approval = "draft_approval_invalid"
    case journal = "draft_journal_unavailable"
    case conflict = "draft_revision_conflict"
    case reconcile = "draft_needs_manual_reconciliation"
    case verify = "draft_readback_unverified"
}

private func matches(_ s: String, _ pattern: String) -> Bool {
    s.range(of: pattern, options: .regularExpression) != nil
}

private func digest(_ bytes: Data) -> String {
    SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
}

private struct Envelope: Decodable {
    let payload: Data
    let signature: Data
}

struct DraftJob: Decodable {
    struct PDF: Decodable {
        let name: String
        let sha256: String
        let bytes: Data
    }
    let purpose: String
    let obligation: String
    let revision: String
    let expiresAt: Int
    let sender: String
    let accountID: String
    let recipient: String
    let subject: String
    let html: String
    let pdfs: [PDF]
    static let inputLimit = 40 * 1024 * 1024

    static func validated(_ input: Data, now: Date, publicKey: Data) throws -> Self {
        let decoder = JSONDecoder()
        guard input.count <= inputLimit,
              let envelope = try? decoder.decode(Envelope.self, from: input),
              let key = try? Curve25519.Signing.PublicKey(rawRepresentation: publicKey),
              key.isValidSignature(envelope.signature, for: envelope.payload)
        else { throw DraftFailure.approval }
        return try reviewedPayload(envelope.payload, now: now)
    }

    // The supervised candidate embeds its only admissible payload in its
    // hash-approved executable. Never pass stdin to this API.
    static func reviewedPayload(_ payload: Data, now: Date) throws -> Self {
        guard payload.count <= inputLimit, let job = try? JSONDecoder().decode(Self.self, from: payload)
        else { throw DraftFailure.approval }
        let nowSeconds = now.timeIntervalSince1970
        guard job.purpose == "amhub-fiscal-draft-v1",
              matches(job.obligation, #"\A[0-9a-f]{64}\z"#), matches(job.revision, #"\A[0-9a-f]{64}\z"#),
              Double(job.expiresAt) > nowSeconds, Double(job.expiresAt) <= nowSeconds + 900,
              job.sender == Binding.address, job.accountID == Binding.accountID,
              matches(job.accountID, #"\A[0-9]{1,24}\z"#),
              matches(job.recipient, #"\A[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\z"#),
              (1...254).contains(job.recipient.utf8.count),
              (1...240).contains(job.subject.utf8.count), job.subject.rangeOfCharacter(from: .controlCharacters) == nil,
              (1...256_000).contains(job.html.utf8.count),
              (1...10).contains(job.pdfs.count),
              Set(job.pdfs.map { $0.name.lowercased() }).count == job.pdfs.count,
              job.pdfs.allSatisfy({
                  matches($0.name, #"\A[\p{L}0-9 _.-]{1,100}\.pdf\z"#)
                  && $0.bytes.starts(with: Data("%PDF-".utf8)) && $0.bytes.count <= 10 * 1024 * 1024
                  && digest($0.bytes) == $0.sha256
              }), job.pdfs.reduce(0, { $0 + $1.bytes.count }) <= 20 * 1024 * 1024
        else { throw DraftFailure.approval }
        return job
    }

    var contentSeal: String {
        // Signed bytes carry the approver's intent; this second seal pins the
        // actual content across renewed authorizations with a later expiry.
        let tuple: [Any] = [revision, sender, accountID, recipient, subject, html,
                            pdfs.map { [$0.name, $0.sha256] }]
        return digest(try! JSONSerialization.data(withJSONObject: tuple))
    }
}

/// Build-time fence for a single supervised draft. Independent of whichever
/// signer created the envelope; a different signed job still cannot run.
struct SingleDraftScope {
    let obligation: String
    let revision: String
    let recipient: String
    let contentSeal: String

    func require(_ job: DraftJob) throws {
        guard matches(obligation, #"\A[0-9a-f]{64}\z"#),
              matches(revision, #"\A[0-9a-f]{64}\z"#),
              matches(contentSeal, #"\A[0-9a-f]{64}\z"#),
              job.obligation == obligation, job.revision == revision,
              job.recipient == recipient, job.contentSeal == contentSeal
        else { throw DraftFailure.approval }
    }
}

final class DraftJournal {
    private let db: OpaquePointer
    init(path: String) throws {
        let parent = (path as NSString).deletingLastPathComponent
        let canonical = URL(fileURLWithPath: parent).resolvingSymlinksInPath()
            .appendingPathComponent((path as NSString).lastPathComponent).path
        var info = stat()
        guard path.hasPrefix("/"), !parent.isEmpty, lstat(parent, &info) == 0,
              (info.st_mode & S_IFMT) == S_IFDIR, info.st_uid == geteuid(), info.st_mode & 0o077 == 0
        else { throw DraftFailure.journal }
        let fd = open(path, O_RDWR | O_CREAT | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { throw DraftFailure.journal }
        let safe = fstat(fd, &info) == 0 && (info.st_mode & S_IFMT) == S_IFREG
            && info.st_uid == geteuid() && info.st_mode & 0o077 == 0 && info.st_nlink == 1
        close(fd)
        guard safe else { throw DraftFailure.journal }
        var handle: OpaquePointer?
        // Apple SQLite may reject NOFOLLOW for otherwise valid macOS home/tmp
        // paths. The private directory, canonical parent and O_NOFOLLOW file
        // check above are the invariant; no other process may write this dir.
        let result = sqlite3_open_v2(canonical, &handle, SQLITE_OPEN_READWRITE, nil)
        guard result == SQLITE_OK, let handle else {
            if let handle { sqlite3_close(handle) }
            throw DraftFailure.journal
        }
        db = handle
        sqlite3_busy_timeout(db, 5000)
        try sql("PRAGMA synchronous=FULL")
        try sql("CREATE TABLE IF NOT EXISTS claim (obligation TEXT PRIMARY KEY, seal TEXT NOT NULL, message TEXT)")
    }
    deinit { sqlite3_close(db) }

    private func sql(_ command: String) throws {
        guard sqlite3_exec(db,command,nil,nil,nil) == SQLITE_OK else { throw DraftFailure.journal }
    }

    private func query<T>(_ command: String, _ values: [String],
                          _ run: (OpaquePointer) throws -> T) throws -> T {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(db,command,-1,&statement,nil) == SQLITE_OK, let statement
        else { throw DraftFailure.journal }
        defer { sqlite3_finalize(statement) }
        for (i,value) in values.enumerated() {
            guard sqlite3_bind_text(statement,Int32(i+1),value,-1,
                                   unsafeBitCast(-1,to: sqlite3_destructor_type.self)) == SQLITE_OK
            else { throw DraftFailure.journal }
        }
        return try run(statement)
    }

    // Commit before any upload. A crash after a claim can never lead to another POST.
    func claim(_ job: DraftJob) throws -> String? {
        try sql("BEGIN IMMEDIATE")
        do {
            let existing = try query("SELECT seal,message FROM claim WHERE obligation=?", [job.obligation]) { st -> [String]? in
                switch sqlite3_step(st) {
                case SQLITE_DONE: return nil
                case SQLITE_ROW:
                    return (0...1).map { sqlite3_column_text(st,Int32($0)).map { String(cString:$0) } ?? "" }
                default: throw DraftFailure.journal
                }
            }
            if let existing {
                guard existing[0] == job.contentSeal else { throw DraftFailure.conflict }
                guard !existing[1].isEmpty else { throw DraftFailure.reconcile }
                try sql("COMMIT")
                return existing[1]
            }
            try query("INSERT INTO claim VALUES(?,?,NULL)", [job.obligation,job.contentSeal]) {
                guard sqlite3_step($0) == SQLITE_DONE else { throw DraftFailure.journal }
            }
            try sql("COMMIT")
            return nil
        } catch {
            try? sql("ROLLBACK")
            throw error
        }
    }

    func record(_ id: String, _ job: DraftJob) throws {
        try query("UPDATE claim SET message=? WHERE obligation=? AND seal=? AND message IS NULL",
                  [id,job.obligation,job.contentSeal]) {
            guard sqlite3_step($0) == SQLITE_DONE, sqlite3_changes(db) == 1 else { throw DraftFailure.journal }
        }
    }
}

func processDraft(_ job: DraftJob, journal: DraftJournal, load: (String) throws -> String,
                  now: () -> Date = Date.init,
                  stage: (DraftPreflightStage) -> Void = { _ in },
                  request: (URLRequest) async throws -> (Data, Int)) async throws -> String {
    func requireCurrentApproval() throws {
        guard Double(job.expiresAt) > now().timeIntervalSince1970 else { throw DraftFailure.approval }
    }
    try requireCurrentApproval()
    let token = try await renewableAccess(load: load, stage: stage, request: request)
    let base = "https://mail.zoho.com/api/accounts/" + Binding.accountID
    func call(_ path: String, body: Data? = nil, mime: String = "application/json",
              limit: Int = 512_000) async throws -> Data {
        var req = URLRequest(url: URL(string: base + path)!)
        req.setValue("Zoho-oauthtoken " + token, forHTTPHeaderField: "Authorization")
        if let body {
            req.httpMethod = "POST"
            req.httpBody = body
            req.setValue(mime, forHTTPHeaderField: "Content-Type")
        }
        let (data, status) = try await request(req)
        guard (200..<300).contains(status), data.count <= limit else { throw DraftFailure.verify }
        return data
    }
    func unpack(_ bytes: Data) throws -> Any {
        guard let json = (try? JSONSerialization.jsonObject(with: bytes)) as? [String:Any],
              ((json["status"] as? [String:Any])?["code"] as? Int ?? 200) < 300, let data = json["data"]
        else { throw DraftFailure.verify }
        return data
    }
    func number(_ value: Any?) throws -> String {
        let id = (value as? String) ?? (value as? NSNumber)?.stringValue ?? ""
        guard matches(id, #"\A[0-9]{1,24}\z"#) else { throw DraftFailure.verify }
        return id
    }
    stage(.folders)
    let folders = try await unpack(call("/folders")) as? [[String:Any]] ?? []
    let drafts = folders.filter { $0["folderType"] as? String == "Drafts" }
    guard drafts.count == 1 else { throw DraftFailure.verify }
    let folder = try number(drafts[0]["folderId"])
    let message: String
    try requireCurrentApproval()
    stage(.journal)
    if let existing = try journal.claim(job) {
        message = existing
    } else {
        do {
            var refs: [[String:String]] = []
            for pdf in job.pdfs {
                try requireCurrentApproval()
                let boundary = "amhub-" + UUID().uuidString
                var part = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"attach\"; filename=\"\(pdf.name)\"\r\nContent-Type: application/pdf\r\n\r\n".utf8)
                part.append(pdf.bytes)
                part.append(Data("\r\n--\(boundary)--\r\n".utf8))
                let result = try await unpack(call("/messages/attachments?uploadType=multipart&isInline=false",
                                                   body:part, mime:"multipart/form-data; boundary=" + boundary))
                let entries = (result as? [[String:Any]]) ?? (result as? [String:Any]).map { [$0] } ?? []
                guard entries.count == 1 else { throw DraftFailure.verify }
                var ref: [String:String] = [:]
                for field in ["attachmentName","attachmentPath","storeName"] {
                    guard let v = entries[0][field] as? String, (1...1024).contains(v.utf8.count),
                          v.rangeOfCharacter(from:.controlCharacters) == nil else { throw DraftFailure.verify }
                    ref[field] = v
                }
                refs.append(ref)
            }
            let body: [String:Any] = ["mode":"draft", "fromAddress":job.sender, "toAddress":job.recipient,
                                     "subject":job.subject, "mailFormat":"html", "content":job.html, "attachments":refs]
            try requireCurrentApproval()
            let saved = try await unpack(call("/messages",body:JSONSerialization.data(withJSONObject:body))) as? [String:Any]
            message = try number(saved?["messageId"])
            try journal.record(message, job)
        } catch {
            // Even if Zoho created the draft before a timeout, never post again.
            throw DraftFailure.reconcile
        }
    }
    let path = "/folders/" + folder + "/messages/" + (try number(message))
    stage(.details)
    let details = try await unpack(call(path + "/details")) as? [String:Any] ?? [:]
    func address(_ value: Any?, matches expected: String) -> Bool {
        guard let value = value as? String else { return false }
        let raw = value.replacingOccurrences(of: "&lt;", with: "<").replacingOccurrences(of: "&gt;", with: ">")
        if raw == expected { return true }
        let escaped = NSRegularExpression.escapedPattern(for: expected)
        return raw.range(of: #"\A[^<>,;\r\n]*<"# + escaped + #">\z"#,options:.regularExpression) != nil
    }
    guard try number(details["messageId"]) == message, try number(details["folderId"]) == folder,
          details["subject"] as? String == job.subject,
          address(details["toAddress"],matches:job.recipient), address(details["fromAddress"],matches:job.sender),
          ["ccAddress","bccAddress"].allSatisfy({ key in
              details[key] == nil || ["","not provided"].contains((details[key] as? String ?? "?").lowercased())
          })
    else { throw DraftFailure.verify }
    stage(.attachmentList)
    let info = try await unpack(call(path + "/attachmentinfo")) as? [String:Any] ?? [:]
    let attachments = info["attachments"] as? [[String:Any]] ?? []
    guard attachments.count == job.pdfs.count else { throw DraftFailure.verify }
    let names = attachments.compactMap { $0["attachmentName"] as? String }
    guard Set(names) == Set(job.pdfs.map(\.name)) else { throw DraftFailure.verify }
    for pdf in job.pdfs {
        let match = attachments.first { $0["attachmentName"] as? String == pdf.name }
        let ident = try number(match?["attachmentId"])
        stage(.attachmentBytes)
        let got = try await call(path + "/attachments/" + ident,limit:pdf.bytes.count)
        guard got.count == pdf.bytes.count, digest(got) == pdf.sha256 else { throw DraftFailure.verify }
    }
    // The same strict comparison used by the independent readback-only tool.
    stage(.content)
    let content = try await unpack(call(path + "/content")) as? [String:Any]
    guard let observed = content?["content"] as? String,
          matchesReadbackHTML(observed,job.html) else { throw DraftFailure.verify }
    return message
}
