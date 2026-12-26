#!/usr/bin/env bash
# mac/make_signing_identity.sh — run on the build Mac: the self-made code-signing identity "OnQue Mac Build".
#
#   make_signing_identity.sh <key.pem> <cert.pem>   put a given identity in this Mac's build keychain
#   make_signing_identity.sh                        make a new one here (a Mac that builds on its own)
#
# Every SlideQueue build is signed with it, so macOS keeps the permissions granted to SlideQueue (Automation,
# Accessibility, Full Disk Access, Local Network) across updates: they are tied to the signature, and an ad-hoc
# signature changes with every build. No Apple account is needed.
#
# The same identity has to sign on every Mac that ever builds, or people grant those permissions again after an
# update. So `./mac_dev.sh setup` keeps the key and certificate on the PC and hands them to this script; the
# no-argument form makes an identity that exists on this Mac only.
#
# The identity lives in its own keychain, ~/onque-build/keys/onque-build.keychain-db, whose random password is
# kept in ~/onque-build/keys/keychain-pass (readable by this user only, never printed), so builds over SSH can
# unlock it.
set -euo pipefail

NAME="OnQue Mac Build"
HERE=$(cd "$(dirname "$0")" && pwd)
DIR="$HOME/onque-build/keys"
KC="$DIR/onque-build.keychain-db"
PASS_FILE="$DIR/keychain-pass"
KEY_IN=${1:-}
CERT_IN=${2:-}
if [ -n "$KEY_IN" ] && { [ ! -f "$KEY_IN" ] || [ ! -f "$CERT_IN" ]; }; then
  echo "usage: make_signing_identity.sh [<key.pem> <cert.pem>]" >&2
  exit 2
fi

sha1_of() { openssl x509 -in "$1" -noout -fingerprint -sha1 | sed 's/.*=//; s/://g'; }

mkdir -p "$DIR"
chmod 700 "$DIR"
if security find-certificate -c "$NAME" "$KC" >/dev/null 2>&1; then
  HAVE=$(security find-certificate -c "$NAME" -Z "$KC" | awk '/SHA-1 hash/ {print $NF}')
  if [ -z "$CERT_IN" ] || [ "$HAVE" = "$(sha1_of "$CERT_IN")" ]; then
    echo "the \"$NAME\" identity is already in $KC ($HAVE)"
    exit 0
  fi
  echo "this Mac has a different \"$NAME\" identity ($HAVE): replacing it with the one given"
  security delete-keychain "$KC"
fi
if [ ! -f "$PASS_FILE" ]; then
  (umask 077; openssl rand -hex 24 > "$PASS_FILE")
fi
PASS=$(cat "$PASS_FILE")

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
if [ -n "$KEY_IN" ]; then
  (umask 077; cp "$KEY_IN" "$T/key.pem")
  cp "$CERT_IN" "$T/cert.pem"
else
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$HERE/signing-cert.cnf" \
    -keyout "$T/key.pem" -out "$T/cert.pem" 2>/dev/null
fi
P12PASS=$(openssl rand -hex 12)
openssl pkcs12 -export -inkey "$T/key.pem" -in "$T/cert.pem" -name "$NAME" -out "$T/id.p12" \
  -passout "pass:$P12PASS"

if [ ! -f "$KC" ]; then
  security create-keychain -p "$PASS" "$KC"
fi
security set-keychain-settings "$KC"                 # no auto-lock
security unlock-keychain -p "$PASS" "$KC"
security import "$T/id.p12" -k "$KC" -P "$P12PASS" -T /usr/bin/codesign >/dev/null
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$PASS" "$KC" >/dev/null
# add it to this user's keychain search list, keeping the others
EXISTING=$(security list-keychains -d user | tr -d '"' | grep -v "onque-build.keychain" || true)
# shellcheck disable=SC2086
security list-keychains -d user -s "$KC" $EXISTING
cp "$T/cert.pem" "$DIR/onque-mac-build.cert.pem"
echo "put \"$NAME\" in $KC ($(sha1_of "$T/cert.pem"))"
security find-identity -p codesigning "$KC"
