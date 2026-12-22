import Foundation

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
        print("\(cases) fixture cases passed")
    }
}
