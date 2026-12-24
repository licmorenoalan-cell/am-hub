import Foundation
import LocalAuthentication
import Security

// Binding is compiled from a private, nonsecret deployment manifest.
// Credentials never leave the native process except in requests to Zoho.
enum BridgeFailure: String, Error {
    case keychainUnavailable = "keychain_unavailable"
    case renewalUnverified = "renewal_unverified"
    case accountMismatch = "account_mismatch"
}

enum DraftPreflightStage: String {
    case keychainClient = "keychain_client"
    case keychainRefresh = "keychain_refresh"
    case renewal = "oauth_renewal"
    case account = "mailbox_identity"
    case folders = "drafts_folder"
    case journal = "draft_claim"
    case details = "readback_details"
    case attachmentList = "readback_attachment_list"
    case attachmentBytes = "readback_attachment_bytes"
    case content = "readback_content"
}

final class NoRedirect: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

func loadKeychainItem(_ service: String) throws -> String {
    var keychain: SecKeychain?
    guard SecKeychainOpen(Binding.keychain, &keychain) == errSecSuccess,
          let keychain else { throw BridgeFailure.keychainUnavailable }
    let auth = LAContext()
    auth.interactionNotAllowed = true
    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecUseKeychain as String: keychain,
        kSecUseAuthenticationContext as String: auth,
        kSecAttrService as String: service,
        kSecAttrAccount as String: Binding.address,
        kSecMatchLimit as String: kSecMatchLimitOne,
        kSecReturnData as String: true
    ]
    var raw: CFTypeRef?
    guard SecItemCopyMatching(query as CFDictionary, &raw) == errSecSuccess,
          let data = raw as? Data, (8...512).contains(data.count),
          let value = String(data: data, encoding: .utf8), !value.isEmpty
    else { throw BridgeFailure.keychainUnavailable }
    return value
}

private func form(_ fields: [(String, String)]) -> Data {
    let allowed = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~")
    return Data(fields.map { "\($0.0)=\($0.1.addingPercentEncoding(withAllowedCharacters: allowed)!)" }
        .joined(separator: "&").utf8)
}

func checkRenewal(
    load: (String) throws -> String,
    request: (URLRequest) async throws -> (Data, Int)
) async throws {
    _ = try await renewableAccess(load: load, request: request)
}

