#!/bin/bash
# secret-guard.sh — PreToolUse hook that guards two categories of sensitive
# assets on two axes:
#
#   Category A — intrinsically secret files (env files, private keys, signing
#     keys, SSH keys, service accounts). These files must never be read,
#     edited, written, grepped, or cat'd in any form.
#       .env and .env.{local,production,development,staging,test}(.local),
#       *.p8, AuthKey_*, *.pem, *.keystore, service-account*.json,
#       service_account*.json, id_rsa, id_ed25519, id_dsa, id_ecdsa,
#       and anything under ~/.ssh/id_*, ~/.ssh/*.pem
#     Excluded from the above (allowed as harmless templates):
#       .env.example, .env.template, .env.sample
#
#   Category B — secret storage directories (.secrets/, secrets/, .credentials/,
#     credentials/): adding them to git is blocked.
#
# Enforcement:
#   Read/Edit/Write/Grep:
#     - Block Category A paths.
#     - Allow Category B paths (legitimate storage workflow).
#   Bash:
#     - Block any command string referencing a Category A path (cat, less,
#       echo, printf, git, anything).
#     - Block git add/commit/push/stash commands that reference Category B
#       paths (directly or via bulk-stage scan of untracked + staged files).

set -uo pipefail

# Ensure Homebrew prefix is reachable. Claude Code GUI sessions inherit a slim PATH
# that omits /opt/homebrew/bin (Apple Silicon) and /usr/local/bin (Intel Mac), which
# would otherwise make `jq` (Homebrew-installed) unresolvable and cause this
# fail-closed security guard to be silently disabled. Append rather than prepend
# so user-customised PATH wins.
PATH_FORTIFIED=0
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin"; PATH_FORTIFIED=1 ;;
esac
# /usr/bin and /bin too: jq may be /usr/bin/jq rather than a Homebrew
# binary, so fortifying only the Homebrew prefixes does not actually guarantee
# jq resolves. Under `env -i` neither would.
case ":${PATH:-}:" in
  *:/usr/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/bin"; PATH_FORTIFIED=1 ;;
esac
export PATH

