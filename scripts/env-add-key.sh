#!/usr/bin/env bash
# Append or replace one or more keys in a project's local env file, by PROMPTING
# for each value. Nothing sensitive ever reaches a command line, the shell
# history, or a transcript.
#
# ===========================================================================
# WHY THIS EXISTS
# ===========================================================================
# `vercel env add --value "$SECRET"` and `echo "KEY=$SECRET" >> ...` both put
# the value in the command string, which is exactly what
# ~/.claude/hooks/rotation-preflight.sh refuses for HUMAN_INPUT_* keys — the
# value would be permanently recorded. Reading it from the terminal with
# `read -rs` keeps it out of argv and out of history.
#
# It is the WRITE-side counterpart to ~/.claude/scripts/env-redact.sh, which
# reads key presence without values. Same contract: you pass a DIRECTORY, never
# a file path.
#
# ===========================================================================
# USAGE
# ===========================================================================
#   ~/.claude/scripts/env-add-key.sh <project-dir> KEY [KEY...]
#
# Example:
#   ~/.claude/scripts/env-add-key.sh ~/projects/web/my-app \
#       PAYMENT_CLIENT_ID HUMAN_INPUT_ADMIN_PASSWORD
#
# For each KEY it prompts once (input hidden), then:
#   - removes any existing line for that KEY (so re-running REPLACES, never
#     duplicates — a duplicated key is read differently by different parsers)
#   - appends `KEY=value`
#
# It prints ONLY key names and whether each is set. Never a value, never a
# length. Existing keys not named on the command line are left untouched.
set -euo pipefail

TARGET_BASENAME=".env.local"

die() { printf '%s\n' "$*" >&2; exit 1; }

[ $# -ge 2 ] || die "usage: $(basename "$0") <project-dir> KEY [KEY...]"

dir="$1"; shift
[ -d "$dir" ] || die "refused: not a directory: $dir"

# Resolve the file INSIDE the script, so the caller never types the name.
file="${dir%/}/${TARGET_BASENAME}"

# 🚨 Validate BEFORE touching the filesystem. A run that is going to be refused
# must not leave a created file behind — the same "refuse before any side
# effect" ordering the other env scripts follow.
#
# Validate key names before prompting for anything.
#
# 🚨 Written as NEGATIVE patterns on purpose. In shell globs `*` is a wildcard,
# not a repetition operator, so the obvious `[A-Za-z_][A-Za-z0-9_]*` accepts
# "bad-key!" — it reads as "one allowed char, then anything at all". Matching
# the characters that must NOT appear is the form that actually holds.
for key in "$@"; do
  case "$key" in
    "") die "refused: empty env key name" ;;
    [0-9]*) die "refused: env key may not start with a digit: $key" ;;
    *[!A-Za-z0-9_]*) die "refused: not a valid env key name: $key" ;;
  esac
done

if [ ! -e "$file" ]; then
  printf 'note: %s does not exist yet; creating it.\n' "$TARGET_BASENAME"
  : > "$file"
fi
chmod 600 "$file" 2>/dev/null || true

tmp="$(mktemp "${TMPDIR:-/tmp}/envadd.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
chmod 600 "$tmp"

cp "$file" "$tmp"

for key in "$@"; do
  # Prompt on the TTY so the value cannot be captured by a redirect.
  printf '%s = ' "$key" > /dev/tty
  IFS= read -rs value < /dev/tty || die "aborted"
  printf '\n' > /dev/tty

  # Trim surrounding whitespace (pasting often drags a newline or space along).
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value%"${value##*[![:space:]]}"}"

  [ -n "$value" ] || die "refused: empty value for $key (nothing written)"

  # Drop any existing line for this key, then append. Replacing rather than
  # appending twice matters: some parsers take the first occurrence and some
  # the last, so a duplicate makes the effective value depend on the reader.
  awk -v k="$key" 'index($0, k "=") != 1' "$tmp" > "$tmp.next"
  mv "$tmp.next" "$tmp"
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  unset value
done

# Keep the original file's mode if it had one.
cat "$tmp" > "$file"

printf '\nwrote %s. Keys now present (values withheld):\n' "$TARGET_BASENAME"
for key in "$@"; do
  if grep -q "^${key}=." "$file"; then
    printf '  %s=<set>\n' "$key"
  else
    printf '  %s=<MISSING>\n' "$key"
  fi
done
# 🚨 No warning glyph here. This is the SUCCESS footer, and marking it like an
# alert made a completed run read as a failure.
printf '\nDone. The value was never an argument, so it is not in your shell\n'
printf 'history. Keep this file git-ignored.\n'
