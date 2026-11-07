#!/bin/bash
# env-redact.sh — Print the KEYS present in a project's .env files with their
# VALUES redacted, so Claude can reason about env configuration (which keys
# exist, which are set vs empty) WITHOUT any secret value entering the
# conversation context / transcript.
#
# WHY THIS EXISTS:
#   secret-guard.sh (PreToolUse) blocks reading .env files because their VALUES
#   are secret and must never enter context. But Claude legitimately needs to
#   know WHICH keys exist — debugging an undefined env var, adding a new key
#   without duplicating one, understanding config. This helper reads .env
#   itself and emits ONLY `KEY=<set>` / `KEY=<empty>`, never the value.
#
#   This is the sanctioned way to check which keys exist without exposing
#   values. It takes a DIRECTORY and resolves the .env paths itself.
#   ==> ALWAYS pass the project directory, NEVER the .env path literally.
#
# Usage:
#   env-redact.sh [DIR]      # DIR defaults to the current working directory
#
# Output: one block per env file found; each line is `KEY=<set>` or
#   `KEY=<empty>`. Comment lines are preserved (with long tokens masked);
#   any other non-key line is shown as redacted. No value content is ever
#   emitted on stdout or stderr.
#
# Templates (.env.example/.template/.sample) are NOT handled here — read them
# directly; secret-guard already allows them and they contain no secrets.

set -uo pipefail

# Homebrew PATH fortification (GUI-launched Claude Code inherits a slim PATH
# that omits /opt/homebrew/bin and /usr/local/bin). Append, never prepend.
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

DIR="${1:-.}"

if [[ ! -d "$DIR" ]]; then
  echo "env-redact: not a directory: $DIR" >&2
  exit 1
fi

# Real env filenames (NOT templates, which are read directly).
CANDIDATES=(
  ".env"
  ".env.local"
  ".env.development" ".env.development.local"
  ".env.production"  ".env.production.local"
  ".env.staging"     ".env.staging.local"
  ".env.test"        ".env.test.local"
)

# Mask any whitespace-free token >= 24 chars inside a comment line, in case a
# secret was pasted into a comment. Keeps short grouping comments readable.
redact_comment() {
  printf '%s\n' "$1" | awk '{for(i=1;i<=NF;i++){if(length($i)>=24)$i="<redacted-token>"}; print}'
}

redact_file() {
  local file="$1"
  local key_count=0
  local out=""
  local line key val trimmed
  while IFS= read -r line || [[ -n "$line" ]]; do
    # Blank line → skip
    if [[ -z "${line//[[:space:]]/}" ]]; then
      continue
    fi
    # Comment line → preserve, but mask any long embedded token
    if [[ "$line" =~ ^[[:space:]]*# ]]; then
      out+="$(redact_comment "$line")"$'\n'
      continue
    fi
    # KEY=... (optionally `export `) → emit redacted
    if [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=(.*)$ ]]; then
      key="${BASH_REMATCH[2]}"
      val="${BASH_REMATCH[3]}"
      # Trim surrounding whitespace for the emptiness check
      trimmed="${val#"${val%%[![:space:]]*}"}"
      trimmed="${trimmed%"${trimmed##*[![:space:]]}"}"
      if [[ -z "$trimmed" || "$trimmed" == '""' || "$trimmed" == "''" ]]; then
        out+="${key}=<empty>"$'\n'
      else
        out+="${key}=<set>"$'\n'
      fi
      key_count=$((key_count + 1))
      continue
    fi
    # Anything else (e.g. a multiline-value continuation) → never echo content
    out+="# <non-key line redacted>"$'\n'
  done < "$file"
  printf '## %s (%d key(s))\n%s' "$(basename "$file")" "$key_count" "$out"
}

ABS_DIR="$(cd "$DIR" 2>/dev/null && pwd)"
echo "# env keys in: ${ABS_DIR:-$DIR}  (values redacted by env-redact.sh)"

found=0
for name in "${CANDIDATES[@]}"; do
  f="$DIR/$name"
  if [[ -f "$f" ]]; then
    found=1
    echo
    redact_file "$f"
  fi
done

if [[ "$found" -eq 0 ]]; then
  echo "(no real .env files found in $DIR — check for a .env.example to read directly)"
fi
