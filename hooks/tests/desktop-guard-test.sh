#!/bin/bash
# Test harness for desktop-guard.sh.
# Uses a throwaway HOME with its own Desktop, so nothing touches the real one.
# Expected exit: 0 = allow, 2 = block.

HOOK="$HOME/.claude/hooks/desktop-guard.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/dg-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
export HOOK_HEALTH_LOG="$T/health.log"
H="$T/home"
mkdir -p "$H/Desktop/old" "$H/proj"
export DESKTOP_GUARD_ROOTS="$H/Desktop"

pass=0; fail=0
run() {
  local desc="$1" expect="$2" payload="$3"
  printf '%s' "$payload" | HOME="$H" bash "$HOOK" >/dev/null 2>"$T/stderr"
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then
    echo "PASS  ($rc) $desc"; pass=$((pass+1))
  else
    echo "FAIL  (got $rc, want $expect) $desc"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
  fi
}
bash_case() {  # desc expect cwd command
  run "$1" "$2" "$(printf '{"tool_name":"Bash","cwd":%s,"tool_input":{"command":%s}}' \
    "$(printf '%s' "$3" | jq -Rs .)" "$(printf '%s' "$4" | jq -Rs .)")"
}
file_case() {  # desc expect tool path
  run "$1" "$2" "$(printf '{"tool_name":"%s","cwd":%s,"tool_input":{"file_path":%s,"content":"x"}}' \
    "$3" "$(printf '%s' "$H/proj" | jq -Rs .)" "$(printf '%s' "$4" | jq -Rs .)")"
}
P="$H/proj"

# --- the typical shape: building a work folder on the Desktop
bash_case "typical: mkdir -p ~/Desktop/work-dir" 2 "$P" "mkdir -p ~/Desktop/work-dir"
file_case "typical: Write deck.html on Desktop" 2 Write "$H/Desktop/work-dir/deck.html"
file_case "Edit a file on Desktop" 2 Edit "$H/Desktop/a.md"
bash_case "cp pdf to Desktop" 2 "$P" "cp out.pdf ~/Desktop/"
bash_case "mv into Desktop via \$HOME" 2 "$P" 'mv out.pdf "$HOME/Desktop/x.pdf"'
bash_case "redirect into Desktop" 2 "$P" "echo hi > ~/Desktop/a.txt"
bash_case "append redirect into Desktop" 2 "$P" "date >> ~/Desktop/log.txt"
bash_case "tee into Desktop" 2 "$P" "echo hi | tee ~/Desktop/a.txt"
bash_case "curl -o into Desktop" 2 "$P" "curl -sL -o ~/Desktop/f.zip https://example.com/f.zip"
bash_case "unzip -d Desktop" 2 "$P" "unzip kit.zip -d ~/Desktop/kit"
bash_case "tar extract -C Desktop" 2 "$P" "tar -xzf a.tgz -C ~/Desktop"
bash_case "cd Desktop then touch" 2 "$P" "cd ~/Desktop && touch note.md"
bash_case "relative from home cwd" 2 "$H" "mkdir Desktop/foo"
bash_case "variable assigned earlier" 2 "$P" 'D=~/Desktop/out; mkdir -p "$D"'
bash_case "absolute path" 2 "$P" "cp a.pdf $H/Desktop/a.pdf"
bash_case "screenshot script to Desktop" 2 "$P" "~/.claude/scripts/save-browser-screenshot.sh ~/Desktop/s.png"
bash_case "unknown var mentioning Desktop" 2 "$P" 'cp a "$X/Desktop/"'
bash_case "rtk-prefixed cp" 2 "$P" "rtk cp a ~/Desktop/"

