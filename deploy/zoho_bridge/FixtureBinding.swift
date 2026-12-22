import Foundation
// Deliberately nonoperational; do not install this build.
enum Binding {
    static let keychain = "/nonexistent/am-hub-fixture.keychain-db"
    static let clientID = "fixture-client"
    static let accountID = "12345"
    static let address = "fixture@example.com"
    static let clientSecretService = "fixture client item"
    static let refreshService = "fixture refresh item"
    static let writerEnabled = false
    static let journal = "/nonexistent/am-hub-fixture.sqlite3"
    static let approvalKey = Data()
    #if DRAFT_CANDIDATE
    static let singleDraftScope: SingleDraftScope? = nil
    #endif
}
