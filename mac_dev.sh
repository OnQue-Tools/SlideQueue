#!/usr/bin/env bash
# mac_dev.sh — SlideQueue's dev loop to the build Mac, run from Git Bash on the PC.
#
# Nothing a build needs lives only on the Mac: any Apple Silicon Mac becomes the build Mac with `new-mac` and
# `setup`, and the signing identity is kept on the PC, so a replaced Mac signs exactly as the last one did.
#
#   ./mac_dev.sh new-mac <user@address>  point the ssh name "onque-mac" at a Mac: shows the Mac's fingerprint to
#                                        check, records it, and says how to let this PC in. Also for a Mac whose
#                                        address changed.
#   ./mac_dev.sh setup                   everything a build needs on that Mac, safe to repeat: uv, Python 3.14, a
#                                        venv, the signing identity, the GUI test runner, the test deck
#   ./mac_dev.sh status                  what that Mac has and what it lacks
#   ./mac_dev.sh identity                make (once) and show the signing identity kept on this PC
#   ./mac_dev.sh sync                    copy this working tree (committed or not) to ~/onque-build/slidequeue
#   ./mac_dev.sh test <file> [names]     sync, then run legacy/<file> [names] on the Mac (over SSH)
#   ./mac_dev.sh gui "<command>"         sync, then run <command> in the Mac's GUI session, from
#                                        ~/onque-build/slidequeue, through ~/onque-build/probe/SQ Runner.app
#                                        (window server + the Apple-event permissions SQ Runner holds);
#                                        $PY in <command> is the venv's python, e.g. gui '$PY legacy/test_x.py'
#   ./mac_dev.sh build                   sync, build and sign on the Mac, fetch the .dmg into installer_output/
#   ./mac_dev.sh lock                    write requirements-mac.lock from the Mac's venv, after a build that was
#                                        tested: the next Mac then gets the same package versions
#
# A bare SSH session can't open windows or send Apple events (macOS blames sshd-keygen-wrapper), hence "gui".
set -euo pipefail

HOST=${SQ_MAC_HOST:-onque-mac}
REMOTE=onque-build/slidequeue          # under the Mac's home folder
VENV=onque-build/slidequeue-venv
HERE=$(cd "$(dirname "$0")" && pwd)
# On the PC, outside the repo: the identity every Mac build is signed with. Keep a copy of this folder safe.
SIGNING=${SQ_MAC_SIGNING_DIR:-$HOME/.onque/mac-signing}
if [ -n "${SQ_SSH_DIR:-}" ]; then      # another ssh folder, for trying new-mac out
  SSH_DIR=$SQ_SSH_DIR
  PC_KEY_NAME=$SSH_DIR/onque_mac_ed25519
else
  SSH_DIR=$HOME/.ssh
  PC_KEY_NAME='~/.ssh/onque_mac_ed25519'
fi
PC_KEY=$SSH_DIR/onque_mac_ed25519

sync() {
  # a fresh copy each time, except the build output (dist/, build/) that build_mac.py leaves there
  ssh "$HOST" "mkdir -p ~/$REMOTE && find ~/$REMOTE -mindepth 1 -maxdepth 1 ! -name dist ! -name build -exec rm -rf {} +"
  (cd "$HERE" && git ls-files -co --exclude-standard -z | tar --null -cf - -T -) \
    | ssh "$HOST" "tar -xf - -C ~/$REMOTE"
}

cert_sha1() { openssl x509 -in "$1" -noout -fingerprint -sha1 | sed 's/.*=//; s/://g'; }