# --- legitimate uses that must stay allowed
bash_case "list Desktop" 0 "$P" "ls -la ~/Desktop"
bash_case "stat Desktop" 0 "$P" "stat -f '%SB' ~/Desktop/old"
bash_case "move OUT of Desktop (cleanup)" 0 "$P" "mv ~/Desktop/old ~/proj/"
bash_case "mv -t out of Desktop" 0 "$P" "mv -t ~/proj ~/Desktop/old"
bash_case "delete from Desktop" 0 "$P" "rm -rf ~/Desktop/old"
bash_case "copy FROM Desktop" 0 "$P" "cp ~/Desktop/a.pdf ~/proj/"
bash_case "read with redirect elsewhere" 0 "$P" "cat ~/Desktop/a > /tmp/b"
bash_case "grep pattern mentions Desktop" 0 "$H" "grep -o 'Desktop/meeting' notes.md"
bash_case "grep -P pattern mentions Desktop" 0 "$H" "grep -P 'Desktop' notes.md"
bash_case "sed edits file elsewhere" 0 "$P" "sed -i '' 's#~/Desktop/x#~/proj/x#g' CLAUDE.md"
bash_case "commit message mentions Desktop" 0 "$P" "git commit -m 'move files off ~/Desktop'"
bash_case "tar create reading Desktop" 0 "$P" "tar -czf /tmp/a.tgz -C ~/Desktop old"
bash_case "cd Desktop, write elsewhere" 0 "$P" "cd ~/Desktop && cp a.pdf ~/proj/"
bash_case "stderr dup in Desktop cmd" 0 "$P" "ls ~/Desktop 2>&1"
bash_case "no Desktop at all" 0 "$P" "mkdir -p build && echo ok > build/x"
file_case "Write in project" 0 Write "$P/a.md"
bash_case "override prefix" 0 "$P" "ALLOW_DESKTOP_WRITE=1 cp a.pdf ~/Desktop/"
run "non-target tool" 0 '{"tool_name":"Read","cwd":"/","tool_input":{"file_path":"'"$H"'/Desktop/a"}}'

# --- Codex apply_patch (the patch text is in tool_input.command)
patch_case() {  # desc expect cwd patch
  run "$1" "$2" "$(printf '{"tool_name":"apply_patch","cwd":%s,"tool_input":{"command":%s}}' \
    "$(printf '%s' "$3" | jq -Rs .)" "$(printf '%s' "$4" | jq -Rs .)")"
}
NL=$'\n'
patch_case "patch adds a file on Desktop" 2 "$P" "*** Begin Patch${NL}*** Add File: $H/Desktop/deck.html${NL}+x${NL}*** End Patch"
patch_case "patch updates a file on Desktop" 2 "$P" "*** Begin Patch${NL}*** Update File: $H/Desktop/a.md${NL}@@${NL}-a${NL}+b${NL}*** End Patch"
patch_case "patch moves a file onto Desktop" 2 "$P" "*** Begin Patch${NL}*** Update File: $P/a.md${NL}*** Move to: $H/Desktop/a.md${NL}*** End Patch"
patch_case "patch adds via relative path from home" 2 "$H" "*** Begin Patch${NL}*** Add File: Desktop/x.txt${NL}+x${NL}*** End Patch"
patch_case "patch with indented header" 2 "$P" "*** Begin Patch${NL}  *** Add File: $H/Desktop/x.txt${NL}+x${NL}*** End Patch"
patch_case "patch with odd-case header mentioning Desktop" 2 "$P" "*** Begin Patch${NL}*** add file: $H/Desktop/x.txt${NL}+x${NL}*** End Patch"
patch_case "patch deletes a file on Desktop (cleanup)" 0 "$P" "*** Begin Patch${NL}*** Delete File: $H/Desktop/old/a.md${NL}*** End Patch"
patch_case "patch moves a file OUT of Desktop" 0 "$P" "*** Begin Patch${NL}*** Update File: $H/Desktop/a.md${NL}*** Move to: $P/a.md${NL}*** End Patch"
patch_case "patch body mentions Desktop" 0 "$P" "*** Begin Patch${NL}*** Update File: $P/CLAUDE.md${NL}@@${NL}-a${NL}+do not save on ~/Desktop${NL}*** End Patch"

# --- cannot evaluate -> block
run "empty payload" 2 ''
run "broken JSON mentioning Desktop" 2 '{"tool_name":"Bash", Desktop'
bash_case "unparseable quoting mentioning Desktop" 2 "$P" "echo 'oops > ~/Desktop/x"

echo "---"; echo "pass=$pass fail=$fail"
[[ "$fail" -eq 0 ]]
