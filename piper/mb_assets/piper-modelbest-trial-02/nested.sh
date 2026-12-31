#!/bin/bash
# Private nested Niri fixture following the existing attended-voice-02 layout.
set -euo pipefail
ulimit -c 0
umask 077
cd "$(dirname "$0")"
test "$(df -B1 --output=avail . | tail -1)" -gt $((32*1024**3 + 10*1024**2))
r=$(mktemp -d /dev/shm/voice-qa.XXXXXXXX)
cleanup(){ case "$r" in /dev/shm/voice-qa.????????) find "$r" -depth -delete ;; esac; }
trap cleanup EXIT
mkdir -p "$r/home/.local/share/swoopr/.venv/bin"
cat >"$r/home/.local/share/swoopr/.venv/bin/python" <<'END'
#!/bin/sh
set -eu
test "$#" = 3 && test "$1" = -IB && test "$2" = "$C/panel.py" && test "$3" = --muted || exit 40
exec /usr/bin/python3 -IB "$Q/$FIXTURE" "$2" "$3"
END
chmod 700 "$r/home/.local/share/swoopr/.venv/bin/python"
printf 'animations { off; }\nwindow-rule { open-floating false; }\n' >"$r/niri.kdl"
c="$(realpath ../piper-unified-07)"
(cd "$c"; sha256sum -c CORE.SHA256SUMS)
sha256sum "$c"/{piper,panel.py,permit,main.blood} one_focus.py nested.sh ../piper-minicpm-offline-01/inner.sh > "$r/manifest"
cat "$r/manifest"
env -i SOAK="${SOAK:-no}" FIXTURE=one_focus.py Q="$PWD" C="$c" PATH=/usr/bin:/bin HOME="$r/home" LANG=C.UTF-8 USER=piper LOGNAME=piper R="$r" XDG_SESSION_TYPE=wayland NO_AT_BRIDGE=1 LIBGL_ALWAYS_SOFTWARE=1 timeout --foreground -k 2 9 unshare -cn bash -c 'exec 9<"$R"; export XDG_RUNTIME_DIR=/proc/$$/fd/9 TMPDIR=/proc/$$/fd/9; dbus-run-session -- bash ../piper-minicpm-offline-01/inner.sh'
sha256sum -c "$r/manifest"
