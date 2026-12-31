#!/bin/bash
set -eu
/usr/bin/kwin_wayland --virtual --socket nirishot-outer --width 1100 --height 800 >"$R/outer.log" 2>&1 &
outer=$!
cleanup(){ kill ${inner:+"$inner"} "$outer" 2>/dev/null || true;wait ${inner:+"$inner"} "$outer" 2>/dev/null || true; }
trap cleanup EXIT
for i in $(seq 1 60);do [ -S "$XDG_RUNTIME_DIR/nirishot-outer" ] && break;sleep .1;done
[ -S "$XDG_RUNTIME_DIR/nirishot-outer" ]
export WAYLAND_DISPLAY=nirishot-outer
/usr/bin/niri --config "$R/niri.kdl" -- /usr/bin/bash -c 'printf "%s\n%s\n" "$WAYLAND_DISPLAY" "$NIRI_SOCKET" >"$R/inner.ready"' >"$R/inner.log" 2>&1 &
inner=$!
for i in $(seq 1 100);do [ -s "$R/inner.ready" ] && break;kill -0 "$inner" || break;sleep .1;done
[ -s "$R/inner.ready" ]
mapfile -t envinfo <"$R/inner.ready"
export WAYLAND_DISPLAY="${envinfo[0]}" NIRI_SOCKET="${envinfo[1]}"
[[ "$WAYLAND_DISPLAY" != nirishot-outer && -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" && "$NIRI_SOCKET" == "$XDG_RUNTIME_DIR/"* && -S "$NIRI_SOCKET" ]]
[[ "$HOME" == "$R/home" && "$R" == /dev/shm/voice-qa.* && -x "$HOME/.local/share/swoopr/.venv/bin/python" ]]
"$C/piper" --muted
