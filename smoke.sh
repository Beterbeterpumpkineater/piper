#!/bin/sh
set -eu
test "$(printf 'switch to volume control' | ./piper/permit text yes yes 0 yes)" = volume
test "$(printf 'switch to settings' | ./piper/permit voice yes yes 0 yes)" = settings
if printf 'switch to settings' | ./piper/permit voice no yes 0 yes; then exit 1;fi
test "$(printf 'switch to volume control\n[SKYDIVE TEXT] PIPER T7 open volume control' | ./piper/skydive-intent reply T7)" = 'open volume control'
if printf 'switch to volume control\n[SKYDIVE TEXT] PIPER T7 open settings' | ./piper/skydive-intent reply T7; then exit 1; fi
test "$(printf '%s\n' '{"type":"response.tool_call.done","tool_call_id":"tc_000001","call":{"name":"piper_focus","arguments":{"app":"volume","display":"selected"}}}' | ./piper/mb_assets/piper-minicpm-offline-01/route)" = "$(printf 'tc_000001\topen volume control')"
echo "Piper: six offline checks passed."
