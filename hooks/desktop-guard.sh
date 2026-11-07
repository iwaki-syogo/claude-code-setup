#!/bin/bash
# desktop-guard.sh — PreToolUse(Write|Edit|NotebookEdit|Bash) hook that blocks
# Claude from creating or saving anything on the user's Desktop.
#
# ===========================================================================
# WHY THIS EXISTS (2026-10-21)
# ===========================================================================
# Claude tended to create folders such as `~/Desktop/<topic>/` for
# working files without being asked to. The user does not want anything on
# the Desktop. A memory note alone is not enough: this hook enforces it.
#
# ===========================================================================
# WHAT IS BLOCKED (exit 2)
# ===========================================================================
#   Write / Edit / NotebookEdit whose target path is on the Desktop.
#   Codex apply_patch whose Add File / Update File / Move to path is on the
#   Desktop (Delete File and the source of a move are cleanup).
#   Bash commands that would put something there:
#     - output redirection (> >> &> >|) into the Desktop
#     - mv/cp/rsync/ditto/ln/install whose DESTINATION is on the Desktop
#     - mkdir/touch/tee/mkfile/truncate/screencapture/save-browser-screenshot.sh
#       with a Desktop path argument
#     - curl -o/--output/--output-dir, wget -O/-P, unzip -d, tar -C,
#       and any `-o`/`--output`/`--out` value on the Desktop
#     - git clone / ffmpeg / magick / convert / pandoc whose last argument is
#       on the Desktop
#   Relative paths are resolved against the payload cwd and any `cd` earlier
#   in the same command; `VAR=value` assignments and $HOME/~ are expanded.
#   A destination that still contains an unexpanded `$` and mentions
#   "Desktop" is blocked (cannot be shown to be safe).
#
# LEGITIMATELY ALLOWED (must stay allowed — see tests):
#   reading / listing the Desktop (ls, stat, find, du, cat ...), cd into it,
#   moving or deleting things OUT of it (cleanup), and commands that merely
#   mention the word "Desktop" in text (grep patterns, commit messages, sed
#   scripts editing files elsewhere).
#
# ESCAPE HATCH: only when the user explicitly asked, in the current turn, to
# save something on the Desktop, prefix the Bash command with
# `ALLOW_DESKTOP_WRITE=1`. (Write/Edit have no prefix: use Bash for that.)
#
# ===========================================================================
# EXIT CODES (see ~/.claude-knowledge/rules/hook-fail-closed-and-payload.md)
# ===========================================================================
#   0 allow · 2 block · anything the evaluator cannot decide -> 2
#
# Tests: ~/.claude/hooks/tests/desktop-guard-test.sh

set -uo pipefail

case ":${PATH:-}:" in *:/opt/homebrew/bin:*) ;; *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;; esac
case ":${PATH:-}:" in *:/usr/local/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;; esac
case ":${PATH:-}:" in *:/usr/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/bin" ;; esac
case ":${PATH:-}:" in *:/bin:*) ;; *) PATH="${PATH:+${PATH}:}/bin" ;; esac
export PATH

HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/desktop-guard.log}"

health_log() {
  local verdict="$1" reason="$2"
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || printf unknown)" "$verdict" "${reason//\"/\\\"}" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true
}

block_cannot_evaluate() {
  health_log "block" "cannot_evaluate:$1"
  printf '%s\n' "🚨 BLOCKED: desktop-guard could not evaluate this call ($1)." >&2
  exit 2
}

INPUT=""
IFS= read -r -d '' INPUT || true
[[ -n "$INPUT" ]] || block_cannot_evaluate "empty_payload"

# Builtin pre-filter: a call that never mentions "Desktop" can only reach the
# Desktop through a relative path from a cwd that is on it. The payload cwd is
# in $INPUT too, so a Desktop cwd also passes this filter.
[[ "$INPUT" == *Desktop* ]] || exit 0

PY_BIN="$(command -v python3 2>/dev/null || true)"
[[ -n "$PY_BIN" ]] || block_cannot_evaluate "no_python3"