func renewableAccess(
    load: (String) throws -> String,
    stage: (DraftPreflightStage) -> Void = { _ in },
    request: (URLRequest) async throws -> (Data, Int)
) async throws -> String {
    var renewal = URLRequest(url: URL(string: "https://accounts.zoho.com/oauth/v2/token")!)
    renewal.httpMethod = "POST"
    renewal.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
    stage(.keychainClient)
    let clientSecret = try load(Binding.clientSecretService)
    stage(.keychainRefresh)
    let refreshToken = try load(Binding.refreshService)
    renewal.httpBody = form([
        ("grant_type", "refresh_token"), ("client_id", Binding.clientID),
        ("client_secret", clientSecret),
        ("refresh_token", refreshToken)
    ])
    stage(.renewal)
    let (tokenBody, tokenStatus) = try await request(renewal)
    guard tokenStatus == 200, tokenBody.count <= 64_000,
          let tokenDoc = (try? JSONSerialization.jsonObject(with: tokenBody)) as? [String: Any],
          let token = tokenDoc["access_token"] as? String,
          token.range(of: #"^[A-Za-z0-9._-]{8,512}$"#, options: .regularExpression) != nil
    else { throw BridgeFailure.renewalUnverified }
    if let rawScope = tokenDoc["scope"] {
        guard let scope = rawScope as? String else { throw BridgeFailure.renewalUnverified }
        let reported = Set(scope.split(whereSeparator: { $0 == "," || $0.isWhitespace }).map(String.init))
        guard reported == Set(["ZohoMail.accounts.READ", "ZohoMail.folders.READ",
                               "ZohoMail.messages.READ", "ZohoMail.messages.CREATE"])
        else { throw BridgeFailure.renewalUnverified }
    }

    var lookup = URLRequest(url: URL(string: "https://mail.zoho.com/api/accounts")!)
    lookup.setValue("Zoho-oauthtoken " + token, forHTTPHeaderField: "Authorization")
    stage(.account)
    let (accountBody, accountStatus) = try await request(lookup)
    guard accountStatus == 200, accountBody.count <= 256_000,
          let doc = (try? JSONSerialization.jsonObject(with: accountBody)) as? [String: Any],
          let accounts = doc["data"] as? [[String: Any]]
    else { throw BridgeFailure.accountMismatch }
    let found = accounts.filter { entry in
        let id = (entry["accountId"] as? String) ?? (entry["accountId"] as? NSNumber)?.stringValue
        guard id == Binding.accountID, entry["mailboxStatus"] as? String == "enabled" else { return false }
        if let primary = entry["primaryEmailAddress"] as? String { return primary == Binding.address }
        let addresses = entry["emailAddress"] as? [[String: Any]] ?? []
        return addresses.filter { $0["isPrimary"] as? Bool == true }
            .compactMap { $0["mailId"] as? String } == [Binding.address]
    }
    guard found.count == 1 else { throw BridgeFailure.accountMismatch }
    return token
}

#if !FIXTURE && !READBACK_ONLY
@main enum Bridge {
    static func main() async {
        let operation = CommandLine.arguments.dropFirst()
        #if DRAFT_ONEOFF
        guard operation == ["--create-one-supervised-draft"] else {
            print("unsupported_operation")
            exit(2)
        }
        #elseif DRAFT_CANDIDATE
        guard operation == ["--process-approved-draft"] else {
            print("unsupported_operation")
            exit(2)
        }
        #else
        guard operation == ["--check-renewal"] else {
            print("unsupported_operation")
            exit(2)
        }
        #endif
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.timeoutIntervalForResource = 20
        let session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        do {
            let transport: (URLRequest) async throws -> (Data, Int) = { request in
                let (body, response) = try await session.data(for: request)
                return (body, (response as? HTTPURLResponse)?.statusCode ?? 0)
            }
            if operation == ["--check-renewal"] {
                try await checkRenewal(load: loadKeychainItem, request: transport)
                print("renewal_verified")
            } else {
                #if DRAFT_ONEOFF
                guard Binding.writerEnabled else { throw DraftFailure.disabled }
                let now = Date()
                let timestamp = Int(now.timeIntervalSince1970)
                guard timestamp < Binding.sunset,
                      var payload = (try JSONSerialization.jsonObject(with:Binding.pinnedPayload)) as? [String:Any]
                else { throw DraftFailure.approval }
                payload["expiresAt"] = min(Binding.sunset,timestamp + 900)
                let job = try DraftJob.reviewedPayload(JSONSerialization.data(withJSONObject:payload),now:now)
                guard job.recipient == Binding.address else { throw DraftFailure.approval }
                let journal = try DraftJournal(path:Binding.journal)
                let id = try await processDraft(job,journal:journal,load:loadKeychainItem,stage: { stage in
                    FileHandle.standardError.write(Data(("draft_stage:" + stage.rawValue + "\n").utf8))
                },request:transport)
                print("draft_verified " + id)
                #elseif DRAFT_CANDIDATE
                guard Binding.writerEnabled else { throw DraftFailure.disabled }
                var input = Data()
                while let chunk = try FileHandle.standardInput.read(upToCount: 65_536), !chunk.isEmpty {
                    input.append(chunk)
                    guard input.count <= DraftJob.inputLimit else { throw DraftFailure.approval }
                }
                let job = try DraftJob.validated(input, now: Date(), publicKey: Binding.approvalKey)
                // The candidate can process only the exact separately reviewed draft.
                guard let scope = Binding.singleDraftScope else { throw DraftFailure.disabled }
                try scope.require(job)
                let journal = try DraftJournal(path: Binding.journal)
                let id = try await processDraft(job, journal: journal, load: loadKeychainItem, request: transport)
                print("draft_verified " + id)
                #else
                print("unsupported_operation")
                exit(2)
                #endif
            }
        } catch let failure as BridgeFailure {
            print(failure.rawValue)
            exit(1)
        } catch {
            #if DRAFT_CANDIDATE || DRAFT_ONEOFF
            print((error as? DraftFailure)?.rawValue ?? "draft_unverified")
            #else
            print("renewal_unverified")
            #endif
            exit(1)
        }
    }
}
#endif
