#!/bin/bash
# Start the local AivisSpeech Engine on localhost:10101 in the background.
# The first start downloads about 900 MB of models.
set -u
ENGINE_DIR="$HOME/.hyperframes/aivis-engine/macOS-arm64"
LOG="$HOME/.hyperframes/aivis-engine/engine.log"

if /usr/bin/curl -fsS -m 2 http://127.0.0.1:10101/version >/dev/null 2>&1; then
  echo "AivisSpeech Engine is already running on 127.0.0.1:10101"
  exit 0
fi

cd "$ENGINE_DIR" || exit 1
nohup ./run --host 127.0.0.1 --port 10101 --no-use_gpu >"$LOG" 2>&1 &
disown
echo "Started AivisSpeech Engine (pid $!). Log: $LOG"
