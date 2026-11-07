#!/bin/bash
# main-agent-code-edit-guard.sh — PreToolUse(Edit|Write|NotebookEdit) hook that
# keeps the MAIN (parent) agent from editing code / config files directly.
#
# ===========================================================================
# WHY THIS EXISTS (2026-11-03)
# ===========================================================================
# The user's policy: code is written and fixed by subagents (Agent tool); the
# main thread plans, delegates and reviews. The rule is enforced by this hook
# as well as written in CLAUDE.md, so it does not rely on documentation alone.
#
# ===========================================================================
# HOW "MAIN vs SUBAGENT" IS DECIDED
# ===========================================================================
# Claude Code (checked in the 2.1.317 bundle) adds `agent_id` to the hook
# payload only when the hook fires inside a subagent. The main thread has no
# agent_id (a session started with `--agent` gets `agent_type` but still no
# agent_id: that is the main thread too, and is guarded).
#
# ===========================================================================
# WHAT IS ALLOWED ON THE MAIN THREAD (exit 0)
# ===========================================================================
#   - documents: .md / .markdown / .txt (memos, rules, plans, todo)
#   - ~/.claude/projects/*/memory/**
#   - ~/.claude/plans/**
#   - ~/.claude/state/**     (approval records, only after the user's same-turn YES)
#   - ~/.claude/private/**
#   - <payload scratchpad_dir>/**  (only when the payload carries a non-empty one)
# The target path is normalized first (~ expansion, relative -> payload cwd,
# realpath: `..` and symlinks resolved; a new file is resolved through its
# nearest existing parent). The extension is taken from the resolved path, so
# a `notes.md` symlink pointing at code does not pass as a document.
# Everything else on the main thread is blocked (exit 2).
#
# ===========================================================================
# EXIT CODES (see ~/.claude-knowledge/rules/hook-fail-closed-and-payload.md)
# ===========================================================================
#   0 allow · 2 block · anything the evaluator cannot decide -> 2
#   (empty payload, jq/python3 not resolvable, broken JSON, unexpected
#    tool_name, empty target path)
#
# Scope: Edit / Write / NotebookEdit tool calls.
#
# Tests: ~/.claude/hooks/tests/main-agent-code-edit-guard-test.sh

set -uo pipefail

case ":${PATH:-}:" in *:/opt/homebrew/bin:*) ;; *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;; esac
case ":${PATH:-}:" in *:/usr/local/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;; esac
case ":${PATH:-}:" in *:/usr/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/bin" ;; esac
case ":${PATH:-}:" in *:/bin:*) ;; *) PATH="${PATH:+${PATH}:}/bin" ;; esac
export PATH

HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/main-agent-code-edit-guard.log}"

health_log() {
  local verdict="$1" reason="$2"
  reason="${reason//\\/\\\\}"
  reason="${reason//\"/\\\"}"
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || printf unknown)" "$verdict" "$reason" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true
}

block_cannot_evaluate() {
  health_log "block" "cannot_evaluate:$1"
  printf '%s\n' "🚨 BLOCKED: main-agent-code-edit-guard could not evaluate this call ($1)." >&2
  printf '%s\n' "評価できない呼び出しは止めています。コードや設定の編集は Agent ツールでサブエージェントに任せてください。" >&2
  exit 2
}

INPUT=""
IFS= read -r -d '' INPUT || true
[[ -n "$INPUT" ]] || block_cannot_evaluate "empty_payload"

command -v jq >/dev/null 2>&1 || block_cannot_evaluate "jq_not_resolvable_on_PATH"
printf '%s' "$INPUT" | jq -e 'type == "object"' >/dev/null 2>&1 || block_cannot_evaluate "payload_not_json_object"
# From here on an empty field really is empty.

AGENT_ID="$(printf '%s' "$INPUT" | jq -r '.agent_id // "" | tostring' 2>/dev/null)" || block_cannot_evaluate "jq_failed:agent_id"
TOOL="$(printf '%s' "$INPUT" | jq -r '.tool_name // "" | tostring' 2>/dev/null)" || block_cannot_evaluate "jq_failed:tool_name"

