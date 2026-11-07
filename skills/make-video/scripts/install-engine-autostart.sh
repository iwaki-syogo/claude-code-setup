#!/bin/bash
# Starts the voice engine at every login and restarts it if it dies. Run this yourself.
# Listens on 127.0.0.1 only and uses about 1.3 GB of memory.
# Undo: launchctl bootout gui/$(id -u)/com.user.aivis-engine && rm ~/Library/LaunchAgents/com.user.aivis-engine.plist
set -eu
LABEL=com.user.aivis-engine
SRC="$(cd "$(dirname "$0")/.." && pwd)/assets/$LABEL.plist"
DST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
pids=$(/usr/sbin/lsof -ti tcp:10101 -sTCP:LISTEN || true)
[ -n "$pids" ] && kill $pids && sleep 2
# The plist in assets/ is a template: __HOME__ becomes your home folder.
sed "s#__HOME__#$HOME#g" "$SRC" > "$DST"
launchctl bootstrap "gui/$(id -u)" "$DST"

for _ in $(seq 1 90); do
  if /usr/bin/curl -fsS -m 2 http://127.0.0.1:10101/version >/dev/null 2>&1; then
    echo "OK: voice engine is up and will start at every login."
    exit 0
  fi
  sleep 2
done
echo "FAILED: engine did not answer within 3 minutes. See ~/.hyperframes/aivis-engine/engine.log" >&2
exit 1
