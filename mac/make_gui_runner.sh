#!/usr/bin/env bash
# mac/make_gui_runner.sh — run on the build Mac: ~/onque-build/probe/SQ Runner.app, the small app the GUI tests
# run through (`./mac_dev.sh gui`).
#
# A bare SSH session can't open windows or send Apple events: macOS blames sshd-keygen-wrapper, whose Automation
# switch won't turn on. SQ Runner is a real app in the GUI session, so the permissions are its own (Automation
# for PowerPoint, Keynote and System Events; Accessibility), granted once on screen by whoever sits at the Mac.
# It runs probe/job.applescript and writes what that returns to probe/result.txt; the last line is the exit
# status of the command mac_dev.sh put in the job.
#
# It is signed with the "OnQue Mac Build" identity (mac/make_signing_identity.sh first), so rebuilding it keeps
# those permissions, and it is rebuilt only when its script changes.
set -euo pipefail

NAME="OnQue Mac Build"
BUNDLE_ID="io.onque.sqrunner"
DIR="$HOME/onque-build/probe"
APP="$DIR/SQ Runner.app"
KEYS="$HOME/onque-build/keys"
KC="$KEYS/onque-build.keychain-db"

mkdir -p "$DIR"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
cat > "$T/runner.applescript" <<'SCRIPT'
set probe to (POSIX path of (path to home folder)) & "onque-build/probe/"
try
	set outcome to (run script (POSIX file (probe & "job.applescript"))) as text
on error msg number n
	set outcome to "SQ Runner: " & msg & " (" & n & ")" & linefeed & "1"
end try
do shell script "printf '%s\\n' " & quoted form of outcome & " > " & quoted form of (probe & "result.txt")
SCRIPT

if [ -d "$APP" ] && cmp -s "$T/runner.applescript" "$DIR/runner.applescript" \
   && codesign --verify --deep --strict "$APP" 2>/dev/null \
   && codesign -d -r- "$APP" 2>&1 | grep -q "identifier \"$BUNDLE_ID\""; then
  echo "SQ Runner.app is already there"
  exit 0
fi
if [ ! -f "$KC" ]; then
  echo "no signing keychain: mac/make_signing_identity.sh first" >&2
  exit 1
fi
rm -rf "$APP"
osacompile -o "$APP" "$T/runner.applescript"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier $BUNDLE_ID" "$APP/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string $BUNDLE_ID" "$APP/Contents/Info.plist"
security unlock-keychain -p "$(cat "$KEYS/keychain-pass")" "$KC"
codesign --force --deep --sign "$NAME" --keychain "$KC" "$APP"
codesign --verify --deep --strict "$APP"
cp "$T/runner.applescript" "$DIR/runner.applescript"
echo "made $APP"
