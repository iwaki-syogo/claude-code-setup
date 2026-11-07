#!/bin/bash
# recursive-search-env-guard.sh — PreToolUse(Bash) hook that blocks a
# RECURSIVE content search whose search tree contains a local env file and
# that does not exclude it.
#
# ===========================================================================
# WHY THIS EXISTS (2026-09-14)
# ===========================================================================
# A recursive grep for env KEY NAMES over a repo root also reads the untracked
# `.env.local` in that root, and prints the matching lines (with their values)
# into the transcript. secret-guard.sh does not stop that: it blocks commands
# that NAME an env file, and such a command names only a directory.
#
# secret-guard answers "does the command mention a credential path?".
# This hook answers the other question: "will this command READ a credential
# file it never mentions, because it walks a tree that contains one?"
#
# ===========================================================================
# WHAT IS BLOCKED (exit 2)
# ===========================================================================
#   grep/egrep/fgrep with -r / -R / --recursive / -d recurse
#   rg / ag only when hidden files are enabled (--hidden, -., -uu, -u -u, ...)
#     (both skip dotfiles by default, so a plain `rg foo .` cannot read .env*)
#   git grep --no-index / --untracked
#   find ... -exec/-execdir/-ok <content reader>, and find ... | xargs <reader>
# ...when a search root (default: the payload cwd) contains an env file that
# the command's own filters do not exclude:
#   grep --exclude / --include / --exclude-dir, rg -g/--glob/--iglob,
#   find -name/-iname/-path (positive or negated).
#
# Env file = `.env`, `.env.*`, `.envrc`, `*.env`; templates (.env.example,
# .env.template, .env.sample) are not env files.
#
# A search root that cannot be resolved (a `$VAR` path, an unparseable command,
# a tree too large to walk) is BLOCKED: the hook cannot tell it is safe.
#
# ===========================================================================
# EXIT CODES (see ~/.claude-knowledge/rules/hook-fail-closed-and-payload.md)
# ===========================================================================
#   0 allow · 2 block · anything the evaluator cannot decide -> 2
# Only exit 2 blocks in Claude Code; exit 1 is a non-blocking error.
#
# Tests: ~/.claude/hooks/tests/recursive-search-env-guard-test.sh

set -uo pipefail

case ":${PATH:-}:" in *:/opt/homebrew/bin:*) ;; *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;; esac
case ":${PATH:-}:" in *:/usr/local/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;; esac
case ":${PATH:-}:" in *:/usr/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/bin" ;; esac
case ":${PATH:-}:" in *:/bin:*) ;; *) PATH="${PATH:+${PATH}:}/bin" ;; esac
export PATH

HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/recursive-search-env-guard.log}"

health_log() {
  local verdict="$1" reason="$2"
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || printf unknown)" "$verdict" "${reason//\"/\\\"}" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true
}

# Builtin read, not `cat`: with an unresolvable PATH, `$(cat)` yields an empty
# string, the pre-filter below sees no search word, and the gate allows
# everything (~/.claude-knowledge/rules/hook-fail-closed-and-payload.md §2: no external commands in the deny path). `read -d ''` reads to EOF and returns 1 there.
INPUT=""
IFS= read -r -d '' INPUT || true
if [[ -z "$INPUT" ]]; then
  health_log "block" "cannot_evaluate:empty_payload"
  printf '%s\n' "🚨 BLOCKED: recursive-search-env-guard received an empty payload and cannot evaluate this call." >&2
  exit 2
fi

# Cheap pre-filter in builtins only: a payload that does not even contain one
# of the search command names cannot be a recursive search. Everything else is
# parsed properly below.
if [[ ! "$INPUT" =~ (^|[^A-Za-z0-9_])(grep|egrep|fgrep|rg|ag|find|xargs)([^A-Za-z0-9_]|$) ]]; then
  exit 0
fi

PY_BIN="$(command -v python3 2>/dev/null || true)"
if [[ -z "$PY_BIN" ]]; then
  health_log "block" "cannot_evaluate:no_python3"
  printf '%s\n' "🚨 BLOCKED: recursive-search-env-guard could not evaluate this command (python3 is not resolvable on PATH)." >&2
  printf '%s\n' "It blocks recursive searches over trees that contain env files. Fix python3, then retry." >&2
  exit 2
fi

read -r -d '' PY <<'PYEOF'
import fnmatch, glob, json, os, shlex, sys

