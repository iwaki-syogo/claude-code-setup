#!/usr/bin/env bash
# Block external-tool install commands until a security audit has been run.
# Bypass: SKIP_TOOL_AUDIT=1 is a marker to add only after the audit result has been
# shown in the conversation and the user has given an explicit YES in the same turn.

set -uo pipefail

# Claude Code GUI sessions inherit a slim PATH. Without this, `jq` below could
# be unresolvable, `cmd` would come back empty, and line "[ -z "$cmd" ] && exit 0"
# would wave EVERY install command through — a gate that switches itself off
# exactly when its environment is unusual. Append, never prepend, so a user
# PATH wins. /usr/bin is included because jq may live there rather than under
# a Homebrew prefix.
for p in /opt/homebrew/bin /usr/local/bin /usr/bin /bin; do
  case ":${PATH:-}:" in
    *":$p:"*) ;;
    *) PATH="${PATH:+${PATH}:}$p" ;;
  esac
done
export PATH

gate_cannot_evaluate() {
  cat >&2 <<EOF
🚨 BLOCKED: tool-install-audit could not evaluate this command ($1).

This gate blocks installs of externally-published code until the api-security.md §14
audit has been done. It cannot read the command, so it refuses rather than
allowing an unaudited install through.

Fix the gate's own dependency, then retry:
  - \`command -v jq\`  — must resolve (expected /usr/bin/jq or a Homebrew prefix)
  - if jq is missing:  \`brew install jq\`
EOF
  exit 2
}

input=$(cat)

command -v jq >/dev/null 2>&1 || gate_cannot_evaluate "jq is not resolvable on PATH"
printf '%s' "$input" | jq -e . >/dev/null 2>&1 || gate_cannot_evaluate "the hook payload was not parseable JSON"

cmd=$(echo "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)
# An empty command field is a real "nothing to audit" — the payload parsed and
# simply carries no command. That stays exit 0.
[ -z "$cmd" ] && exit 0

# Already-audited bypass — must be explicit.
if echo "$cmd" | grep -qE '(^|[[:space:]])SKIP_TOOL_AUDIT=1([[:space:]]|$)'; then
  exit 0
fi

# Commands that install globally-executing code from the network.
# Match on command boundaries so `echo "npm install -g"` in a string isn't caught.
INSTALL_RE='(^|[[:space:]]|;|&&|\|\|)(npm[[:space:]]+(i|install)[[:space:]]+([^#]*[[:space:]])?(-g|--global)|pnpm[[:space:]]+(add|install|i)[[:space:]]+([^#]*[[:space:]])?(-g|--global)|yarn[[:space:]]+global[[:space:]]+add|bun[[:space:]]+(install|i|add)[[:space:]]+([^#]*[[:space:]])?(-g|--global)|(pip|pip3)[[:space:]]+install[[:space:]]+[^-/]|brew[[:space:]]+install|claude[[:space:]]+plugin[[:space:]]+(install|i|marketplace[[:space:]]+add)|gem[[:space:]]+install|cargo[[:space:]]+install|go[[:space:]]+install)'

if echo "$cmd" | grep -qE "$INSTALL_RE"; then
  cat >&2 <<'MSG'
🚨 BLOCKED: external-tool install detected without audit confirmation.

api-security.md §14 requires a pre-install security audit. Before bypass,
work through every item — no shortcuts:

  1. Publisher provenance
     - Official org? Maintainer list all from the same org / known identities?
     - Package repo URL matches claimed upstream?
  2. Dependency tree
     - `npm view <pkg> dependencies` / `pip show` / equivalent
     - Any typosquatting-looking deps?
  3. Install-time scripts
     - `postinstall`, `preinstall`, `prebuild`, setup.py exec
  4. Code entry points
     - What runs on first execution? (CLI, daemon, hook)
  5. Network listeners / data egress
     - TCP listen? External URLs? Hooks registered?
  6. File-system / auth requirements
     - Mode 600 for secrets? ~/.ssh access? ~/.env read?
  7. Recent CVEs for the version being installed

Show the audit findings in the conversation first. Add the marker below only
after the user has given an explicit YES in that same turn:

    SKIP_TOOL_AUDIT=1 <original command>

If the audit failed or you abandoned the install, do not bypass.
MSG
  exit 2
fi

exit 0
