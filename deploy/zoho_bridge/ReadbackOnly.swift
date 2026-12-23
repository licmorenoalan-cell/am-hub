import Foundation
import CryptoKit

enum ReadbackFailure: Error { case scope, transport, metadata, attachments, bytes, html }

struct ExistingDraft {
    let id, sender, subject, name, hash, html: String
}

// Deliberately a restricted, balanced HTML subset, not a browser parser.
// Unknown markup, layout-affecting decoration and malformed wrappers fail closed.
private final class ReviewHTML: NSObject, XMLParserDelegate {
    private static let blocks: Set<String> = ["p","table","thead","tbody","tfoot","tr","th","td",
                                              "ul","ol","li","blockquote","h1","h2","h3","br"]
    private static let inline: Set<String> = ["a","strong","b","em","i","u","span"]
    private var frames: [String] = []
    private var tokens: [[String]] = []
    private var text = ""
    private var rejected = false

    static func canonical(_ input: String) -> [[String]]? {
        guard input.utf8.count <= 256_000,
              input.range(of: #"<!|<\?"#,options:.regularExpression) == nil else { return nil }
        let html = input.replacingOccurrences(of: #"(?i)<br\s*/?>"#, with: "<br/>", options:.regularExpression)
            .replacingOccurrences(of: "&nbsp;",with:"&#160;")
        let delegate = ReviewHTML()
        let parser = XMLParser(data:Data(("<fixture>"+html+"</fixture>").utf8))
        parser.shouldResolveExternalEntities = false
        parser.delegate = delegate
        guard parser.parse(), !delegate.rejected, !delegate.tokens.isEmpty else { return nil }
        return delegate.tokens
    }

    private func flush() {
        let whitespace = #"^[ \t\r\n]+$"#
        if !text.isEmpty {
            // Preserve every non-layout text character, including NBSP and
            // spacing inside a sentence. Only ignore whitespace outside blocks.
            let outside = frames.allSatisfy { ["fixture","div"].contains($0) }
            if !(outside && text.range(of:whitespace,options:.regularExpression) != nil) {
                if outside { rejected = true }
                tokens.append(["text",text])
            }
        }
        text = ""
    }

    func parser(_ parser: XMLParser, foundCharacters string: String) { text += string }
    func parser(_ parser: XMLParser, foundCDATA CDATABlock: Data) { rejected = true }

    func parser(_ parser: XMLParser, didStartElement name: String, namespaceURI: String?,
                qualifiedName: String?, attributes attrs: [String:String]) {
        guard !rejected, frames.count < 80, tokens.count < 20_000 else { rejected = true; parser.abortParsing(); return }
        if name == "span" || name == "div" {
            if name == "div" {
                flush()
                if !frames.allSatisfy({ ["fixture","div"].contains($0) }) { rejected = true }
            }
            for (key,value) in attrs {
                if key == "id" || key == "class" {
                    if value.range(of: #"^[A-Za-z0-9_ -]{1,120}$"#,options:.regularExpression) == nil { rejected = true }
                } else if key == "style" {
                    for declaration in value.split(separator:";") {
                        let pair = declaration.split(separator:":",maxSplits:1).map {
                            $0.trimmingCharacters(in:.whitespacesAndNewlines)
                        }
                        let patterns = ["font-family": #"^[A-Za-z ,'"-]{1,100}$"#,
                                        "font-size": #"^(?:[89]|1[0-9]|2[0-4])(?:pt|px)$"#]
                        if pair.count != 2 ||
                            patterns[pair[0].lowercased()].map({ pair[1].range(of:$0,options:.regularExpression) != nil }) != true {
                            rejected = true
                        }
                    }
                } else { rejected = true }
            }
        } else {
            flush()
            if name == "fixture" && frames.isEmpty {
                if !attrs.isEmpty { rejected = true }
            } else if name == "meta" && frames == ["fixture"] && tokens.isEmpty {
                if attrs != ["content":"text/html;charset=UTF-8"] { rejected = true }
            } else if Self.blocks.contains(name) || Self.inline.contains(name) {
                let keys: Set<String> = name == "a" ? ["href"] :
                    ["th","td"].contains(name) ? ["colspan","rowspan","scope","style"] :
                    name == "table" ? ["style","border","cellpadding","cellspacing"] : []
                if !Set(attrs.keys).isSubset(of:keys) || (name == "a" && attrs["href"] == nil) { rejected = true }
                tokens.append(["start",name] + attrs.sorted(by: { $0.key < $1.key }).flatMap { [$0.key,$0.value] })
            } else { rejected = true }
        }
        frames.append(name)
    }

    func parser(_ parser: XMLParser, didEndElement name: String, namespaceURI: String?, qualifiedName: String?) {
        if name != "span" { flush() }
        if Self.blocks.contains(name) || (Self.inline.contains(name) && name != "span") {
            tokens.append(["end",name])
        }
        frames.removeLast()
    }
}

func matchesReadbackHTML(_ observed: String, _ expected: String) -> Bool {
    if observed.utf8.elementsEqual(expected.utf8) { return true }
    guard let baseline = ReviewHTML.canonical(expected), let remote = ReviewHTML.canonical(observed) else { return false }
    // Compare UTF-8, not Swift String's canonical Unicode equality.
    return baseline.count == remote.count && zip(baseline,remote).allSatisfy { lhs,rhs in
        lhs.count == rhs.count && zip(lhs,rhs).allSatisfy { $0.utf8.elementsEqual($1.utf8) }
    }
}

func readExisting(_ target: ExistingDraft, requestedID: String, token: String,
                  request: (URLRequest) async throws -> (Data, Int)) async throws {
    func numeric(_ s: String) -> Bool { s.range(of: #"\A[0-9]{1,24}\z"#,options:.regularExpression) != nil }
    guard requestedID == target.id, numeric(target.id), numeric(Binding.accountID),
          target.sender == Binding.address else { throw ReadbackFailure.scope }
    let root = "https://mail.zoho.com/api/accounts/" + Binding.accountID
    func get(_ path: String, limit: Int = 256_000) async throws -> Data {
        var q = URLRequest(url: URL(string:root + path)!)
        q.httpMethod = "GET"
        q.setValue("Zoho-oauthtoken " + token,forHTTPHeaderField:"Authorization")
        let (data,status) = try await request(q)
        guard status == 200, data.count <= limit else { throw ReadbackFailure.transport }
        return data
    }
    func value(_ bytes: Data) throws -> Any {
        guard let json = try JSONSerialization.jsonObject(with:bytes) as? [String:Any],
              let data = json["data"] else { throw ReadbackFailure.transport }
        return data
    }
    func address(_ v: Any?) -> Bool {
        guard let raw = (v as? String)?.replacingOccurrences(of:"&lt;",with:"<").replacingOccurrences(of:"&gt;",with:">")
        else { return false }
        let escaped = NSRegularExpression.escapedPattern(for:target.sender)
        return raw == target.sender || raw.range(of:#"\A[^<>,;\r\n]*<"# + escaped + #">\z"#,options:.regularExpression) != nil
    }
    let folders = (try await value(get("/folders"))) as? [[String:Any]] ?? []
    let drafts = folders.filter { $0["folderType"] as? String == "Drafts" }
    guard drafts.count == 1, let folder = drafts[0]["folderId"] as? String, numeric(folder) else { throw ReadbackFailure.metadata }
    let path = "/folders/" + folder + "/messages/" + target.id
    let meta = (try await value(get(path + "/details"))) as? [String:Any] ?? [:]
    guard meta["messageId"] as? String == target.id, meta["folderId"] as? String == folder,
          meta["subject"] as? String == target.subject, address(meta["fromAddress"]), address(meta["toAddress"]),
          ["ccAddress","bccAddress"].allSatisfy({meta[$0] == nil || ["","not provided"].contains((meta[$0] as? String ?? "?").lowercased())})
    else { throw ReadbackFailure.metadata }
    let info = (try await value(get(path + "/attachmentinfo"))) as? [String:Any] ?? [:]
    guard let files = info["attachments"] as? [[String:Any]], files.count == 1,
          files[0]["attachmentName"] as? String == target.name,
          let attachment = files[0]["attachmentId"] as? String, numeric(attachment)
    else { throw ReadbackFailure.attachments }
    let bytes = try await get(path + "/attachments/" + attachment,limit:1024*1024)
    guard SHA256.hash(data:bytes).map({String(format:"%02x",$0)}).joined() == target.hash else { throw ReadbackFailure.bytes }
    let content = (try await value(get(path + "/content"))) as? [String:Any]
    guard let observed = content?["content"] as? String,
          matchesReadbackHTML(observed,target.html) else { throw ReadbackFailure.html }
}

#if READBACK_ONLY
@main enum ReadbackOnly {
    static func main() async {
        guard CommandLine.arguments.count == 1 else { print("readback_scope_invalid"); exit(2) }
        let config=URLSessionConfiguration.ephemeral
        config.httpCookieStorage=nil
        config.urlCredentialStorage=nil
        config.urlCache=nil
        config.timeoutIntervalForResource=20
        let session=URLSession(configuration:config,delegate:NoRedirect(),delegateQueue:nil)
        defer { session.invalidateAndCancel() }
        func wire(_ q: URLRequest) async throws -> (Data,Int) {
            let (bytes,response)=try await session.data(for:q)
            return (bytes,(response as? HTTPURLResponse)?.statusCode ?? 0)
        }
        do {
            let token=try await renewableAccess(load:loadKeychainItem,request:{ q in
                let url=q.url?.absoluteString
                guard (url=="https://accounts.zoho.com/oauth/v2/token" && q.httpMethod=="POST")
                      || (url=="https://mail.zoho.com/api/accounts" && q.httpMethod=="GET")
                else { throw ReadbackFailure.scope }
                return try await wire(q)
            })
            let t=Binding.existing
            try await readExisting(t,requestedID:t.id,token:token,request:{ q in
                guard q.httpMethod=="GET", q.httpBody==nil, q.url?.host=="mail.zoho.com" else { throw ReadbackFailure.scope }
                return try await wire(q)
            })
            print("readback_verified")
        } catch let e as ReadbackFailure {
            print("readback_unverified_" + String(describing:e)); exit(1)
        } catch { print("readback_unverified_access"); exit(1) }
    }
}
#endif