MAX_ENTRIES = 40000
MAX_DEPTH = 8
PRUNE_DIRS = {"node_modules", ".git", ".next", ".venv", "venv", "__pycache__", ".turbo"}
TEMPLATES = {".env.example", ".env.template", ".env.sample"}
READERS = {"cat", "grep", "egrep", "fgrep", "rg", "ag", "head", "tail", "less", "more",
           "strings", "awk", "gawk", "sed", "xxd", "od", "base64", "python", "python3",
           "node", "perl", "ruby", "bat", "jq"}
OPS = {"|", "||", "&&", ";", "&", "(", ")", "|&", ";;"}

class CannotEvaluate(Exception):
    pass

def is_env_name(name):
    if name in TEMPLATES:
        return False
    return name == ".env" or name.startswith(".env.") or name == ".envrc" or (
        name.endswith(".env") and len(name) > 4)

CODEX_UNKNOWN_CWD = False

def strip_prefix(tok):
    while tok.startswith("$(") or tok.startswith("`"):
        tok = tok[2:] if tok.startswith("$(") else tok[1:]
    return tok

def resolve_paths(raw_paths, cwd):
    out = []
    for p in raw_paths:
        if "$" in p or "`" in p:
            raise CannotEvaluate(f"search root is not a literal path: {p}")
        p = os.path.expanduser(p)
        if not os.path.isabs(p) and CODEX_UNKNOWN_CWD:
            # Codex exec_command takes a `workdir` that is not in the hook
            # payload, so a relative root may point anywhere (2026-10-07).
            raise CannotEvaluate(f"relative search root under Codex (its workdir is not visible to hooks): {p}; use an absolute path")
        if not os.path.isabs(p):
            p = os.path.join(cwd, p)
        if any(c in p for c in "*?["):
            out.extend(glob.glob(p))
        else:
            out.append(p)
    return [p for p in out if os.path.exists(p)]

def find_env_files(roots, prune_globs=()):
    found, seen = [], 0
    for root in roots:
        if os.path.isfile(root):
            if is_env_name(os.path.basename(root)):
                found.append(root)
            continue
        base_depth = root.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root):
            seen += len(dirnames) + len(filenames)
            if seen > MAX_ENTRIES:
                raise CannotEvaluate(f"search tree is too large to check (> {MAX_ENTRIES} entries): {root}")
            depth = dirpath.count(os.sep) - base_depth
            dirnames[:] = [d for d in dirnames if d not in PRUNE_DIRS
                           and not any(fnmatch.fnmatch(d, g) for g in prune_globs)]
            if depth >= MAX_DEPTH:
                # Deeper than we walk: we cannot say it is clean.
                if dirnames:
                    raise CannotEvaluate(f"search tree is deeper than {MAX_DEPTH} levels: {root}")
            for f in filenames:
                if is_env_name(f):
                    found.append(os.path.join(dirpath, f))
    return found

def split_segments(command):
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError as e:
        raise CannotEvaluate(f"command could not be tokenised ({e})")
    segs, cur, seps = [], [], []
    for t in tokens:
        if t in OPS:
            if cur:
                segs.append(cur); seps.append(t)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur); seps.append("")
    return segs, seps

def command_word(seg):
    i = 0
    while i < len(seg):
        t = strip_prefix(seg[i])
        if "=" in t and not t.startswith("-") and t.split("=", 1)[0].isidentifier():
            i += 1; continue
        if t in ("sudo", "command", "time", "nice", "env", "exec", "noglob"):
            i += 1; continue
        if t == "rtk":
            i += 1
            if i < len(seg) and seg[i] == "proxy":
                i += 1
            continue
        return os.path.basename(t), i
    return "", len(seg)

# ---------------------------------------------------------------- grep
GREP_LONG_WITH_ARG = {"--regexp", "--file", "--max-count", "--after-context", "--before-context",
                      "--context", "--directories", "--devices", "--exclude", "--include",
                      "--exclude-dir", "--exclude-from", "--label", "--binary-files"}

