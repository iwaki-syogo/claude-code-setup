#!/bin/bash
# Test harness for main-agent-code-edit-guard.sh.
# Runs with a throwaway HOME (and health log), so the real ~/.claude/state is
# untouched. Expected exit: 0 = allow, 2 = block.

HOOK="$HOME/.claude/hooks/main-agent-code-edit-guard.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/maceg-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
export HOOK_HEALTH_LOG="$T/health.log"
H="$T/home"
P="$H/proj"
S="$T/scratch"
mkdir -p "$P" "$S" "$H/.claude/plans" "$H/.claude/state" "$H/.claude/private" \
  "$H/.claude/hooks" "$H/.claude/projects/-Users-x/memory" "$H/.claude/projects/foo/notmemory"
echo 'x' > "$P/code.ts"
ln -s "$P" "$H/.claude/plans/evil"            # allowed dir -> outside
ln -s "$P/code.ts" "$P/notes.md"              # .md name -> code file
ln -s "$P" "$S/link-out"                      # scratchpad -> outside

pass=0; fail=0
check() {  # desc expect rc
  if [[ "$3" -eq "$2" ]]; then
    echo "PASS  ($3) $1"; pass=$((pass+1))
  else
    echo "FAIL  (got $3, want $2) $1"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
  fi
}
run() {  # desc expect payload
  printf '%s' "$3" | HOME="$H" bash "$HOOK" >/dev/null 2>"$T/stderr"
  check "$1" "$2" $?
}
q() { printf '%s' "$1" | jq -Rs .; }
# file_case desc expect tool path [extra-json-fields]
file_case() {
  local key=file_path; [[ "$3" == NotebookEdit ]] && key=notebook_path
  run "$1" "$2" "{\"tool_name\":\"$3\",\"cwd\":$(q "$P")${5:+,$5},\"tool_input\":{\"$key\":$(q "$4"),\"content\":\"x\"}}"
}
deny_says() {  # desc  — last run's stderr must carry the deny text
  if grep -q 'サブエージェント' "$T/stderr" && grep -q '対象:' "$T/stderr"; then
    echo "PASS  deny text: $1"; pass=$((pass+1))
  else
    echo "FAIL  deny text missing: $1"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
  fi
}
SUB='"agent_id":"a1b2c3","agent_type":"general-purpose"'

# 1. subagent edits pass
file_case "subagent Edit .ts" 0 Edit "$P/code.ts" "$SUB"
file_case "subagent Write .json" 0 Write "$P/a.json" "$SUB"
file_case "subagent NotebookEdit .ipynb" 0 NotebookEdit "$P/n.ipynb" "$SUB"

# 2. main thread: code / config is blocked
file_case "main Edit .ts" 2 Edit "$P/code.ts"; deny_says ".ts"
file_case "main Write .json" 2 Write "$P/package.json"; deny_says ".json"
file_case "main Write .sh" 2 Write "$P/run.sh"
file_case "main Edit .swift" 2 Edit "$P/App.swift"
file_case "main Write settings.json under ~/.claude" 2 Write "$H/.claude/settings.json"
file_case "main Write hook under ~/.claude/hooks" 2 Write "$H/.claude/hooks/x.sh"
file_case "main Write file with no extension" 2 Write "$P/Makefile"
file_case "agent_id empty string is main" 2 Edit "$P/code.ts" '"agent_id":""'
file_case "agent_id null is main" 2 Edit "$P/code.ts" '"agent_id":null'

# 3. documents pass
file_case "main Write .md" 0 Write "$P/docs/design/tasks/todo.md"
file_case "main Edit .txt" 0 Edit "$P/notes.txt"
file_case "main Write .markdown" 0 Write "$P/README.markdown"
file_case "main Write upper-case .MD" 0 Write "$P/CHANGELOG.MD"

# 4. allowed directories, any extension
file_case "memory .json" 0 Write "$H/.claude/projects/-Users-x/memory/index.json"
file_case "memory new file in new project dir" 0 Write "$H/.claude/projects/-new-proj/memory/a.json"
file_case "plans .json" 0 Write "$H/.claude/plans/p.json"
file_case "plans new nested dir" 0 Write "$H/.claude/plans/new/dir/x.yaml"
file_case "state approval json" 0 Write "$H/.claude/state/browser-approval.json"
file_case "private .yaml" 0 Edit "$H/.claude/private/x-notes.yaml"
file_case "state via ~ expansion" 0 Write "~/.claude/state/screen-approval.json"
run "relative path resolved from cwd in state" 0 \
  "{\"tool_name\":\"Write\",\"cwd\":$(q "$H/.claude/state"),\"tool_input\":{\"file_path\":\"a.json\"}}"
file_case "projects/<x>/notmemory is not memory" 2 Write "$H/.claude/projects/foo/notmemory/a.json"
file_case "projects/memory (no project level) is not memory" 2 Write "$H/.claude/projects/memory/a.json"
file_case "~/.claude/statefoo is not state" 2 Write "$H/.claude/statefoo/a.json"