# Default roots: the local Desktop and its iCloud mirror (Desktop & Documents
# sync is on). Tests override with DESKTOP_GUARD_ROOTS (colon-separated).
export DESKTOP_GUARD_ROOTS="${DESKTOP_GUARD_ROOTS:-$HOME/Desktop:$HOME/Library/Mobile Documents/com~apple~CloudDocs/Desktop}"

REASON="$(printf '%s' "$INPUT" | "$PY_BIN" -I -c '
import json, os, re, shlex, sys

try:
    p = json.loads(sys.stdin.read())
except Exception:
    print("cannot_evaluate:payload_not_json"); sys.exit(3)

home = os.environ.get("HOME", "")
roots = []
for r in os.environ.get("DESKTOP_GUARD_ROOTS", "").split(":"):
    if r:
        roots.append(os.path.normpath(r))
        roots.append(os.path.realpath(r))

def on_desktop(path):
    if not path:
        return False
    for cand in (os.path.normpath(path), os.path.realpath(path)):
        for r in roots:
            if cand == r or cand.startswith(r + os.sep):
                return True
    return False

tool = p.get("tool_name", "")
ti = p.get("tool_input") or {}
cwd = p.get("cwd") or os.getcwd()

if tool in ("Write", "Edit", "NotebookEdit"):
    fp = ti.get("file_path") or ti.get("notebook_path") or ""
    if fp and not os.path.isabs(fp):
        fp = os.path.join(cwd, fp)
    if on_desktop(fp):
        print("file:" + fp); sys.exit(2)
    sys.exit(0)

if tool == "apply_patch":
    # Codex file edits: the patch text is in tool_input.command. Add/Update
    # File and Move to put something on the Desktop; Delete File is cleanup.
    # An Update File followed by Move to is the source of a move: only the
    # Move to path is written.
    patch = ti.get("command") or ""
    header = re.compile(r"^\s*\*\*\*\s*(Add File|Update File|Delete File|Move to):\s*(.*?)\s*$")
    heads = []
    for line in patch.splitlines():
        m = header.match(line)
        if m:
            heads.append((m.group(1), m.group(2)))
        elif re.match(r"(?i)^\s*\*\*\*\s*((add|update|delete)\s+file|move\s+to)", line) and "Desktop" in line:
            print("cannot_evaluate:unparsed_patch_header_mentions_Desktop"); sys.exit(2)
    for i, (kind, path) in enumerate(heads):
        if kind == "Delete File":
            continue
        if kind == "Update File" and i + 1 < len(heads) and heads[i + 1][0] == "Move to":
            continue
        fp = os.path.expanduser(path)
        if not os.path.isabs(fp):
            fp = os.path.join(cwd, fp)
        if on_desktop(fp):
            print("patch:" + fp); sys.exit(2)
    sys.exit(0)

if tool != "Bash":
    sys.exit(0)

cmd = ti.get("command") or ""
if re.match(r"^\s*ALLOW_DESKTOP_WRITE=1\s", cmd):
    print("override"); sys.exit(10)

try:
    lx = shlex.shlex(cmd, posix=True, punctuation_chars=";&|<>()")
    lx.whitespace_split = True
    toks = list(lx)
except ValueError:
    if "Desktop" in cmd:
        print("cannot_evaluate:unparseable_command_mentions_Desktop"); sys.exit(2)
    sys.exit(0)

SEPS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
REDIR = {">", ">>", ">|", "&>", "&>>"}
env = {"HOME": home}
cur = cwd

def expand(t):
    t = re.sub(r"^~(?=/|$)", home, t)
    t = re.sub(r"\$\{(\w+)\}|\$(\w+)", lambda m: env.get(m.group(1) or m.group(2), m.group(0)), t)
    return t

def resolve(t):
    t = expand(t)
    if "$" in t:
        return None, t
    return os.path.normpath(t if os.path.isabs(t) else os.path.join(cur, t)), t

def hit(t):
    path, raw = resolve(t)
    if path is None:
        return "Desktop" in raw
    return on_desktop(path)

def block(why):
    print(why); sys.exit(2)

DEST_LAST = {"mv", "cp", "rsync", "ditto", "ln", "install", "git-clone",
             "ffmpeg", "magick", "convert", "pandoc"}