def analyse_grep(args):
    recursive, pattern_given, positionals = False, False, []
    excludes, includes, exclude_dirs = [], [], []
    i, only_pos = 0, False
    while i < len(args):
        t = args[i]
        if only_pos or not t.startswith("-") or t == "-":
            positionals.append(t); i += 1; continue
        if t == "--":
            only_pos = True; i += 1; continue
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in GREP_LONG_WITH_ARG and not eq:
                val = args[i + 1] if i + 1 < len(args) else ""
                i += 1
            if name in ("--recursive", "--dereference-recursive"):
                recursive = True
            elif name == "--directories" and val == "recurse":
                recursive = True
            elif name in ("--regexp", "--file"):
                pattern_given = True
            elif name == "--exclude":
                excludes.append(val)
            elif name == "--include":
                includes.append(val)
            elif name == "--exclude-dir":
                exclude_dirs.append(val)
            i += 1; continue
        cluster = t[1:]
        for j, ch in enumerate(cluster):
            if ch in "rR":
                recursive = True
            if ch in "efmABCdD":
                rest = cluster[j + 1:]
                val = rest if rest else (args[i + 1] if i + 1 < len(args) else "")
                if not rest:
                    i += 1
                if ch in "ef":
                    pattern_given = True
                if ch == "d" and val == "recurse":
                    recursive = True
                break
        i += 1
    if not recursive:
        return None
    paths = positionals if pattern_given else positionals[1:]
    return {"roots": paths or ["."], "exclude": excludes, "include": includes, "prune": exclude_dirs}

# ---------------------------------------------------------------- rg / ag
RG_SHORT_WITH_ARG = set("efgtTmABCjMrE")

def analyse_rg(args, tool):
    hidden, u_count, pattern_given, positionals = False, 0, False, []
    neg_globs, pos_globs = [], []
    i, only_pos = 0, False
    while i < len(args):
        t = args[i]
        if only_pos or not t.startswith("-") or t == "-":
            positionals.append(t); i += 1; continue
        if t == "--":
            only_pos = True; i += 1; continue
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            takes = name in ("--regexp", "--file", "--glob", "--iglob", "--type", "--type-not",
                             "--max-count", "--after-context", "--before-context", "--context",
                             "--threads", "--max-columns", "--replace", "--encoding", "--ignore-file",
                             "--path-to-ignore", "--file-search-regex", "--depth", "--max-depth")
            if takes and not eq:
                val = args[i + 1] if i + 1 < len(args) else ""
                i += 1
            if name in ("--hidden", "--all-text"):
                hidden = hidden or name == "--hidden"
            elif name == "--unrestricted":
                u_count += 1
            elif name in ("--glob", "--iglob"):
                (neg_globs if val.startswith("!") else pos_globs).append(val.lstrip("!"))
            elif name in ("--regexp", "--file"):
                pattern_given = True
            i += 1; continue
        cluster = t[1:]
        for j, ch in enumerate(cluster):
            if ch == ".":
                hidden = True
            elif ch == "u":
                u_count += 1
            elif ch in RG_SHORT_WITH_ARG and tool == "rg":
                rest = cluster[j + 1:]
                val = rest if rest else (args[i + 1] if i + 1 < len(args) else "")
                if not rest:
                    i += 1
                if ch == "g":
                    (neg_globs if val.startswith("!") else pos_globs).append(val.lstrip("!"))
                if ch in "ef":
                    pattern_given = True
                break
        i += 1
    if tool == "ag":
        hidden = hidden or u_count >= 1
    elif u_count >= 2:
        hidden = True
    if not hidden:
        return None
    paths = positionals if pattern_given else positionals[1:]
    return {"roots": paths or ["."], "exclude": neg_globs, "include": pos_globs, "prune": []}

# ---------------------------------------------------------------- find
def analyse_find(args, piped_to_reader):
    roots, i = [], 0
    while i < len(args) and not (args[i].startswith("-") or args[i] in ("(", "!", ")")):
        roots.append(args[i]); i += 1
    rest = args[i:]
    reads = piped_to_reader
    neg, pos = [], []
    k = 0
    while k < len(rest):
        t = rest[k]
        if t in ("-exec", "-execdir", "-ok", "-okdir") and k + 1 < len(rest):
            if os.path.basename(strip_prefix(rest[k + 1])) in READERS:
                reads = True
        if t in ("-name", "-iname", "-path", "-ipath", "-wholename") and k + 1 < len(rest):
            negated = k > 0 and rest[k - 1] in ("!", "-not")
            (neg if negated else pos).append(rest[k + 1])
            k += 1
        k += 1
    if not reads:
        return None
    return {"roots": roots or ["."], "exclude": neg, "include": pos, "prune": []}

def filtered_out(path, root_hint, excludes, includes):
    name = os.path.basename(path)
    candidates = {name, path}
    for g in excludes:
        if any(fnmatch.fnmatch(c, g) or fnmatch.fnmatch(c, "*/" + g.lstrip("/")) for c in candidates):
            return True
    if includes:
        if not any(fnmatch.fnmatch(c, g) or fnmatch.fnmatch(c, "*/" + g.lstrip("/"))
                   for g in includes for c in candidates):
            return True
    return False