# 5. scratchpad_dir
file_case "scratchpad .ts with scratchpad_dir" 0 Write "$S/tmp.ts" "\"scratchpad_dir\":$(q "$S")"
file_case "same path without scratchpad_dir" 2 Write "$S/tmp.ts"
file_case "same path with empty scratchpad_dir" 2 Write "$S/tmp.ts" '"scratchpad_dir":""'
file_case "scratchpad_dir itself as target" 2 Write "$S" "\"scratchpad_dir\":$(q "$S")"

# 6. --agent main thread: agent_type only
file_case "agent_type without agent_id" 2 Edit "$P/code.ts" '"agent_type":"my-agent"'

# 7. disguised paths
file_case ".. out of plans" 2 Write "$H/.claude/plans/../../proj/a.ts"
file_case ".. out of state into hooks" 2 Write "$H/.claude/state/../hooks/x.sh"
file_case "symlink in plans pointing outside" 2 Write "$H/.claude/plans/evil/a.ts"
file_case ".md symlink pointing at code" 2 Edit "$P/notes.md"
file_case ".. out of scratchpad" 2 Write "$S/../home/proj/a.ts" "\"scratchpad_dir\":$(q "$S")"
file_case "symlink in scratchpad pointing outside" 2 Write "$S/link-out/a.ts" "\"scratchpad_dir\":$(q "$S")"
file_case "scratchpad_dir of / does not open everything" 2 Write "$P/a.ts" '"scratchpad_dir":"/"'
file_case "memory .. escape" 2 Write "$H/.claude/projects/-Users-x/memory/../../../hooks/x.sh"

# 8. cannot evaluate
run "empty payload" 2 ''
run "broken JSON" 2 '{"tool_name":"Write","tool_input":{"file_path":'
run "JSON that is not an object" 2 '["Write"]'
file_case "empty file_path" 2 Write ""
run "missing tool_input" 2 '{"tool_name":"Write"}'
run "unexpected tool_name on main" 2 "{\"tool_name\":\"Read\",\"tool_input\":{\"file_path\":$(q "$P/a.md")}}"
run "missing tool_name on main" 2 "{\"tool_input\":{\"file_path\":$(q "$P/a.md")}}"

# 9. NotebookEdit
file_case "main NotebookEdit .ipynb" 2 NotebookEdit "$P/analysis.ipynb"; deny_says ".ipynb"
run "NotebookEdit with file_path only (no notebook_path)" 2 \
  "{\"tool_name\":\"NotebookEdit\",\"tool_input\":{\"file_path\":$(q "$P/a.md")}}"

# 10. jq not resolvable: a copy of the hook minus its PATH-append lines, run
# with an empty PATH. The harness checks that only those lines were removed.
grep -v '^case ":${PATH:-}:" in' "$HOOK" > "$T/hook-nopath.sh"
removed="$(diff "$HOOK" "$T/hook-nopath.sh" | grep '^<')"
if [[ "$(printf '%s\n' "$removed" | grep -c '^<')" -eq 4 ]] \
   && [[ "$(printf '%s\n' "$removed" | grep -vc '^< case ":${PATH:-}:" in \*:/[a-z/]*:\*) ;; \*) PATH="${PATH:+${PATH}:}/[a-z/]*" ;; esac$')" -eq 0 ]]; then
  printf '%s' "{\"tool_name\":\"Edit\",\"tool_input\":{\"file_path\":$(q "$P/a.md")}}" \
    | HOME="$H" PATH="/nonexistent" /bin/bash "$T/hook-nopath.sh" >/dev/null 2>"$T/stderr"
  check "no jq on PATH blocks (even for a .md target)" 2 $?
  grep -q 'jq_not_resolvable' "$T/stderr" && { echo "PASS  no-jq reason is named"; pass=$((pass+1)); } \
    || { echo "FAIL  no-jq reason missing"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1)); }
  # control: the same copy with a normal PATH still allows the .md target
  printf '%s' "{\"tool_name\":\"Edit\",\"tool_input\":{\"file_path\":$(q "$P/a.md")}}" \
    | HOME="$H" bash "$T/hook-nopath.sh" >/dev/null 2>"$T/stderr"
  check "control: PATH-stripped copy with normal PATH allows .md" 0 $?
else
  echo "FAIL  could not isolate the PATH lines for the no-jq measurement"; fail=$((fail+1))
fi

# health log has allow lines (subagent and main) and block lines
if grep -q '"verdict":"allow","reason":"subagent:' "$HOOK_HEALTH_LOG" \
   && grep -q '"verdict":"allow","reason":"main:Write:document:' "$HOOK_HEALTH_LOG" \
   && grep -q '"verdict":"block","reason":"main:Edit:' "$HOOK_HEALTH_LOG" \
   && grep -q '"verdict":"block","reason":"cannot_evaluate:' "$HOOK_HEALTH_LOG" \
   && jq -e . "$HOOK_HEALTH_LOG" >/dev/null 2>&1; then
  echo "PASS  health log has subagent/main allow and block lines, all valid JSON"; pass=$((pass+1))
else
  echo "FAIL  health log incomplete"; sed 's/^/      /' "$HOOK_HEALTH_LOG"; fail=$((fail+1))
fi

echo "---"; echo "pass=$pass fail=$fail"
[[ "$fail" -eq 0 ]]