if [[ -n "$AGENT_ID" ]]; then
  health_log "allow" "subagent:${TOOL:-unknown}"
  exit 0
fi

case "$TOOL" in
  Edit|Write) KEY="file_path" ;;
  NotebookEdit) KEY="notebook_path" ;;
  *) block_cannot_evaluate "unexpected_tool_name:${TOOL:-empty}" ;;
esac

TARGET="$(printf '%s' "$INPUT" | jq -r --arg k "$KEY" '.tool_input[$k] // "" | tostring' 2>/dev/null)" || block_cannot_evaluate "jq_failed:$KEY"
CWD="$(printf '%s' "$INPUT" | jq -r '.cwd // "" | tostring' 2>/dev/null)" || block_cannot_evaluate "jq_failed:cwd"
SCRATCH="$(printf '%s' "$INPUT" | jq -r '.scratchpad_dir // "" | tostring' 2>/dev/null)" || block_cannot_evaluate "jq_failed:scratchpad_dir"
[[ -n "$TARGET" ]] || block_cannot_evaluate "empty_target_path:$TOOL"

PY_BIN="$(command -v python3 2>/dev/null || true)"
[[ -n "$PY_BIN" ]] || block_cannot_evaluate "python3_not_resolvable_on_PATH"

# Prints "<allow-reason>\t<resolved path>" (rc 0) or "<resolved path>" (rc 2).
RESULT="$("$PY_BIN" -I -c '
import glob, os, sys

target, cwd, home, scratch = sys.argv[1:5]
if not home or not os.path.isabs(home):
    print("cannot_evaluate:HOME_not_absolute"); sys.exit(3)

def norm(p, base):
    p = os.path.expanduser(p) if p.startswith("~") else p
    if not os.path.isabs(p):
        p = os.path.join(base or os.getcwd(), p)
    # realpath (non-strict) resolves symlinks in the existing prefix and
    # `..` in order, so a not-yet-existing file is resolved via its parent.
    return os.path.realpath(p)

def under(p, root):
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)

path = norm(target, cwd)
claude = os.path.realpath(os.path.join(home, ".claude"))

ext = os.path.splitext(path)[1].lower()
if ext in (".md", ".markdown", ".txt"):
    print("document\t" + path); sys.exit(0)

for name in ("plans", "state", "private"):
    if under(path, os.path.realpath(os.path.join(claude, name))):
        print(name + "\t" + path); sys.exit(0)

projects = os.path.realpath(os.path.join(claude, "projects"))
if under(path, projects):
    parts = os.path.relpath(path, projects).split(os.sep)
    if len(parts) >= 3 and parts[1] == "memory" and parts[0] not in ("", ".", ".."):
        print("memory\t" + path); sys.exit(0)
# memory dirs that are themselves symlinks elsewhere
for d in glob.glob(os.path.join(home, ".claude", "projects", "*", "memory")):
    if under(path, os.path.realpath(d)) and path != os.path.realpath(d):
        print("memory\t" + path); sys.exit(0)

if scratch:
    sroot = norm(scratch, cwd)
    if sroot != os.sep and under(path, sroot) and path != sroot:
        print("scratchpad\t" + path); sys.exit(0)

print(path); sys.exit(2)
' "$TARGET" "$CWD" "$HOME" "$SCRATCH" 2>/dev/null)"
rc=$?

case "$rc" in
  0)
    health_log "allow" "main:$TOOL:${RESULT%%$'\t'*}:${RESULT#*$'\t'}"
    exit 0 ;;
  2)
    health_log "block" "main:$TOOL:$RESULT"
    printf '%s\n' "🚨 BLOCKED by main-agent-code-edit-guard: メインのエージェントはコード・設定ファイルを直接編集しません。" >&2
    printf '%s\n' "Agent ツールでサブエージェントに作成・修正を任せてください。対象: $RESULT" >&2
    printf '%s\n' "文書（.md/.markdown/.txt）・memory・plans・state・private・scratchpad は対象外です。" >&2
    exit 2 ;;
  *)  block_cannot_evaluate "${RESULT:-evaluator_exit_$rc}" ;;
esac
