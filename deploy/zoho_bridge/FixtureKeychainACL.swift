import Foundation
import Security
import LocalAuthentication

// Not linked into the worker. Refuse non-fixture locations and item labels.
let service = "AMHUB-SYNTHETIC-ACL-ONLY"
let adjacent = "AMHUB-SYNTHETIC-ADJACENT"
let account = "fixture@example.com"
let fixtureValue = Data("fictitious-keychain-fixture-only".utf8)
let args = CommandLine.arguments
guard args.count >= 3 else { exit(2) }
let path = URL(fileURLWithPath: args[2]).standardizedFileURL
guard path.lastPathComponent == "amhub-synthetic.keychain-db",
      path.deletingLastPathComponent().lastPathComponent.hasPrefix("amhub-acl-fixture-")
else { exit(2) }
var keychainRef: SecKeychain?
guard SecKeychainOpen(path.path,&keychainRef) == errSecSuccess, let keychain = keychainRef else { exit(3) }

func insert(_ name: String, trusted: [SecTrustedApplication]) -> OSStatus {
    var access: SecAccess?
    guard SecAccessCreate(name as CFString,trusted as CFArray,&access) == errSecSuccess,
          let access else { return errSecInternalComponent }
    let attrs: [String:Any] = [
        kSecClass as String:kSecClassGenericPassword, kSecUseKeychain as String:keychain,
        kSecAttrService as String:name, kSecAttrAccount as String:account,
        kSecValueData as String:fixtureValue, kSecAttrAccess as String:access
    ]
    return SecItemAdd(attrs as CFDictionary,nil)
}

switch args[1] {
case "seed":
    guard args.count == 4 else { exit(2) }
    var candidate: SecTrustedApplication?
    guard SecTrustedApplicationCreateFromPath(args[3],&candidate) == errSecSuccess,
          let candidate,
          insert(service,trusted:[candidate]) == errSecSuccess,
          insert(adjacent,trusted:[]) == errSecSuccess else { exit(4) }
    print("fixture_items_seeded")
case "read", "read-adjacent":
    guard args.count == 3 else { exit(2) }
    // Applies only to this test process. Never enable prompts or approve them.
    SecKeychainSetUserInteractionAllowed(false)
    let auth = LAContext()
    auth.interactionNotAllowed = true
    let query: [String:Any] = [
        kSecClass as String:kSecClassGenericPassword, kSecUseKeychain as String:keychain,
        kSecUseAuthenticationContext as String:auth, kSecReturnData as String:true,
        kSecMatchLimit as String:kSecMatchLimitOne, kSecAttrAccount as String:account,
        kSecAttrService as String:args[1] == "read" ? service : adjacent
    ]
    var result: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary,&result)
    if status == errSecSuccess && (result as? Data) == fixtureValue {
        print("fixture_access_confirmed")
    } else {
        print("fixture_access_denied")
        exit(5)
    }
default: exit(2)
}