ANY_ARG = {"mkdir", "touch", "tee", "mkfile", "truncate", "screencapture",
           "save-browser-screenshot.sh"}
# Output-taking options, per command: a generic list would misfire on flags
# such as `grep -o` / `grep -P` whose next word is a pattern, not a path.
TARGET_OPTS = {"-t", "--target-directory"}
OUT_OPTS = {
    "curl": {"-o", "--output", "--output-dir"},
    "wget": {"-O", "-P", "--output-document", "--directory-prefix"},
    "unzip": {"-d"},
    "tar": {"-C", "--directory"},
    "sort": {"-o", "--output"},
    "pandoc": {"-o", "--output"},
    "sips": {"--out", "-o"},
    "qpdf": set(),
    "gcc": {"-o"}, "clang": {"-o"}, "swiftc": {"-o"}, "go": {"-o"},
    "yt-dlp": {"-o", "--output", "-P", "--paths"},
    "mv": TARGET_OPTS, "cp": TARGET_OPTS, "ln": TARGET_OPTS, "install": TARGET_OPTS,
}

segs, s = [], []
for t in toks:
    if t in SEPS:
        segs.append(s); s = []
    else:
        s.append(t)
segs.append(s)

for seg in segs:
    # redirections anywhere in the segment
    words = []
    i = 0
    while i < len(seg):
        t = seg[i]
        if t in REDIR:
            if i + 1 < len(seg) and hit(seg[i + 1]):
                block("redirect:" + seg[i + 1])
            i += 2; continue
        if t in ("<", "<<", "<<<", ">&", "<&"):
            i += 2; continue
        words.append(t); i += 1
    # leading assignments
    while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
        k, v = words[0].split("=", 1)
        env[k] = expand(v)
        words = words[1:]
    if not words:
        continue
    while words and words[0] in ("sudo", "command", "builtin", "exec", "nohup", "time", "rtk"):
        words = words[1:]
    if not words:
        continue
    name = os.path.basename(words[0])
    args = words[1:]
    if name == "cd":
        if args:
            path, _ = resolve(args[-1])
            if path:
                cur = path
        else:
            cur = home
        continue
    if name == "git" and args and args[0] == "clone":
        name, args = "git-clone", args[1:]
    # explicit output-ish options for any command
    opts = OUT_OPTS.get(name, set())
    if name == "tar" and not any(a == "--extract" or re.match(r"^-?[A-Za-z]*x", a) for a in args):
        opts = set()  # -C only writes there when extracting
    for j, a in enumerate(args):
        if a in opts and j + 1 < len(args) and hit(args[j + 1]):
            block(name + " " + a + " " + args[j + 1])
        m = re.match(r"^(--[\w-]+|-sOutputFile)=(.+)$", a)
        if m and (m.group(1) in opts or m.group(1) == "-sOutputFile") and hit(m.group(2)):
            block(name + " " + a)
    pos = [a for a in args if not a.startswith("-")]
    if name in ANY_ARG:
        for a in pos:
            if hit(a):
                block(name + " " + a)
    if name in DEST_LAST and pos and not any(a in TARGET_OPTS or a.startswith("--target-directory=") for a in args):
        if hit(pos[-1]):
            block(name + " -> " + pos[-1])

sys.exit(0)
')"
rc=$?

case "$rc" in
  0)  health_log "allow" "${TOOL_HINT:-ok}"; exit 0 ;;
  10) health_log "allow" "override:ALLOW_DESKTOP_WRITE"; exit 0 ;;
  2)
    health_log "block" "desktop:$REASON"
    printf '%s\n' "🚨 BLOCKED by desktop-guard: this would put something on the Desktop ($REASON)." >&2
    printf '%s\n' "The user does not want ANY files or folders on the Desktop. Save project outputs in the project directory, temp files in the scratchpad, and hand files over with SendUserFile or Google Drive." >&2
    printf '%s\n' "Only if the user explicitly asked in this turn to save on the Desktop: prefix the Bash command with ALLOW_DESKTOP_WRITE=1." >&2
    exit 2 ;;
  *)  block_cannot_evaluate "${REASON:-evaluator_exit_$rc}" ;;
esac
