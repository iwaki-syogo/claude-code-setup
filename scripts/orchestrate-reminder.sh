#!/usr/bin/env bash
# orchestrate-reminder.sh
# /orchestrate Phase 6.5 のユーザー検証待ち中に、定期的にリマインダーを送る。
# 起動から 30 分後 / 2 時間後 / 8 時間後 / 24 時間後の 4 回リマインドして終了する。
# SIGTERM を受けたら停止する。
#
# Usage:
#   orchestrate-reminder.sh <message> [orch_id]
#
# orch_id を渡すと queue file がセッションごとに分離される
# (orchestrate-reminder-queue-<orch_id>.jsonl)。省略時は従来の共有ファイル（後方互換）。
# orch_id がプロセスの引数に含まれるため、停止時は
# `pkill -TERM -f "orchestrate-reminder.sh.*<orch_id>"` で自セッション分だけ kill できる。
#
# 2 系統で通知:
#   1. macOS local notification (osascript) — orchestrate セッションが終わっていても発火する
#      Mac の通知センターに表示され、Continuity 経由で iPhone にも届く（設定次第）
#   2. queue file (~/.claude/state/orchestrate-reminder-queue[-<orch_id>].jsonl) — 監査用ログ
#      orchestrate resume 時に Claude が読んで「リマインダーが何回出たか」を確認できる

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

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "Usage: $0 <message> [orch_id]" >&2
  exit 64
fi

MESSAGE="$1"
ORCH_ID="${2:-}"

STATE_DIR="$HOME/.claude/state"
if [ -n "$ORCH_ID" ]; then
  QUEUE_FILE="$STATE_DIR/orchestrate-reminder-queue-${ORCH_ID}.jsonl"
else
  QUEUE_FILE="$STATE_DIR/orchestrate-reminder-queue.jsonl"
fi
LOG_FILE="$STATE_DIR/orchestrate-reminder.log"
mkdir -p "$STATE_DIR"
touch "$QUEUE_FILE"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE" >&2
}

cleanup() {
  log "reminder stopped (signal received)"
  exit 0
}
trap cleanup TERM INT

notify_mac() {
  # macOS local notification (osascript)。orchestrate セッションが終わっていても発火する。
  local title="$1"
  local body="$2"
  # osascript でダブルクオートを使うので、本文側のクオートをエスケープ
  local safe_body
  safe_body=$(printf '%s' "$body" | sed 's/"/\\"/g')
  osascript -e "display notification \"$safe_body\" with title \"$title\" sound name \"Glass\"" 2>/dev/null || true
}

enqueue() {
  local ts label
  ts="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  label="$1"
  # JSON エスケープは最低限（改行・ダブルクオート）。
  local safe_msg
  safe_msg=$(printf '%s' "$MESSAGE" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr '\n' ' ')
  printf '{"queued_at":"%s","label":"%s","message":"%s"}\n' "$ts" "$label" "$safe_msg" >> "$QUEUE_FILE"
  log "queued reminder ($label): $safe_msg"
}

fire_reminder() {
  local label="$1"
  enqueue "$label"
  notify_mac "📱 Orchestrate スマホ検証待ち ($label)" "$MESSAGE"
}

log "reminder started: $MESSAGE"

# 起動から 30 分後 / 2 時間後 / 8 時間後 / 24 時間後の 4 回で打ち切る
# （24 時間以降も鳴り続けないよう上限を設けている）。
# sleep は前回からの差分なので、間隔は 30m / +1.5h / +6h / +16h。
intervals=(1800 5400 21600 57600)
labels=("30min" "2h" "8h" "24h")

for i in "${!intervals[@]}"; do
  sleep "${intervals[$i]}"
  fire_reminder "${labels[$i]}"
done

# 24h の 1 回で打ち切る。ここに到達したら自然終了する（無限ループしない）。
log "reminder finished: 4 回の通知を送信して終了 ($MESSAGE)"
