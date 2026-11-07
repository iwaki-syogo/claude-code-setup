#!/usr/bin/env bash
# orchestrate-dev-watchdog.sh
# /orchestrate Phase 6 で使う dev サーバー watchdog。
# 1 分間隔で curl ヘルスチェックし、連続 3 回失敗で dev サーバーを再起動する。
# SIGTERM を受けたら停止する。
#
# Usage:
#   orchestrate-dev-watchdog.sh <port> <project_dir> <dev_command> [orch_id]
#
# orch_id を渡すと respawn 時の dev ログがセッションごとに分離される
# (orchestrate-handoff-dev-<orch_id>.log)。省略時は従来の共有ログ（後方互換）。
# orch_id がプロセスの引数に含まれるため、停止時は
# `pkill -TERM -f "orchestrate-dev-watchdog.sh.*<orch_id>"` で自セッション分だけ kill できる。
#
# Example:
#   orchestrate-dev-watchdog.sh 3000 ~/projects/web/my-app "pnpm dev" orch-YYYYMMDD-HHMMSS-PID

set -uo pipefail

# Homebrew PATH 補強（GUI 起動 Claude Code 子プロセス対策）
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

if [ "$#" -lt 3 ] || [ "$#" -gt 4 ]; then
  echo "Usage: $0 <port> <project_dir> <dev_command> [orch_id]" >&2
  exit 64
fi

PORT="$1"
PROJECT_DIR="$2"
DEV_COMMAND="$3"
ORCH_ID="${4:-}"

STATE_DIR="$HOME/.claude/state"
LOG_FILE="$STATE_DIR/orchestrate-dev-watchdog.log"
if [ -n "$ORCH_ID" ]; then
  DEV_LOG_FILE="$STATE_DIR/orchestrate-handoff-dev-${ORCH_ID}.log"
else
  DEV_LOG_FILE="$STATE_DIR/orchestrate-handoff-dev.log"
fi
mkdir -p "$STATE_DIR"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE" >&2
}

cleanup() {
  log "watchdog stopped (signal received)"
  exit 0
}
trap cleanup TERM INT

log "watchdog started: port=$PORT dir=$PROJECT_DIR cmd=$DEV_COMMAND"

restart_dev() {
  log "restarting dev server on port $PORT"
  # 既存プロセスを kill
  local pids
  pids=$(lsof -ti:"$PORT" 2>/dev/null || true)
  if [ -n "$pids" ]; then
    echo "$pids" | xargs kill -TERM 2>/dev/null || true
    sleep 3
    pids=$(lsof -ti:"$PORT" 2>/dev/null || true)
    if [ -n "$pids" ]; then
      echo "$pids" | xargs kill -KILL 2>/dev/null || true
    fi
  fi
  # dev サーバー再起動
  (
    cd "$PROJECT_DIR" || exit 1
    nohup bash -lc "$DEV_COMMAND" >> "$DEV_LOG_FILE" 2>&1 &
  )
  log "dev server respawn issued"
  # 起動を待つ
  local elapsed=0
  while [ "$elapsed" -lt 30 ]; do
    if curl -sf -o /dev/null -m 3 "http://localhost:$PORT" 2>/dev/null; then
      log "dev server back online after restart"
      return 0
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done
  log "dev server did not come back within 30s after restart"
  return 1
}

fail_count=0
while true; do
  if curl -sf -o /dev/null -m 5 "http://localhost:$PORT" 2>/dev/null; then
    if [ "$fail_count" -gt 0 ]; then
      log "health check recovered (port=$PORT)"
    fi
    fail_count=0
  else
    fail_count=$((fail_count + 1))
    log "health check failed ($fail_count/3) on port $PORT"
    if [ "$fail_count" -ge 3 ]; then
      restart_dev
      fail_count=0
    fi
  fi
  sleep 60
done
