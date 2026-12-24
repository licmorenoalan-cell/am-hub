import Foundation
import CryptoKit

@main enum FixtureCheck {
    static func main() async throws {
        var cases = 0
        for scenario in ["valid", "wrong_account", "wrong_address", "redirect", "scope", "keychain_locked"] {
            var calls = 0
            var keychainReads: [String] = []
            do {
                try await checkRenewal(load: { service in
                    keychainReads.append(service)
                    if scenario == "keychain_locked" { throw BridgeFailure.keychainUnavailable }
                    return service == Binding.refreshService ? "fixture-refresh&+" : "fixture-secret"
                }) { req in
                    calls += 1
                    if calls == 1 {
                        precondition(req.url?.absoluteString == "https://accounts.zoho.com/oauth/v2/token")
                        precondition(req.httpMethod == "POST")
                        let form = String(data: req.httpBody!, encoding: .utf8)!
                        precondition(form.contains("refresh_token=fixture-refresh%26%2B"))
                        if scenario == "redirect" { return (Data(), 302) }
                        if scenario == "scope" {
                            return (Data(#"{"access_token":"fixture-access","scope":"ZohoMail.messages.ALL"}"#.utf8), 200)
                        }
                        return (Data(#"{"access_token":"fixture-access"}"#.utf8), 200)
                    }
                    precondition(calls == 2 && req.httpMethod == "GET")
                    precondition(req.url?.absoluteString == "https://mail.zoho.com/api/accounts")
                    precondition(req.value(forHTTPHeaderField: "Authorization") == "Zoho-oauthtoken fixture-access")
                    let id = scenario == "wrong_account" ? "98765" : Binding.accountID
                    let address = scenario == "wrong_address" ? "other@example.com" : Binding.address
                    return (Data("""
                    {"data":[{"accountId":"\(id)","primaryEmailAddress":"\(address)","mailboxStatus":"enabled"}]}
                    """.utf8), 200)
                }
                precondition(scenario == "valid" && calls == 2)
            } catch let error as BridgeFailure {
                switch scenario {
                case "wrong_account", "wrong_address": precondition(error == .accountMismatch && calls == 2)
                case "redirect", "scope": precondition(error == .renewalUnverified && calls == 1)
                case "keychain_locked": precondition(error == .keychainUnavailable && calls == 0)
                default: throw error
                }
            }
            precondition(keychainReads == (scenario == "keychain_locked"
                ? [Binding.clientSecretService] : [Binding.clientSecretService, Binding.refreshService]))
            cases += 1
        }
        print("\(cases) renewal cases passed")
        try await draftCases()
    }

    static func draftCases() async throws {
        let key = Curve25519.Signing.PrivateKey()
        let now = Date()
        let pdf = Data("%PDF-fixture only".utf8)
        let hash = SHA256.hash(data: pdf).map { String(format:"%02x",$0) }.joined()
        let original: [String:Any] = [
            "purpose":"amhub-fiscal-draft-v1","obligation":String(repeating:"a",count:64),
            "revision":String(repeating:"b",count:64),"expiresAt":Int(now.timeIntervalSince1970)+60,
            "sender":Binding.address,"accountID":Binding.accountID,"recipient":"recipient@example.com",
            "subject":"Fixture","html":"<p>Fixture</p>",
            "pdfs":[["name":"test.pdf","sha256":hash,"bytes":pdf.base64EncodedString()]]
        ]
        func payload(_ fields: [String:Any]) throws -> Data { try JSONSerialization.data(withJSONObject:fields) }
        func grant(_ fields: [String:Any], signed: Data? = nil) throws -> DraftJob {
            let bytes = try payload(fields)
            let signature = try key.signature(for: signed ?? bytes)
            let envelope = try payload(["payload":bytes.base64EncodedString(),
                                        "signature":signature.base64EncodedString()])
            return try DraftJob.validated(envelope,now:now,publicKey:key.publicKey.rawRepresentation)
        }
        for (field,value) in [("recipient","recipient@example.com,other@example.com"),
                              ("sender","other@example.com"),("accountID","999"),
                              ("expiresAt",0), ("pdfs",[["name":"test.pdf","sha256":String(repeating:"0",count:64),
                                                         "bytes":pdf.base64EncodedString()]])] as [(String,Any)] {
            var altered = original
            altered[field] = value
            do { _ = try grant(altered); fatalError("invalid signed grant accepted") }
            catch DraftFailure.approval {}
        }
        var changed = original
        changed["recipient"] = "other@example.com"
        do { _ = try grant(changed,signed:payload(original)); fatalError("tampered grant accepted") }
        catch DraftFailure.approval {}

        let job = try grant(original)
        var blockedStages: [String] = []
        do {
            _ = try await renewableAccess(load: { service in
                if service == Binding.refreshService { throw BridgeFailure.keychainUnavailable }
                return "fixture-only"
            }, stage: { blockedStages.append($0.rawValue) }, request: { _ in
                fatalError("transport reached with a blocked credential")
            })
            fatalError("credential failure ignored")
        } catch BridgeFailure.keychainUnavailable {}
        precondition(blockedStages == ["keychain_client","keychain_refresh"])
        let one = SingleDraftScope(obligation:job.obligation, revision:job.revision,
                                   recipient:job.recipient, contentSeal:job.contentSeal)
        try one.require(job)
        var expiredLater = original
        expiredLater["expiresAt"] = job.expiresAt + 1
        try one.require(grant(expiredLater))
        for (field, value) in [
            ("purpose", "am-hub-ccma-supervised-read-v1"),
            ("recipient", "other@example.com"),
            ("obligation", String(repeating:"c",count:64)),
            ("revision", String(repeating:"d",count:64)),
            ("html", "<p>Other content</p>"),
        ] {
            var different = original
            different[field] = value
            do { try one.require(grant(different)); fatalError("other signed scope accepted") }
            catch DraftFailure.approval {}
        }
        let otherPDF = Data("%PDF-other".utf8)
        var differentPDF = original
        differentPDF["pdfs"] = [["name":"test.pdf", "bytes":otherPDF.base64EncodedString(),
                                 "sha256":SHA256.hash(data:otherPDF).map { String(format:"%02x",$0) }.joined()]]
        do { try one.require(grant(differentPDF)); fatalError("other signed PDF accepted") }
        catch DraftFailure.approval {}
        print("8 exact-scope candidate cases passed")
        let pinned = try payload(original)
        func approval(revoked: Bool = false, expires: Date? = nil) -> DraftApproval {
            DraftApproval(obligation:job.obligation,revision:job.revision,payloadHash:SHA256.hash(data:pinned),
                          agendaRevision:2,scheduledAt:now,validUntil:expires ?? now.addingTimeInterval(120),
                          revoked:revoked)
        }
        for (bytes, intent, agenda, clock) in [
            (try payload(changed),approval(),2,now),
            (pinned,approval(revoked:true),2,now),
            (pinned,approval(),1,now),
            (pinned,approval(),2,now.addingTimeInterval(-1)),
            (pinned,approval(expires:now.addingTimeInterval(30)),2,now)
        ] {
            do {
                _ = try issueDraftEnvelope(bytes,approval:intent,agendaRevision:agenda,now:clock,key:key)
                fatalError("unauthorized wake-up signed")
            } catch DraftFailure.approval {}
        }
        let signed = try issueDraftEnvelope(pinned,approval:approval(),agendaRevision:2,now:now,key:key)
        let approvedJob = try DraftJob.validated(signed,now:now,publicKey:key.publicKey.rawRepresentation)
        precondition(approvedJob.contentSeal == job.contentSeal)
        print("6 scheduled approval cases passed")
        let claimDir = FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:claimDir,withIntermediateDirectories:false,
                                                attributes:[.posixPermissions:0o700])
        defer { try? FileManager.default.removeItem(at:claimDir) }
        let claimDB = claimDir.appendingPathComponent("approval.sqlite").path
        try FixtureApprovalBackend(path:claimDB).seed(pinned,job:job,agenda:2,scheduled:now,
                                                       until:now.addingTimeInterval(120))
        do {
            _ = try FixtureApprovalBackend(path:claimDB).claim(job.obligation,revision:job.revision,
                agenda:2,now:now,key:key,afterInsert:{ throw DraftFailure.journal })
            fatalError("envelope escaped a rolled-back claim")
        } catch DraftFailure.journal {}
        let count = try await withThrowingTaskGroup(of: Bool.self) { group in
            let keyBytes = key.rawRepresentation
            let obligation = job.obligation, revision = job.revision
            for _ in 0..<2 {
                group.addTask {
                    let localKey = try Curve25519.Signing.PrivateKey(rawRepresentation:keyBytes)
                    return try FixtureApprovalBackend(path:claimDB).claim(obligation,revision:revision,
                                                                      agenda:2,now:now,key:localKey) != nil
                }
            }
            var winners = 0
            for try await accepted in group { if accepted { winners += 1 } }
            return winners
        }
        precondition(count == 1)
        let restarted = try FixtureApprovalBackend(path:claimDB).claim(job.obligation,
            revision:job.revision,agenda:2,now:now,key:key)
        precondition(restarted == nil)
        try FixtureApprovalBackend(path:claimDB).revoke(job.obligation)
        do {
            _ = try FixtureApprovalBackend(path:claimDB).claim(job.obligation,revision:job.revision,
                                                               agenda:2,now:now,key:key)
            fatalError("revoked claim accepted")
        } catch DraftFailure.approval {}
        print("4 transactional claim cases passed")
        for scenario in ["valid","wrapped","uncertain","wrong_pdf","wrong_readback_recipient","wrong_html"] {
            let dir = FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
                .appendingPathComponent(UUID().uuidString)
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false,
                                                    attributes:[.posixPermissions:0o700])
            defer { try? FileManager.default.removeItem(at:dir) }
            let path = dir.appendingPathComponent("journal").path
            let approvalsPath = dir.appendingPathComponent("approvals").path
            try FixtureApprovalBackend(path:approvalsPath).seed(pinned, job:job, agenda:2,
                scheduled:now,until:now.addingTimeInterval(120))
            var uploads = 0, saves = 0
            func transport(_ req: URLRequest) async throws -> (Data,Int) {
                let url = req.url!
                func reply(_ data: Any) throws -> (Data,Int) { (try payload(["data":data]),200) }
                switch (req.httpMethod!,url.host!,url.path) {
                case ("POST","accounts.zoho.com","/oauth/v2/token"):
                    return (Data(#"{"access_token":"fixture-access"}"#.utf8),200)
                case ("GET","mail.zoho.com","/api/accounts"):
                    return try reply([["accountId":Binding.accountID,"primaryEmailAddress":Binding.address,
                                       "mailboxStatus":"enabled"]])
                case ("GET","mail.zoho.com","/api/accounts/12345/folders"):
                    return try reply([["folderId":"33","folderType":"Drafts"]])
                case ("POST","mail.zoho.com","/api/accounts/12345/messages/attachments"):
                    uploads += 1
                    precondition(url.query == "uploadType=multipart&isInline=false"
                                 && req.httpBody?.range(of:pdf) != nil)
                    return try reply([["attachmentName":"test.pdf","attachmentPath":"/Mail/test.pdf","storeName":"22"]])
                case ("POST","mail.zoho.com","/api/accounts/12345/messages"):
                    saves += 1
                    let sent = try JSONSerialization.jsonObject(with:req.httpBody!) as! [String:Any]
                    precondition(sent["mode"] as? String == "draft" && sent["fromAddress"] as? String == job.sender
                        && sent["toAddress"] as? String == job.recipient && sent["ccAddress"] == nil && sent["bccAddress"] == nil)
                    if scenario == "uncertain" { throw URLError(.timedOut) }
                    return try reply(["messageId":"42"])
                case ("GET","mail.zoho.com","/api/accounts/12345/folders/33/messages/42/details"):
                    let winner = scenario == "wrong_readback_recipient" ? "other@example.com" : job.recipient
                    return try reply(["messageId":"42","folderId":"33","subject":job.subject,
                                      "toAddress":winner,"fromAddress":job.sender])
                case ("GET","mail.zoho.com","/api/accounts/12345/folders/33/messages/42/attachmentinfo"):
                    return try reply(["attachments":[["attachmentName":"test.pdf","attachmentId":"89"]]])
                case ("GET","mail.zoho.com","/api/accounts/12345/folders/33/messages/42/attachments/89"):
                    return (scenario == "wrong_pdf" ? Data(repeating:0,count:pdf.count) : pdf,200)
                case ("GET","mail.zoho.com","/api/accounts/12345/folders/33/messages/42/content"):
                    return try reply(["content":scenario == "wrapped" ? "<div>"+job.html+"</div>"
                        : scenario == "wrong_html" ? job.html+"<p>Additional text</p>" : job.html])
                default: fatalError("unexpected transport operation")
                }
            }
            for _ in 0..<2 {
                do {
                    let envelope = try FixtureApprovalBackend(path:approvalsPath).authorize(job.obligation,
                        revision:job.revision,agenda:2,now:now,key:key)
                    let validated = try DraftJob.validated(envelope,now:now,publicKey:key.publicKey.rawRepresentation)
                    try FixtureApprovalBackend(path:approvalsPath).revalidate(validated,agenda:2,now:now,key:key)
                    var stages: [String] = []
                    let id = try await processDraft(validated,journal:DraftJournal(path:path),
                                                    load:{_ in "fixture-only"},
                                                    stage:{stages.append($0.rawValue)},request:transport)
                    precondition(["valid","wrapped"].contains(scenario) && id == "42")
                    precondition(stages == ["keychain_client","keychain_refresh","oauth_renewal",
                                            "mailbox_identity","drafts_folder","draft_claim",
                                            "readback_details","readback_attachment_list",
                                            "readback_attachment_bytes","readback_content"])
                } catch let error as DraftFailure {
                    precondition(scenario == "uncertain" ? error == .reconcile
                        : !["valid","wrapped"].contains(scenario) && error == .verify,
                        "\(scenario): \(error), uploads=\(uploads), saves=\(saves)")
                }
            }
            precondition(saves == 1 && uploads == 1)
            for (revision, agenda, clock) in [
                (String(repeating:"f",count:64), 2, now),
                (job.revision, 1, now),
                (job.revision, 2, now.addingTimeInterval(121))
            ] {
                do {
                    _ = try FixtureApprovalBackend(path:approvalsPath).authorize(job.obligation,
                        revision:revision,agenda:agenda,now:clock,key:key)
                    fatalError("invalid backend order authorized")
                } catch DraftFailure.approval {}
            }
            try FixtureApprovalBackend(path:approvalsPath).revoke(job.obligation)
            do {
                try FixtureApprovalBackend(path:approvalsPath).revalidate(job,agenda:2,now:now,key:key)
                fatalError("previously signed order accepted after durable revocation")
            } catch DraftFailure.approval {}
            do {
                _ = try await processDraft(grant(changed),journal:DraftJournal(path:path),
                                           load:{_ in "fixture-only"},request:transport)
                fatalError("second recipient accepted for same obligation")
            } catch DraftFailure.conflict {}
        }
        print("10 draft fixture cases passed")
    }
}
