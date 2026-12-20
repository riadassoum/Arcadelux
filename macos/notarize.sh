#!/bin/bash
# Notarizes a build of the app with Apple and staples the ticket to it, so
# Gatekeeper opens it on any Mac without a warning, then rebuilds the zip.
#
# This is the one step that needs what only the developer has:
#   - membership of the Apple Developer Program;
#   - a "Developer ID Application" certificate in the login keychain, and the
#     app built with it:
#       python3.12 macos/build.py --source ~/src/Arcadelux \
#           --sign "Developer ID Application: Your Name (TEAMID)"
#   - notarytool credentials saved in the keychain once (it asks for an
#     app-specific password, made at account.apple.com):
#       xcrun notarytool store-credentials arcadelux --apple-id you@example.com --team-id TEAMID
#
# Usage: notarize.sh macos/dist/Arcadelux.app [keychain-profile]   (profile: arcadelux)

set -euo pipefail

APP=${1:?usage: notarize.sh path/to/Name.app [keychain-profile]}
PROFILE=${2:-arcadelux}
APP=$(cd "$(dirname "$APP")" && pwd)/$(basename "$APP")
NAME=$(basename "$APP" .app)

SIGNATURE=$(codesign -dv "$APP" 2>&1 || true)
if grep -q '^Signature=adhoc' <<<"$SIGNATURE"; then
    echo "error: $APP is signed ad hoc. Apple notarizes only apps signed with a Developer ID:" >&2
    echo "       build it again with --sign \"Developer ID Application: Your Name (TEAMID)\"." >&2
    exit 1
fi
codesign --verify --deep --strict "$APP"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
ditto -c -k --sequesterRsrc --keepParent "$APP" "$WORK/$NAME.zip"

echo "submitting $NAME to Apple's notary service (usually a few minutes)"
# notarytool's own exit status is not relied on: its answer is read either way.
xcrun notarytool submit "$WORK/$NAME.zip" --keychain-profile "$PROFILE" --wait \
    --output-format json > "$WORK/result.json" || true
STATUS=$(plutil -extract status raw "$WORK/result.json" 2>/dev/null || echo "no answer")
ID=$(plutil -extract id raw "$WORK/result.json" 2>/dev/null || true)
[ -n "$ID" ] && echo "submission $ID: $STATUS"
if [ "$STATUS" != "Accepted" ]; then
    echo "error: notarization returned \"$STATUS\"." >&2
    if [ -n "$ID" ]; then
        echo "Apple's log says why:" >&2
        xcrun notarytool log "$ID" --keychain-profile "$PROFILE" >&2 || true
    else
        cat "$WORK/result.json" >&2
    fi
    exit 1
fi

xcrun stapler staple "$APP"
xcrun stapler validate "$APP"
spctl --assess --type execute --verbose=2 "$APP"

VERSION=$(plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist")
ARCH=$(lipo -archs "$APP/Contents/MacOS/$NAME" | tr ' ' '+')
ZIP="$(dirname "$APP")/${NAME// /-}-$VERSION-macOS-$ARCH.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
echo "notarized and stapled: $ZIP"