# ---------------------------------------------------------------------------
# A gate that cannot evaluate its policy must BLOCK, not wave the call through
# ---------------------------------------------------------------------------
# Why: if jq cannot be resolved, `.tool_name` comes back empty and a `case`
# would fall through to `*)` and allow the call. A guard that cannot read its
# input must block instead. It must also exit 2, not 1: Claude Code treats
# exit 1 as a NON-BLOCKING error (docs: "only exit code 2 blocks the action
# ... treats exit code 1 as a non-blocking error and proceeds with the
# action"). The other guards in this directory follow the same rule.
gate_cannot_evaluate() {
  local why="$1"
  cat >&2 <<EOF
🚨 BLOCKED: secret-guard could not evaluate this call (${why}).

This guard blocks reads and writes of credential files. It cannot tell whether
this call is safe, so it refuses instead of allowing it.

Fix the guard's own dependency, then retry:
  - \`command -v jq\`  — must resolve (expected /usr/bin/jq or a Homebrew prefix)
  - if jq is missing:  \`brew install jq\`
EOF
  exit 2
}

command -v jq >/dev/null 2>&1 || gate_cannot_evaluate "jq is not resolvable on PATH"

HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/secret-guard.log}"
HOOK_HEALTH_LOG_MAX_LINES="${HOOK_HEALTH_LOG_MAX_LINES:-10000}"

iso8601() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }

health_log() {
  local verdict="$1" reason="$2"
  local ts
  ts=$(iso8601)
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$ts" "$verdict" "$(printf '%s' "$reason" | sed 's/"/\\"/g')" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true
  # Minimal rotation: when the line-count threshold is exceeded, keep the
  # latter half. Codex Phase 2.5 [High] mitigation: protect the
  # tail-then-mv sequence with an mkdir-based advisory lock so concurrent
  # hook invocations do not corrupt the file or lose records.
  if [[ -f "$HOOK_HEALTH_LOG" ]]; then
    local lc
    lc=$(wc -l < "$HOOK_HEALTH_LOG" 2>/dev/null || echo 0)
    if [[ "$lc" -ge "$HOOK_HEALTH_LOG_MAX_LINES" ]]; then
      local lock_dir="${HOOK_HEALTH_LOG}.lock"
      if mkdir "$lock_dir" 2>/dev/null; then
        # PID stamp for stale lock diagnosis (and future PID-based liveness).
        echo $$ > "$lock_dir/.pid" 2>/dev/null || true
        local half=$((HOOK_HEALTH_LOG_MAX_LINES / 2))
        tail -n "$half" "$HOOK_HEALTH_LOG" > "${HOOK_HEALTH_LOG}.tmp" 2>/dev/null \
          && mv "${HOOK_HEALTH_LOG}.tmp" "$HOOK_HEALTH_LOG" 2>/dev/null \
          || rm -f "${HOOK_HEALTH_LOG}.tmp" 2>/dev/null
        # rm -rf (not rmdir) so the .pid file inside the lock dir is removed.
        rm -rf "$lock_dir" 2>/dev/null || true
      else
        # Lock acquisition failed. If the lock dir is older than 30 seconds
        # the previous holder likely crashed (Codex Phase 6 [High] stale-lock
        # mitigation): force-remove so the next invocation can retry rotation.
        local lock_age=0
        if [[ -d "$lock_dir" ]]; then
          local lock_mtime
          lock_mtime=$(stat -f %m "$lock_dir" 2>/dev/null || echo 0)
          if [[ "$lock_mtime" != "0" ]]; then
            lock_age=$(( $(date +%s) - lock_mtime ))
          fi
        fi
        if (( lock_age > 30 )); then
          rm -rf "$lock_dir" 2>/dev/null || true
        fi
        # If younger than 30s, another invocation is actively rotating; skip.
      fi
    fi
  fi
}

if [[ "$PATH_FORTIFIED" == "1" ]]; then
  health_log "info" "path_fortified" || true
fi

INPUT=$(cat)

# Malformed payload is also "cannot evaluate". Distinguished from an unknown
# tool name (handled by `*)` below, which stays exit 0 — a tool this guard was
# never asked about is not a policy failure).
printf '%s' "$INPUT" | jq -e . >/dev/null 2>&1 || gate_cannot_evaluate "the hook payload was not parseable JSON"

TOOL_NAME=$(echo "$INPUT" | jq -r '.tool_name // empty' 2>/dev/null)

case "$TOOL_NAME" in
  Read|Edit|Write)
    TARGET=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty' 2>/dev/null)
    ;;
  Grep)
    TARGET=$(echo "$INPUT" | jq -r '.tool_input.path // empty' 2>/dev/null)
    ;;
  Bash)
    TARGET=$(echo "$INPUT" | jq -r '.tool_input.command // empty' 2>/dev/null)
    ;;
  apply_patch)
    # Codex file edits: the whole patch text arrives in tool_input.command.
    # Only the file-header lines are paths; the body is NOT scanned (a patch
    # that mentions ".env" in code or docs must not be blocked).
    TARGET=$(echo "$INPUT" | jq -r '.tool_input.command // empty' 2>/dev/null)
    ;;
  *)
    exit 0
    ;;
esac

if [[ -z "$TARGET" ]]; then
  exit 0
fi

# Category A: intrinsically secret files (full path patterns)
CAT_A_RE='((^|/)\.env($|\.(local|production|development|staging|test)(\.local)?$))|((^|/)[^/]+\.p8$)|((^|/)AuthKey_[^/]*$)|((^|/)[^/]+\.pem$)|((^|/)[^/]+\.keystore$)|((^|/)service[-_]account[^/]*\.json$)|((^|/)id_(rsa|ed25519|dsa|ecdsa)(\.pub)?$)|(/\.ssh/id_)|(/\.ssh/[^/]+\.pem$)'

# Category B: secret storage directories
CAT_B_RE='((^|/)\.secrets(/|$))|((^|/)secrets(/|$))|((^|/)\.credentials(/|$))|((^|/)credentials(/|$))'

is_template() {
  [[ "$1" =~ \.env\.(example|template|sample)$ ]]
}

is_cat_a() {
  local p="$1"
  is_template "$p" && return 1
  [[ "$p" =~ $CAT_A_RE ]]
}

is_cat_b() {
  local p="$1"
  [[ "$p" =~ $CAT_B_RE ]]
}

# --- Codex apply_patch: check every file the patch adds/updates/deletes/moves ---
if [[ "$TOOL_NAME" == "apply_patch" ]]; then
  while IFS= read -r ppath; do
    [[ -z "$ppath" ]] && continue
    if is_cat_a "$ppath"; then
      health_log "block" "apply_patch_cat_a:$(basename "$ppath")" || true
      echo "Blocked: patch touches sensitive file '$(basename "$ppath")'." >&2
      exit 2
    fi
  done < <(printf '%s\n' "$TARGET" \
             | grep -E '^[[:space:]]*\*\*\*[[:space:]]*(Add File|Update File|Delete File|Move to):' \
             | sed -E 's/^[[:space:]]*\*\*\*[[:space:]]*(Add File|Update File|Delete File|Move to):[[:space:]]*//; s/[[:space:]]+$//' || true)
  # Fail closed on header-like lines the extractor above did not understand
  # (case variants etc.): Codex's own applier tolerates leading whitespace, so
  # anything header-shaped we cannot parse is treated as unevaluable.
  if printf '%s\n' "$TARGET" | grep -iqE '^[[:space:]]*\*\*\*[[:space:]]*(add|update|delete)[[:space:]]+file|^[[:space:]]*\*\*\*[[:space:]]*move[[:space:]]+to' \
     && printf '%s\n' "$TARGET" | grep -iE '^[[:space:]]*\*\*\*[[:space:]]*(add|update|delete)[[:space:]]+file|^[[:space:]]*\*\*\*[[:space:]]*move[[:space:]]+to' \
        | grep -vqE '^[[:space:]]*\*\*\*[[:space:]]*(Add File|Update File|Delete File|Move to):'; then
    health_log "block" "apply_patch_unparsed_header" || true
    echo "Blocked: patch has a file header this guard cannot parse; use the standard '*** Update File: <path>' form." >&2
    exit 2
  fi
  exit 0
fi

# --- File-based tools (Read/Edit/Write/Grep) ---
if [[ "$TOOL_NAME" != "Bash" ]]; then
  if is_cat_a "$TARGET"; then
    health_log "block" "file_tool_cat_a:${TOOL_NAME}:$(basename "$TARGET")" || true
    echo "Blocked: access to sensitive file '$(basename "$TARGET")' is not allowed." >&2
    exit 2
  fi
  # Category B (.secrets/, credentials/, etc.) is allowed for file tools.
  exit 0
fi

# --- Bash tool ---
CMD="$TARGET"

# Extract path-like tokens from the command so regex anchors (^|/) apply
# cleanly to each candidate individually. A "path-like token" is any run
# of [./a-zA-Z0-9_-] characters.
tokenize() {
  echo "$1" | grep -oE '[./a-zA-Z0-9_-]+' || true
}

# Neutralise backslash-escaped dots before tokenising. `\.` can only appear
# in a regex/sed pattern argument (e.g. `grep 'process\.env'`, `'^\.env'`),
# never in a literal secret-file path; without this, the tokenizer splits
# `process\.env` at the backslash and the resulting `.env` token
# false-positives as a secret file reference.
CMD_SCAN=${CMD//\\./_}

# 1. Category A path references anywhere in the Bash command → block.
while IFS= read -r token; do
  [[ -z "$token" ]] && continue
  if is_cat_a "$token"; then
    health_log "block" "bash_cat_a:$token" || true
    echo "Blocked: Bash command references sensitive file '$token'." >&2
    exit 2
  fi
done < <(tokenize "$CMD_SCAN")

# 1b. Commands that print API keys in full (`supabase projects api-keys`
#     prints every key, service_role included). Listing names/types through
#     jq is allowed; anything else — or --reveal — is not.
#     The user can still run it themselves with `!`.
#
#     Detection rules (tests pin every shape):
#     - Detection keys on the SUBCOMMAND `projects api-keys`, not on the
#       `supabase` token, so $(...), subshells, `bash -c '...'`, absolute
#       binary paths, npx/env prefixes and global flags before `projects`
#       are all seen. Continuations (backslash-newline) are joined and lone
#       backslashes dropped first (`supa\base`); quotes are ignored for
#       detection (`projects "api-keys"`).
#     - The Management API (`.../v1/projects/<ref>/api-keys`) is blocked for
#       any client (curl/wget/httpie/...), with no jq allowance.
#     - Allowed only when EVERY segment (split on ; && || & newline) that
#       contains the subcommand is exactly
#         [prefix] projects api-keys [args] [2>&1|2>/dev/null] | jq [-c] '[.[] | {name, type}]'
#       with nothing after it: no second pipe, no redirect to a file, no `#`
#       comment, no $(...)/backticks/parens. --help / -h is let through.
#     - --reveal, --debug and --log-level block in every segment (debug logs
#       go to stderr, which jq never filters).
#     Accepted false positives (fail closed on purpose): text that only
#     MENTIONS the subcommand — `git commit -m "..."` messages, heredoc
#     bodies, `grep "supabase projects api-keys" docs/` — cannot be told
#     apart from running it without a shell parser. They are blocked; use
#     reword.
#
#     Further rules (A-R1..A-R5):
#     - A-R1: backslashes are dropped for DETECTION only. The allow match runs
#       on the command with only backslash-newline continuations joined, and
#       a backslash anywhere in a subcommand segment blocks (`x \| jq ...`
#       hands jq's text to the shell as plain arguments; jq never runs).
#     - A-R2: if the subcommand appears anywhere, the whole command may not
#       redefine what `jq` resolves to: no `jq()` / `function` / `alias` /
#       `hash` / `enable` / `source` / `.` / `eval` / `export` / `declare` /
#       `typeset`, no PATH / BASH_ENV / ENV assignment.
#     - A-R3: the prefix before `projects api-keys` is an allowlist:
#       [VAR=val ...] [env VAR=val ...] (npx [-y] supabase[@ver] |
#       [/abs/]supabase) [global flags [value]]. Any other leading command
#       (script, sh -c, eval, xargs, nohup, ...) blocks, --help included.
#     - A-R4: Management API URLs are matched after percent-decoding
#       alphanumerics and - . /, lowercasing, and collapsing `//` and `/./`;
#       anything between `v1/projects/` and `api-keys` in one word matches
#       (covers `x/../api-keys`).
#     - A-R5: exactly one outer `bash|sh|zsh -c|-lc '...'` (or "..." without
#       $ ` \) layer around the whole command is peeled before the segment
#       check, because Codex may wrap commands that way. Everything inside is
#       judged as usual; a second layer blocks.
SG_AK_NL=$'\n'
SG_AK_RAW=${CMD//\\${SG_AK_NL}/}      # continuations joined; backslashes kept for the allow match
SG_AK_CMD=${SG_AK_RAW//\\/}           # detection only: drop lone backslashes (supa\base)
SG_AK_DQ='"'; SG_AK_SQ="'"
sg_ak_unquote() { local s=${1//$SG_AK_DQ/}; printf '%s' "${s//$SG_AK_SQ/}"; }
# Percent-decode the characters a URL path needs to spell `api-keys`
# (alphanumerics and - . /), lowercase, and collapse `//` and `/./`.
sg_ak_url_norm() {
  local s=$1 code ch lo up
  if [[ "$s" == *%* ]]; then
    for code in 45 46 47 {48..57} {65..90} {97..122}; do
      lo=$(printf '%02x' "$code"); up=$(printf '%02X' "$code")
      ch=$(printf "\\x$lo")
      s=${s//%$lo/$ch}
      s=${s//%$up/$ch}
    done
  fi
  s=$(printf '%s' "$s" | tr '[:upper:]' '[:lower:]')
  while [[ "$s" == *//* || "$s" == */./* ]]; do
    s=${s//\/\//\/}
    s=${s//\/.\//\/}
  done
  printf '%s' "$s"
}
SG_AK_SUBCMD_RE='(^|[^[:alnum:]_-])projects[[:space:]]+api-keys([^[:alnum:]_-]|$)'
SG_AK_URL_RE='v1/projects/[^[:space:]]*api-keys'
SG_AK_FLAG_RE='(^|[[:space:]])--(reveal|debug|log-level)([=[:space:]]|$)'
SG_AK_HELP_RE='(^|[[:space:]])(--help|-h)([[:space:]]|$)'
SG_AK_SHADOW_RE='(^|[^[:alnum:]_.-])jq[[:space:]]*\(\)|(^|[[:space:];&|({])(function|alias|hash|enable|source|\.|eval|export|declare|typeset)([[:space:]]|$)|(^|[^[:alnum:]_])(PATH|BASH_ENV|ENV)\+?='
SG_AK_C='[^|#`()<>;&\]'               # one char of a plain arg: no pipe/comment/subst/redirect/backslash
SG_AK_W='[^[:space:]|#`()<>;&\"'"'"']' # one char of a plain prefix word: also no quotes
SG_AK_ASSIGN="[A-Za-z_][A-Za-z0-9_]*=${SG_AK_W}*"
SG_AK_BIN="(npx([[:space:]]+(-y|--yes))?[[:space:]]+supabase(@${SG_AK_W}+)?|(${SG_AK_W}*/)?supabase)"
SG_AK_GFLAG="[[:space:]]+-${SG_AK_W}*([[:space:]]+[^-[:space:]|#\`()<>;&\\\"'][^[:space:]|#\`()<>;&\\\"']*)?"
SG_AK_PREFIX="^[[:space:]]*(${SG_AK_ASSIGN}[[:space:]]+)*(env([[:space:]]+${SG_AK_ASSIGN})*[[:space:]]+)?${SG_AK_BIN}(${SG_AK_GFLAG})*[[:space:]]+projects[[:space:]]+api-keys"
SG_AK_JQ='\[[[:space:]]*\.\[\][[:space:]]*\|[[:space:]]*\{[[:space:]]*name[[:space:]]*,[[:space:]]*type[[:space:]]*\}[[:space:]]*\]'
SG_AK_ALLOWED_RE="${SG_AK_PREFIX}([[:space:]]${SG_AK_C}*)?(__SG_ERR2OUT__|2>[[:space:]]*/dev/null)?[[:space:]]*\\|[[:space:]]*jq[[:space:]]+(-c[[:space:]]+)?('${SG_AK_JQ}'|\"${SG_AK_JQ}\")[[:space:]]*\$"
SG_AK_HELP_OK_RE="${SG_AK_PREFIX}([[:space:]][^|#\`()<>;&\\\"']*)?\$"
SG_AK_WRAP_SQ="^[[:space:]]*(/bin/|/usr/bin/)?(bash|sh|zsh)[[:space:]]+-l?c[[:space:]]+'([^']*)'[[:space:]]*\$"
SG_AK_WRAP_DQ="^[[:space:]]*(/bin/|/usr/bin/)?(bash|sh|zsh)[[:space:]]+-l?c[[:space:]]+\"([^\"\$\`\\]*)\"[[:space:]]*\$"

sg_ak_block() {
  health_log "block" "$1" || true
  echo "Blocked: $2 Allowed: supabase projects api-keys --project-ref <ref> -o json | jq '[.[] | {name, type}]' (names/types only, one jq, nothing after it), or --help. Otherwise let the user run it with '!'." >&2
  exit 2
}

SG_AK_DETECT=$(sg_ak_unquote "$SG_AK_CMD")
if [[ "$(sg_ak_url_norm "$SG_AK_DETECT")" =~ $SG_AK_URL_RE ]]; then
  sg_ak_block "supabase_api_keys_mgmt_api" "the Supabase Management API api-keys endpoint returns key values."
fi
if [[ "$SG_AK_DETECT" =~ $SG_AK_SUBCMD_RE ]]; then
  if [[ "$SG_AK_DETECT" =~ $SG_AK_SHADOW_RE ]]; then
    sg_ak_block "supabase_api_keys_jq_shadow" "'projects api-keys' together with a jq/PATH redefinition (function, alias, hash, source, eval, export, PATH=) cannot be trusted to filter."
  fi
  # Peel exactly one outer `bash -lc '...'` layer (A-R5).
  if [[ "$SG_AK_RAW" =~ $SG_AK_WRAP_SQ || "$SG_AK_RAW" =~ $SG_AK_WRAP_DQ ]]; then
    SG_AK_RAW=${BASH_REMATCH[3]}
  fi
  # Protect `2>&1` from the `&` split, then split into segments.
  SG_AK_SEGS=${SG_AK_RAW//2>&1/ __SG_ERR2OUT__ }
  SG_AK_SEGS=${SG_AK_SEGS//&&/$SG_AK_NL}
  SG_AK_SEGS=${SG_AK_SEGS//||/$SG_AK_NL}
  SG_AK_SEGS=${SG_AK_SEGS//;/$SG_AK_NL}
  SG_AK_SEGS=${SG_AK_SEGS//&/$SG_AK_NL}
  while IFS= read -r sg_ak_seg; do
    sg_ak_seg_d=$(sg_ak_unquote "${sg_ak_seg//\\/}")
    [[ "$sg_ak_seg_d" =~ $SG_AK_SUBCMD_RE ]] || continue
    if [[ "$sg_ak_seg_d" =~ $SG_AK_FLAG_RE ]]; then
      sg_ak_block "supabase_api_keys_flag" "'projects api-keys' with --reveal/--debug/--log-level can print key values."
    fi
    if [[ "$sg_ak_seg" == *\\* ]]; then
      sg_ak_block "supabase_api_keys_full_output" "'projects api-keys' with a backslash (escaped pipe or quote) is not a plain pipeline."
    fi
    if [[ "$sg_ak_seg_d" =~ $SG_AK_HELP_RE ]]; then
      sg_ak_h=${sg_ak_seg//2>\/dev\/null/}
      sg_ak_h=${sg_ak_h//2> \/dev\/null/}
      if ! [[ "$sg_ak_h" =~ [\`\(\)\#\<\>] ]] && [[ "${sg_ak_h%%|*}" =~ $SG_AK_HELP_OK_RE ]] \
         && [[ "${sg_ak_h%%|*}" =~ $SG_AK_HELP_RE ]]; then
        continue
      fi
    fi
    # Strip trailing whitespace before the anchored match.
    sg_ak_seg="${sg_ak_seg%"${sg_ak_seg##*[![:space:]]}"}"
    [[ "$sg_ak_seg" =~ $SG_AK_ALLOWED_RE ]] && continue
    sg_ak_block "supabase_api_keys_full_output" "'projects api-keys' prints key values."
  done <<< "$SG_AK_SEGS"
fi

# 2. git commands: block direct references to Category B paths.
is_git_command() {
  echo "$CMD" | grep -qE '(^|[;&|]| )git[[:space:]]+(add|commit|push|stash|mv|rm)\b'
}

if is_git_command; then
  while IFS= read -r token; do
    [[ -z "$token" ]] && continue
    if is_cat_b "$token"; then
      health_log "block" "git_cat_b:$token" || true
      echo "Blocked: git command references secret directory '$token'." >&2
      exit 2
    fi
  done < <(tokenize "$CMD")

  # 3. Bulk staging: `git add .`, `git add -A`, `git add --all`, `git add -a`,
  #    or `git commit -a[m]` / `git commit --all`. Scan the repo's untracked
  #    and staged files for secrets.
  is_bulk() {
    echo "$CMD" | grep -qE '(^|[;&|]| )git[[:space:]]+add[[:space:]]+(\.|-A\b|-a\b|--all\b)' && return 0
    echo "$CMD" | grep -qE '(^|[;&|]| )git[[:space:]]+commit\b[^;&|]*([[:space:]]-[a-zA-Z]*[aA][a-zA-Z]*\b|[[:space:]]--all\b)' && return 0
    return 1
  }

  # Under Codex the hook cwd is not the command's workdir (exec_command's
  # `workdir` is not in the payload), so the repo scanned below may be the
  # wrong one. Refuse bulk staging there; explicit paths still work.
  if is_bulk && [[ "${CODEX_HOOK:-}" == "1" ]]; then
    health_log "block" "git_bulk_stage_codex" || true
    echo "Blocked: bulk git add/commit (-A / . / --all / -a) from Codex cannot be checked for secret files (the hook does not see the command's workdir). Stage explicit paths instead." >&2
    exit 2
  fi

  if is_bulk; then
    GIT_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || true)
    if [[ -n "$GIT_ROOT" ]]; then
      CANDIDATES=$(
        {
          git -C "$GIT_ROOT" status --porcelain 2>/dev/null | sed -E 's/^.{2,3}//'
          git -C "$GIT_ROOT" diff --cached --name-only 2>/dev/null
        } | sort -u
      )
      OFFENDERS=""
      while IFS= read -r path; do
        [[ -z "$path" ]] && continue
        is_template "$path" && continue
        if [[ "$path" =~ $CAT_A_RE ]] || [[ "$path" =~ $CAT_B_RE ]]; then
          OFFENDERS+="  - $path"$'\n'
        fi
      done <<< "$CANDIDATES"
      if [[ -n "$OFFENDERS" ]]; then
        # Log offender count + first path only; keep the reason single-line.
        OFFENDER_COUNT=$(printf '%s' "$OFFENDERS" | grep -c '^  - ' || true)
        FIRST_OFFENDER=$(printf '%s' "$OFFENDERS" | head -1 | sed 's/^  - //')
        health_log "block" "git_bulk_stage:count=${OFFENDER_COUNT}:first=$(basename "$FIRST_OFFENDER")" || true
        echo "Blocked: bulk git add/commit would stage sensitive files in $GIT_ROOT:" >&2
        echo "$OFFENDERS" >&2
        echo "Add the offending paths to .gitignore, or stage explicit non-secret files instead." >&2
        exit 2
      fi
    fi
  fi
fi

exit 0