def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except Exception:
        raise CannotEvaluate("payload was not parseable JSON")
    if payload.get("tool_name") != "Bash":
        return 0, None
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        raise CannotEvaluate("tool_input.command is missing")
    workdir = (payload.get("tool_input") or {}).get("workdir")
    cwd = (workdir if isinstance(workdir, str) and os.path.isabs(workdir) else None) or payload.get("cwd") or os.getcwd()
    global CODEX_UNKNOWN_CWD
    CODEX_UNKNOWN_CWD = os.environ.get("CODEX_HOOK") == "1" and not (isinstance(workdir, str) and os.path.isabs(workdir))
    segs, seps = split_segments(command)
    problems = []
    for idx, seg in enumerate(segs):
        word, at = command_word(seg)
        args = seg[at + 1:]
        spec = None
        if word in ("grep", "egrep", "fgrep", "ggrep"):
            spec = analyse_grep(args)
        elif word in ("rg", "ag"):
            spec = analyse_rg(args, word)
        elif word == "git" and args[:1] == ["grep"] and any(a in ("--no-index", "--untracked") for a in args):
            spec = analyse_grep(["-r"] + args[1:])
        elif word == "find":
            nxt_reader = False
            if seps[idx] == "|" and idx + 1 < len(segs):
                w2, at2 = command_word(segs[idx + 1])
                if w2 == "xargs":
                    tail = [t for t in segs[idx + 1][at2 + 1:] if not t.startswith("-")]
                    nxt_reader = bool(tail) and os.path.basename(tail[0]) in READERS
            spec = analyse_find(args, nxt_reader)
        if spec is None:
            continue
        roots = resolve_paths(spec["roots"], cwd)
        envs = find_env_files(roots, spec["prune"])
        exposed = [e for e in envs if not filtered_out(e, roots, spec["exclude"], spec["include"])]
        if exposed:
            shown = [os.path.relpath(e, cwd) if e.startswith(cwd) else e for e in exposed[:5]]
            problems.append((word, shown, len(exposed)))
    if not problems:
        return 0, None
    return 2, problems

try:
    code, problems = main()
except CannotEvaluate as e:
    print(f"CANNOT_EVALUATE\t{e}")
    sys.exit(3)
if code == 2:
    for word, shown, n in problems:
        print(f"BLOCK\t{word}\t{n}\t{', '.join(shown)}")
sys.exit(code)
PYEOF

RESULT="$(printf '%s' "$INPUT" | "$PY_BIN" -c "$PY" 2>&1)"
RC=$?

if [[ $RC -eq 0 ]]; then
  health_log "allow" "evaluated"
  exit 0
fi

if [[ $RC -eq 2 ]]; then
  health_log "block" "env_in_search_tree:${RESULT//$'\n'/ | }"
  printf '%s\n' "🚨 BLOCKED: this recursive search would read local env files it does not name." >&2
  printf '%s\n' "$RESULT" | while IFS=$'\t' read -r _ word n shown; do
    printf '%s\n' "  ${word}: ${n} env file(s) in the search tree, e.g. ${shown}" >&2
  done
  printf '%s\n' "" >&2
  printf '%s\n' "Their values would be printed into the transcript." >&2
  printf '%s\n' "Retry with one of:" >&2
  printf '%s\n' "  - narrow the path to directories without env files (e.g. src/ scripts/ docs/)" >&2
  printf '%s\n' "  - grep: --exclude='.env*' --exclude='.envrc' --exclude='*.env'" >&2
  printf '%s\n' "  - rg:   drop --hidden/-uu, or add -g '!.env*' -g '!.envrc' -g '!*.env'" >&2
  printf '%s\n' "  - find: add ! -name '.env*' ! -name '.envrc' ! -name '*.env'" >&2
  exit 2
fi

# 3 = the evaluator said it cannot decide; anything else = the evaluator broke.
health_log "block" "cannot_evaluate:rc=${RC}:${RESULT//$'\n'/ | }"
printf '%s\n' "🚨 BLOCKED: recursive-search-env-guard could not tell whether this search reads env files." >&2
printf '%s\n' "  reason: ${RESULT//$'\n'/ | }" >&2
printf '%s\n' "Use a literal path without env files, or add an explicit exclusion (grep --exclude='.env*', rg -g '!.env*', find ! -name '.env*')." >&2
exit 2
