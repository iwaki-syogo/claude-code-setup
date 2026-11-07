#!/bin/bash
# Send Telegram notification when Claude Code is waiting for input
#
# NOT wired into settings.example.json. If you use it, note:
#  - The message is embedded into the JSON body without escaping; quotes or
#    backslashes in it break the request. Build the body with `jq -n` instead.
#  - The bot token is part of the request URL, so it is visible in `ps`
#    output while curl runs.

BOT_TOKEN="${TELEGRAM_BOT_TOKEN}"
CHAT_ID="${TELEGRAM_CHAT_ID}"

# Read stdin for hook context (JSON)
CONTEXT=$(cat)
MESSAGE=$(echo "$CONTEXT" | jq -r '.message // "タスクが完了しました。次の指示をお待ちしています。"')

TEXT="🤖 Claude Code: ${MESSAGE}"

curl -s -X POST "https://api.telegram.org/bot${BOT_TOKEN}/sendMessage" \
  -H "Content-Type: application/json" \
  -d "{\"chat_id\": \"${CHAT_ID}\", \"text\": \"${TEXT}\"}" \
  > /dev/null 2>&1
