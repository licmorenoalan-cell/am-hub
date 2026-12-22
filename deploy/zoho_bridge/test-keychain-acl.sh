#!/usr/bin/env bash
# Disposable Keychain and ad-hoc fixtures only. No system/default ACL changes.
set -euo pipefail
cd "$(dirname "$0")/../.."
testroot=$(mktemp -d "${TMPDIR%/}/amhub-acl-fixture-XXXXXXXX")
testroot=$(cd "$testroot" && pwd -P)
keychain="$testroot/amhub-synthetic.keychain-db"
fixture_password="synthetic-local-test-only"
cleanup() {
  if [[ -f "$keychain" ]]; then /usr/bin/security delete-keychain "$keychain" >/dev/null 2>&1 || true; fi
  for name in trusted untrusted; do
    if [[ -f "$testroot/$name" ]]; then unlink "$testroot/$name"; fi
  done
  rmdir "$testroot" 2>/dev/null || true
}
trap cleanup EXIT

# Work with an explicitly named, unlocked file; never update search/default lists.
/usr/bin/security create-keychain -p "$fixture_password" "$keychain"
/usr/bin/security unlock-keychain -p "$fixture_password" "$keychain"
swiftc deploy/zoho_bridge/FixtureKeychainACL.swift -o "$testroot/trusted"
# Change the embedded identity without using an Apple team or certificate.
cp "$testroot/trusted" "$testroot/untrusted"
/usr/bin/codesign --force --sign - --identifier amhub.fixture.trusted "$testroot/trusted"
/usr/bin/codesign --force --sign - --identifier amhub.fixture.untrusted "$testroot/untrusted"
"$testroot/untrusted" seed "$keychain" "$testroot/trusted"

[[ $(env -i PATH=/usr/bin:/bin "$testroot/trusted" read "$keychain" </dev/null) == fixture_access_confirmed ]]
[[ $("$testroot/trusted" read-adjacent "$keychain" || true) == fixture_access_denied ]]
[[ $("$testroot/untrusted" read "$keychain" || true) == fixture_access_denied ]]
/usr/bin/security lock-keychain "$keychain"
[[ $("$testroot/trusted" read "$keychain" || true) == fixture_access_denied ]]
/usr/bin/security unlock-keychain -p "$fixture_password" "$keychain"
[[ $("$testroot/trusted" read "$keychain") == fixture_access_confirmed ]]
/usr/bin/codesign --force --sign - --identifier amhub.fixture.replaced "$testroot/trusted"
[[ $("$testroot/trusted" read "$keychain" || true) == fixture_access_denied ]]
echo "Scoped fixture passed: noninteractive read; adjacent item, other binary, locked keychain and changed build denied."
