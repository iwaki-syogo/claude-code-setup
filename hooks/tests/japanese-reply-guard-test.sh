#!/bin/bash
# Tests for japanese-reply-guard.py (Stop hook).
# Usage: bash ~/.claude/hooks/tests/japanese-reply-guard-test.sh
set -u
HOOK="$HOME/.claude/hooks/japanese-reply-guard.py"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
pass=0; fail=0

# make_transcript <file> <human prompt> <assistant text>...
make_transcript() {
  local f=$1 prompt=$2; shift 2
  python3 -I - "$f" "$prompt" "$@" <<'EOF'
import json, sys
f, prompt, texts = sys.argv[1], sys.argv[2], sys.argv[3:]
with open(f, "w") as out:
    out.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Old English text before the prompt is ignored."}]}}) + "\n")
    out.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "message": {"content": prompt}}) + "\n")
    for t in texts:
        out.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": t}, {"type": "tool_use", "name": "Bash", "input": {}}]}}) + "\n")
        out.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}) + "\n")
EOF
}

# expect <name> <want exit> <stop_hook_active> <prompt> <texts...>
expect() {
  local name=$1 want=$2 active=$3 prompt=$4; shift 4
  local f="$TMP/t.jsonl"
  make_transcript "$f" "$prompt" "$@"
  printf '{"transcript_path":"%s","stop_hook_active":%s}' "$f" "$active" | python3 -I "$HOOK" 2>/dev/null
  local got=$?
  if [ "$got" = "$want" ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $name (want $want, got $got)"; fi
}

JP='リマインダーの未完了 13 件を読み取りました。'
TECH='Acme の AppIntents と NSUserActivityTypes を ReminderKit へ移す'
expect "japanese only"            0 false "進捗は？" "$JP"
expect "technical japanese"       0 false "進捗は？" "$TECH"
expect "japanese + code block"    0 false "進捗は？" "$(printf '次のコマンドです。\n```\nLet me run this and check the output for you\n```')"
expect "japanese + english quote" 0 false "進捗は？" "$(printf 'エラーはこうでした。\n> The search did not turn up anything about this')"
expect "short english entry"      2 false "進捗は？" "$JP" "Let me check."
expect "english report"           2 false "進捗は？" "Here's the request text to paste into Acme's AI agent."
expect "english reply to jp q"    2 false "進捗は？" "Got it — nothing's in Acme yet."
expect "english after unclosed fence stays hidden" 0 false "進捗は？" "$(printf '途中までの出力です。\n```\nThis is the rest of the log and it is English')"
expect "stop_hook_active passes"  0 true  "進捗は？" "Let me check the output now."
expect "user asked for english"   0 false "App Store の説明を英語で書いて" "Here is the description for the App Store."
expect "mentioning english is not a request" 2 false "英語で話してしまった箇所を直して" "Evidence is in. Correcting the cause now."
expect "identifiers only"         0 false "進捗は？" "Acme Tasks 7.0.2"
expect "old english before prompt ignored" 0 false "進捗は？" "$JP"

# Codex rollout transcripts (the shape seen in ~/.codex/sessions, 2026-10)
# make_codex <file> <prompt> <phase:text>...
make_codex() {
  local f=$1 prompt=$2; shift 2
  python3 -I - "$f" "$prompt" "$@" <<'EOF'
import json, sys
f, prompt, items = sys.argv[1], sys.argv[2], sys.argv[3:]
def msg(role, text, phase=None, kind="output_text"):
    p = {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}
    if phase: p["phase"] = phase
    return {"type": "response_item", "payload": p}
with open(f, "w") as out:
    out.write(json.dumps(msg("assistant", "Old English answer before the prompt is ignored.", "final_answer")) + "\n")
    # AGENTS.md / environment context also arrive as role=user items: not the prompt
    out.write(json.dumps(msg("user", "# AGENTS.md instructions in English for the agent", kind="input_text")) + "\n")
    out.write(json.dumps({"type": "event_msg", "payload": {"type": "item_completed",
        "item": {"type": "UserMessage", "content": [{"type": "text", "text": prompt}]}}}) + "\n")
    for it in items:
        phase, text = it.split(":", 1)
        out.write(json.dumps(msg("assistant", text, phase)) + "\n")
        out.write(json.dumps({"type": "response_item", "payload": {"type": "function_call_output", "output": "ok"}}) + "\n")
EOF
}
expect_codex() {
  local name=$1 want=$2 prompt=$3; shift 3
  local f="$TMP/c.jsonl"
  make_codex "$f" "$prompt" "$@"
  printf '{"transcript_path":"%s","stop_hook_active":false,"last_assistant_message":null,"hook_event_name":"Stop"}' "$f" \
    | python3 -I "$HOOK" 2>/dev/null
  local got=$?
  if [ "$got" = "$want" ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: codex $name (want $want, got $got)"; fi
}
expect_codex "japanese only"              0 "進捗は？" "commentary:$JP" "final_answer:$JP"
expect_codex "english commentary mid-turn" 2 "進捗は？" "commentary:Let me check the files first." "final_answer:$JP"
expect_codex "english final answer"       2 "進捗は？" "commentary:$JP" "final_answer:I have finished the change and the tests pass."
expect_codex "user asked for english"     0 "README を英語で書いて" "final_answer:Here is the README for the project."
expect_codex "old english before prompt ignored" 0 "進捗は？" "final_answer:$JP"

# last_assistant_message alone (no transcript)
printf '%s' '{"last_assistant_message":"I have the contents and will now continue with the next step."}' | python3 -I "$HOOK" 2>/dev/null
[ $? = 2 ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: last_assistant_message english"; }

# broken payload fails open
printf 'not json' | python3 -I "$HOOK" 2>/dev/null
[ $? = 0 ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: broken payload should exit 0"; }

echo "pass=$pass fail=$fail"
[ "$fail" = 0 ]
