#!/bin/bash
# Runs Arcadelux Platform Check on this Mac, prints its results, and, while
# VoiceOver is on, confirms that VoiceOver itself spoke the app's summary.
#
# Usage: run-checks.sh [APP] [--soundfont FILE.sf2]
#   APP defaults to macos/dist/Arcadelux Platform Check.app
#
# Reading what VoiceOver spoke needs VoiceOver Utility > General > "Allow
# VoiceOver to be controlled with AppleScript", and the first run asks to let
# Terminal control VoiceOver. Without them the speech line says "not confirmed".

set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
APP="$HERE/../dist/Arcadelux Platform Check.app"
if [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; then APP=$1; shift; fi
DATA="$HOME/Library/Application Support/Arcadelux Platform Check"
HEARD=$(mktemp)
trap 'rm -f "$HEARD"' EXIT

rm -f "$DATA/report.json"
POLLER=
if pgrep -qx VoiceOver; then
    ( while :; do
        /usr/bin/osascript -e 'tell application "VoiceOver" to content of last phrase' 2>/dev/null
        sleep 0.2
      done ) > "$HEARD" &
    POLLER=$!
fi

# open starts the app in "/", so a relative --soundfont would not be found: make it absolute.
ARGS=()
while [ $# -gt 0 ]; do
    if [ "$1" = "--soundfont" ] && [ $# -gt 1 ]; then
        ARGS+=("$1" "$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"); shift 2
    else
        ARGS+=("$1"); shift
    fi
done
open -W -n "$APP" --args --selftest "${ARGS[@]+"${ARGS[@]}"}"
if [ -n "$POLLER" ]; then kill "$POLLER" 2>/dev/null; wait "$POLLER" 2>/dev/null; fi

/usr/bin/python3 - "$DATA/report.json" "$HEARD" "$POLLER" <<'EOF'
import json, sys
report_path, heard_path, polled = sys.argv[1:4]
try:
    report = json.load(open(report_path, encoding="utf-8"))
except OSError:
    sys.exit(f"no report at {report_path}: the app did not finish (see ~/Library/Logs/Arcadelux Platform Check)")
for name, result in report["checks"].items():
    print(f"{'PASS' if result['ok'] else 'FAIL'}  {name}: {result['detail'].splitlines()[0]}")
heard = [line.strip() for line in open(heard_path, encoding="utf-8", errors="replace")]
token = report["token"]
if not polled:
    speech = "VoiceOver is off: spoke through " + report["speech_backend"] + ", not confirmed"
elif any(f"Token {token}" in line for line in heard):
    speech = f"VoiceOver spoke the summary (token {token}) through {report['speech_backend']}"
else:
    speech = f"VoiceOver did not confirm the summary (token {token}); it last said: {heard[-1:] or 'nothing readable'}"
print(f"{'PASS' if 'spoke the summary' in speech else 'NOTE'}  speech: {speech}")
print(f"\n{report['passed']} of {report['total']} checks passed; full report: {report_path}")
sys.exit(0 if report["passed"] == report["total"] else 1)
EOF