identity() {
  if [ ! -f "$SIGNING/key.pem" ] || [ ! -f "$SIGNING/cert.pem" ]; then
    if [ -e "$SIGNING/key.pem" ] || [ -e "$SIGNING/cert.pem" ]; then
      echo "half an identity in $SIGNING (key.pem and cert.pem belong together): leaving it alone" >&2
      exit 1
    fi
    mkdir -p "$SIGNING"
    chmod 700 "$SIGNING"
    (umask 077; openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$HERE/mac/signing-cert.cnf" \
      -keyout "$SIGNING/key.pem" -out "$SIGNING/cert.pem" 2>/dev/null)
    echo "made the signing identity \"OnQue Mac Build\" in $SIGNING"
    echo "keep a copy of that folder somewhere safe: every Mac build has to be signed with it, or people"
    echo "grant SlideQueue its macOS permissions again after an update"
  fi
  echo "signing identity: $(cert_sha1 "$SIGNING/cert.pem")  ($(openssl x509 -in "$SIGNING/cert.pem" -noout -enddate | sed 's/notAfter=/valid until /'))"
}

push_identity() {
  identity
  ssh "$HOST" 'umask 077; mkdir -p ~/onque-build/keys/incoming; cat > ~/onque-build/keys/incoming/key.pem' < "$SIGNING/key.pem"
  ssh "$HOST" 'cat > ~/onque-build/keys/incoming/cert.pem' < "$SIGNING/cert.pem"
  # the key is only passing through: the Mac keeps it inside its build keychain, not as a file
  ssh "$HOST" "cd ~/onque-build && trap 'rm -rf keys/incoming' EXIT && bash slidequeue/mac/make_signing_identity.sh keys/incoming/key.pem keys/incoming/cert.pem"
}

new_mac() {
  local target=${1:-} want=${2:-} user addr scan got known cfg
  user=${target%@*}
  addr=${target#*@}
  if [ -z "$target" ] || [ "$user" = "$target" ] || [ -z "$user" ] || [ -z "$addr" ]; then
    echo "usage: ./mac_dev.sh new-mac <user@address> [fingerprint]" >&2
    exit 2
  fi
  scan=$(ssh-keyscan -T 6 -t ed25519 "$addr" 2>/dev/null | grep -v '^#' | head -n 1 || true)
  if [ -z "$scan" ]; then
    echo "no answer from $addr: on the Mac, switch on System Settings > General > Sharing > Remote Login" >&2
    exit 1
  fi
  got=$(echo "$scan" | ssh-keygen -lf - | awk '{print $2}')
  known=$(ssh-keygen -F "$HOST" -f "$SSH_DIR/known_hosts" 2>/dev/null | grep -v '^#' | ssh-keygen -lf - 2>/dev/null | awk '{print $2}' || true)
  if [ "$got" = "$known" ]; then
    echo "the same Mac as before ($got)"
  elif [ "$got" != "$want" ]; then
    if [ -n "$want" ]; then
      echo "the Mac at $addr answers with $got, not with the fingerprint given: nothing was changed" >&2
      exit 1
    fi
    cat <<EOF
The Mac at $addr answers with the fingerprint
    $got
Check that it is your Mac: in Terminal on the Mac, run
    ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
If it prints the same fingerprint, run
    ./mac_dev.sh new-mac $target $got
EOF
    exit 0
  fi

  mkdir -p "$SSH_DIR"
  [ -f "$PC_KEY" ] || ssh-keygen -q -t ed25519 -N "" -C onque-build-pc -f "$PC_KEY"
  cat > "$SSH_DIR/onque-mac.conf" <<EOF
# The Mac that builds SlideQueue now. Written by SlideQueue's mac_dev.sh: for another Mac, or a new address,
# run  ./mac_dev.sh new-mac <user@address>  again.
Host $HOST
    HostName $addr
    HostKeyAlias $HOST
    User $user
    IdentityFile $PC_KEY_NAME
    IdentitiesOnly yes
    ServerAliveInterval 30
EOF
  cfg=$SSH_DIR/config
  if ! grep -qsx 'Include onque-mac.conf' "$cfg"; then   # first in the file, so it wins over an older entry
    { echo 'Include onque-mac.conf'; echo; if [ -f "$cfg" ]; then cat "$cfg"; fi; } > "$cfg.new"
    mv "$cfg.new" "$cfg"
  fi
  if [ "$got" != "$known" ]; then
    ssh-keygen -R "$HOST" -f "$SSH_DIR/known_hosts" >/dev/null 2>&1 || true
    echo "$HOST ${scan#* }" >> "$SSH_DIR/known_hosts"
  fi
  echo "\"$HOST\" is now $user at $addr"
  if ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" true 2>/dev/null; then
    echo "this PC can log in. Next:  ./mac_dev.sh setup"
  else
    cat <<EOF
This PC is not let in on that Mac yet. In Terminal on the Mac, paste this one line:

    mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '$(cat "$PC_KEY.pub")' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys

Then:  ./mac_dev.sh setup
EOF
  fi
}

setup() {
  sync
  ssh "$HOST" 'bash -s' <<'EOF'
set -euo pipefail
if [ "$(uname -m)" != arm64 ]; then
  echo "this Mac is not Apple Silicon: SlideQueue for Mac is built for arm64" >&2
  exit 1
fi
B=~/onque-build
UVDIR=$B/tools/uv
if [ ! -x "$UVDIR/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$UVDIR" INSTALLER_NO_MODIFY_PATH=1 sh
fi
"$UVDIR/uv" python install 3.14
rm -rf $B/slidequeue-venv
"$UVDIR/uv" venv --seed --python 3.14 $B/slidequeue-venv
REQ=$B/slidequeue/requirements-mac.lock             # the versions the last tested build used, if recorded
[ -f "$REQ" ] || REQ=$B/slidequeue/requirements-mac.txt
$B/slidequeue-venv/bin/python -m pip install --quiet -r "$REQ"
$B/slidequeue-venv/bin/python -c "import sys, tkinter; print('python', sys.version.split()[0], 'tk', tkinter.TkVersion)"
mkdir -p $B/probe
"$UVDIR/uv" run --quiet --no-project --with python-pptx \
  python $B/slidequeue/mac/make_probe_deck.py $B/probe/probe.pptx $B/probe/probe-rtl.pptx   # each time: the decks follow the script
EOF
  push_identity
  ssh "$HOST" 'bash ~/onque-build/slidequeue/mac/make_gui_runner.sh'
  status
  cat <<'EOF'

Left for whoever sits at the Mac (macOS only takes these from a person, once per Mac):
  - the first `./mac_dev.sh gui` run asks to let "SQ Runner" control PowerPoint, Keynote, System Events
    and Chrome: allow each
  - System Settings > Privacy & Security > Accessibility: add ~/onque-build/probe/SQ Runner.app, switch it on
  - System Settings > Privacy & Security > Full Disk Access: the same app (the tests that choose Keynote's
    screens write Keynote's settings; without it macOS 27 ignores the write and reports success)
  - PowerPoint, Keynote and Chrome installed, each opened once by hand
EOF
}

status() {
  local want=""
  [ ! -f "$SIGNING/cert.pem" ] || want=$(cert_sha1 "$SIGNING/cert.pem")
  ssh "$HOST" "WANT=$want bash -s" <<'EOF'
B=~/onque-build
say() { printf '  %-18s %s\n' "$1" "$2"; }
app() { [ -n "$(mdfind "kMDItemCFBundleIdentifier == '$1'" 2>/dev/null | head -n 1)" ] && echo installed || echo "NOT installed"; }
say "Mac" "$(scutil --get ComputerName 2>/dev/null) ($(uname -m), macOS $(sw_vers -productVersion), user $(whoami))"
if [ -x $B/slidequeue-venv/bin/python ]; then
  say "Python" "$($B/slidequeue-venv/bin/python -c 'import sys; print(sys.version.split()[0])')"
else
  say "Python" "MISSING: ./mac_dev.sh setup"
fi
HAVE=$(security find-certificate -c "OnQue Mac Build" -Z $B/keys/onque-build.keychain-db 2>/dev/null | awk '/SHA-1 hash/ {print $NF}')
if [ -z "$HAVE" ]; then
  say "signing identity" "MISSING: ./mac_dev.sh setup"
elif [ "$HAVE" = "$WANT" ]; then
  say "signing identity" "the PC's ($HAVE)"
else
  say "signing identity" "NOT the PC's ($HAVE): ./mac_dev.sh setup"
fi
[ -d "$B/probe/SQ Runner.app" ] && say "GUI test runner" "there" || say "GUI test runner" "MISSING: ./mac_dev.sh setup"
[ -f $B/probe/probe.pptx ] && say "test deck" "there" || say "test deck" "MISSING: ./mac_dev.sh setup"
say "PowerPoint" "$(app com.microsoft.Powerpoint)"
say "Keynote" "$(app com.apple.Keynote)"
say "Chrome" "$(app com.google.Chrome)"
EOF
}

run_test() {
  local file=$1; shift
  sync
  ssh "$HOST" "cd ~/$REMOTE && ~/$VENV/bin/python legacy/$file $*"
}

gui() {
  local cmd=$1 q status
  sync
  q=${cmd//\\/\\\\}                       # AppleScript string: escape backslashes, then quotes
  q=${q//\"/\\\"}
  ssh "$HOST" "cat > ~/onque-build/probe/job.applescript" <<EOF
do shell script "cd ~/$REMOTE && export PY=~/$VENV/bin/python SQ_GUI=1 && ( $q ) > /tmp/sq-gui.log 2>&1; echo \$?"
EOF
  ssh "$HOST" 'cd ~/onque-build/probe && rm -f result.txt && open -W "SQ Runner.app" && cat /tmp/sq-gui.log'
  status=$(ssh "$HOST" 'tail -n 1 ~/onque-build/probe/result.txt')
  echo "[gui exit $status]"
  [ "$status" = "0" ]
}

build() {
  local version build dmg
  version=$(sed -n 's/^__version__ *= *"\(.*\)".*/\1/p' "$HERE/legacy/version.py")
  build=$(sed -n 's/^BUILD *= *\([0-9][0-9]*\).*/\1/p' "$HERE/legacy/version.py")
  dmg=SlideQueue-$version-build$build-arm64.dmg
  [ "$build" = 0 ] && dmg=SlideQueue-$version-arm64.dmg      # the published build: the version alone
  sync
  ssh "$HOST" "cd ~/$REMOTE && ~/$VENV/bin/python build_mac.py"
  mkdir -p "$HERE/installer_output"
  ssh "$HOST" "cat ~/$REMOTE/dist/$dmg" > "$HERE/installer_output/$dmg"
  echo "fetched installer_output/$dmg ($(($(wc -c < "$HERE/installer_output/$dmg") / 1048576)) MB)"
}

lock() {
  {
    echo "# The package versions of the last tested Mac build: ./mac_dev.sh setup installs these on a new Mac."
    echo "# Written by ./mac_dev.sh lock from the build Mac's venv ($(ssh "$HOST" "~/$VENV/bin/python -c 'import sys, platform; print(\"Python\", sys.version.split()[0], \"on macOS\", platform.mac_ver()[0])'"))."
    ssh "$HOST" "~/$VENV/bin/python -m pip freeze"
  } > "$HERE/requirements-mac.lock.new"
  mv "$HERE/requirements-mac.lock.new" "$HERE/requirements-mac.lock"
  echo "wrote requirements-mac.lock ($(grep -vc '^#' "$HERE/requirements-mac.lock") packages)"
}

case "${1:-}" in
  new-mac)  shift; new_mac "$@" ;;
  setup)    setup ;;
  status)   status ;;
  identity) identity ;;
  sync)     sync ;;
  test)     shift; run_test "$@" ;;
  gui)      shift; gui "$1" ;;
  build)    build ;;
  lock)     lock ;;
  *)        sed -n '2,24p' "$0"; exit 2 ;;
esac
