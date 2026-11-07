#!/usr/bin/env bash
# Cross-model review helper — invokes `codex exec` in a controlled, non-blocking way.
#
# Usage:
#   codex-review.sh <prompt-file|-> <output-file|-> [timeout-sec]
#
# A literal `-` as PROMPT_FILE reads the prompt from stdin.
# A literal `-` as OUTPUT_FILE writes the result (STATUS header + body) to stdout.
# In stdout mode, the .err sidecar is not produced; codex stderr is instead
# forwarded to this script's stderr so the calling tool captures it separately.
#
# Output format (first 4 lines are a status header, body follows `---`):
#   STATUS: OK | SKIPPED_* | ERROR_* | RATE_LIMITED
#   CODEX_VERSION: <version>
#   TIMESTAMP: <ISO8601 UTC>
#   ---
#   <Codex response body, or a short diagnostic line>
#
# The script always writes a STATUS header. Callers MUST parse it.
# Never silent-fails — exit 0 for OK/SKIPPED, non-zero for ERROR/RATE_LIMITED,
# but the output (file or stdout) is always populated.
#
# Timeout strategy (macOS ships neither `timeout` nor `gtimeout`):
#   1. `timeout` / `gtimeout` when present (GNU coreutils)
#   2. otherwise a bundled perl watchdog (perl is part of macOS) that runs codex
#      in its own process group and SIGTERM/SIGKILLs the whole group on expiry
#   3. otherwise a loud warning + no timeout (last resort; never silent)
# The codex invocation always runs as a background job so that a signal aimed at
# this script (callers wrap it in their own `perl -e 'alarm N; exec ...'`
# watchdog) interrupts `wait` immediately. The signal traps then kill the codex
# tree, recover any partial output, and still emit a parsable STATUS header —
# an aborted run must never leave an orphan codex nor an unwritten output file.

set -uo pipefail

# Ensure Homebrew prefix is reachable. Claude Code GUI sessions inherit a slim PATH
# that omits /opt/homebrew/bin (Apple Silicon) and /usr/local/bin (Intel Mac), which
# would otherwise make `codex` (npm-installed @openai/codex) and its `node` shebang
# unresolvable. Append rather than prepend so user-customised PATH wins.
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

PROMPT_FILE="${1:-}"
OUTPUT_FILE="${2:-}"
TIMEOUT="${3:-300}"

if [ -z "$PROMPT_FILE" ] || [ -z "$OUTPUT_FILE" ]; then
  echo "usage: codex-review.sh <prompt-file|-> <output-file|-> [timeout-sec]" >&2
  exit 2
fi

# Timeout must be a plain integer (0 = no timeout, matching `timeout(1)`).
# A malformed value used to be handed straight to `timeout`, which failed the
# whole run with an opaque usage error; fall back to the default instead.
case "$TIMEOUT" in
  ''|*[!0-9]*)
    echo "[codex-review] warning: invalid timeout '$TIMEOUT'; using 300s" >&2
    TIMEOUT=300
    ;;
esac

# Per-invocation temp files to avoid collision under concurrent runs.
STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/codex-review.XXXXXX")"
TMP_OUT="$STAGE_DIR/out"
ERR_FILE="$STAGE_DIR/err"
PGID_FILE="$STAGE_DIR/codex.pgid"
PERL_WATCHDOG="$STAGE_DIR/timeout.pl"
CODEX_VER="unknown"
# PID of the in-flight codex job (or of its watchdog wrapper). Empty when no
# codex process is running; the abort trap keys off this.
CHILD_PID=""

cleanup() { rm -rf "$STAGE_DIR" 2>/dev/null || true; }
trap cleanup EXIT

# Stage stdin into a real file when PROMPT_FILE="-" so the rest of the script
# (secret scan / size guard / `codex exec < $PROMPT_FILE`) works unchanged.
if [ "$PROMPT_FILE" = "-" ]; then
  cat > "$STAGE_DIR/prompt"
  PROMPT_FILE="$STAGE_DIR/prompt"
fi

# stdout mode flag — set when OUTPUT_FILE is `-`. In this mode we skip the
# symlink check (no file path involved), skip the .err sidecar (forward to
# stderr instead), and emit the status header / body to stdout instead of
# moving a temp file into place.
STDOUT_MODE=0
if [ "$OUTPUT_FILE" = "-" ]; then
  STDOUT_MODE=1
fi

write_status() {
  local status="$1" body="$2"
  if [ "$STDOUT_MODE" -eq 1 ]; then
    printf 'STATUS: %s\nCODEX_VERSION: %s\nTIMESTAMP: %s\n---\n%s\n' \
      "$status" "$CODEX_VER" "$(date -u +%FT%TZ)" "$body"
    if [ -s "$ERR_FILE" ]; then
      cat "$ERR_FILE" >&2
    fi
    return 0
  fi
  # Write atomically to avoid partial reads
  local tmp="$STAGE_DIR/status-body"
  printf 'STATUS: %s\nCODEX_VERSION: %s\nTIMESTAMP: %s\n---\n%s\n' \
    "$status" "$CODEX_VER" "$(date -u +%FT%TZ)" "$body" > "$tmp"
  mv -f "$tmp" "$OUTPUT_FILE"
  # Preserve stderr for the caller if it exists; keep it owner-read-only
  # (may contain auth header fragments, model id, etc.)
  if [ -s "$ERR_FILE" ]; then
    cp -f "$ERR_FILE" "${OUTPUT_FILE}.err"
    chmod 600 "${OUTPUT_FILE}.err" 2>/dev/null || true
  fi
}

# Refuse to write through a pre-existing symlink at OUTPUT_FILE.
# Writing to someone else's symlink target would be an information-disclosure
# / overwrite vector when OUTPUT_FILE lives in a shared tmp dir.
# Skip in stdout mode: there is no path to attack.
if [ "$STDOUT_MODE" -eq 0 ] && [ -L "$OUTPUT_FILE" ]; then
  echo "[codex-review] OUTPUT_FILE is a symlink; refusing" >&2
  exit 2
fi

# --- abort / timeout plumbing -------------------------------------------------

# True while $CHILD_PID exists and has not been reaped. A zombie counts as gone:
# `kill -0` still succeeds for un-reaped children, which would otherwise make the
# escalation loop below burn its full grace period on an already-dead process.
child_alive() {
  local st
  [ -n "$CHILD_PID" ] || return 1
  st="$(ps -o state= -p "$CHILD_PID" 2>/dev/null | head -1 | tr -d ' ')"
  case "$st" in
    ''|Z*) return 1 ;;
    *)     return 0 ;;
  esac
}

# Terminate the in-flight codex run and every descendant it spawned (the CLI
# forks node helpers). The perl watchdog publishes the codex process-group id in
# $PGID_FILE, which lets us signal the whole group in one shot; the pid-level and
# pkill fallbacks cover the `timeout`/`gtimeout` and no-watchdog branches.
kill_codex_tree() {
  local pgid="" i=0
  [ -n "$CHILD_PID" ] || return 0
  if [ -f "$PGID_FILE" ]; then
    pgid="$(cat "$PGID_FILE" 2>/dev/null || true)"
  fi
  case "$pgid" in ''|*[!0-9]*) pgid="" ;; esac

  [ -n "$pgid" ] && kill -TERM "-$pgid" 2>/dev/null
  kill -TERM "$CHILD_PID" 2>/dev/null
  pkill -TERM -P "$CHILD_PID" 2>/dev/null

  while [ "$i" -lt 25 ] && child_alive; do
    sleep 0.2
    i=$((i + 1))
  done

  if child_alive; then
    [ -n "$pgid" ] && kill -KILL "-$pgid" 2>/dev/null
    kill -KILL "$CHILD_PID" 2>/dev/null
    pkill -KILL -P "$CHILD_PID" 2>/dev/null
    sleep 0.2
  fi
  # Reap so the job leaves no zombie behind — but only once it is provably gone.
  # An unconditional `wait` on a process that somehow survived SIGKILL would hang
  # forever, which is exactly the "no STATUS header was ever written" failure
  # this whole trap exists to prevent.
  child_alive || wait "$CHILD_PID" 2>/dev/null
  CHILD_PID=""
  return 0
}

# Build a status body that carries whatever codex managed to write before we
# pulled the plug. Partial review text is still worth something to the caller.
compose_partial_body() {
  if [ -s "$TMP_OUT" ]; then
    printf '%s\n\n--- partial codex output recovered before abort ---\n%s' \
      "$1" "$(cat "$TMP_OUT")"
  else
    printf '%s\n(no partial output was produced)' "$1"
  fi
}

# Signal trap. Callers run this script under their own watchdog
# (`perl -e 'alarm N; exec ...'`), so SIGALRM/SIGTERM land on *this* process.
# Untrapped, bash dies instantly, the EXIT trap wipes STAGE_DIR, no STATUS header
# is ever written, and codex keeps running as an orphan. Handle it explicitly.
on_abort() {
  local sig="$1" status body
  trap '' ALRM TERM INT HUP   # ignore repeats while shutting down
  kill_codex_tree
  case "$sig" in
    ALRM)
      status=ERROR_TIMEOUT
      body="aborted by SIGALRM after ${SECONDS}s (caller-side watchdog fired before the ${TIMEOUT}s internal timeout)"
      ;;
    *)
      status=ERROR_OTHER
      body="aborted by SIG${sig} after ${SECONDS}s"
      ;;
  esac
  write_status "$status" "$(compose_partial_body "$body")"
  case "$sig" in
    ALRM) exit 124 ;;
    INT)  exit 130 ;;
    HUP)  exit 129 ;;
    *)    exit 143 ;;
  esac
}
trap 'on_abort ALRM' ALRM
trap 'on_abort TERM' TERM
trap 'on_abort INT'  INT
trap 'on_abort HUP'  HUP

# 1. CI environment → skip
if [ "${CI:-}" = "true" ]; then
  write_status SKIPPED_CI "CI environment detected (CI=true)"
  exit 0
fi

# 2. prompt file must exist
if [ ! -f "$PROMPT_FILE" ]; then
  write_status ERROR_OTHER "prompt file not found: $PROMPT_FILE"
  exit 1
fi

# 3. secret scan on prompt BEFORE running any binary from PATH.
# A malicious `codex` wrapper on PATH could exfiltrate the prompt; scan first.
#
# Coverage (tested against real key formats):
#   AWS access key, Apple AuthKey file name, PEM private key (any type),
#   Slack bot/user tokens, GitHub classic & fine-grained PATs,
#   GitLab PAT, Stripe live/test secrets, Anthropic API key,
#   OpenAI classic & project keys, Google API key, GCP service-account
#   private_key JSON field, URL-embedded basic credentials (postgres://u:p@h).
SECRET_RE='(AKIA[0-9A-Z]{16}|sk-proj-[A-Za-z0-9_-]{20,}|sk-ant-api[0-9]{2}-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{40,}|AuthKey_[A-Z0-9]+|xox[bpaso]-[A-Za-z0-9-]+|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20}|sk_(live|test)_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{35}|"private_key"[[:space:]]*:[[:space:]]*"-----BEGIN|-----BEGIN[ A-Z]*PRIVATE KEY-----|[a-zA-Z][a-zA-Z0-9+.-]*://[^[:space:]:/@]+:[^[:space:]:/@]+@)'
if grep -qE "$SECRET_RE" "$PROMPT_FILE"; then
  write_status ERROR_SECRET_DETECTED "secret pattern matched in prompt; refusing to send"
  exit 1
fi
# optional extra deny patterns
DENY_FILE="$HOME/.claude/scripts/codex-review.deny"
if [ -f "$DENY_FILE" ] && grep -qE -f "$DENY_FILE" "$PROMPT_FILE"; then
  write_status ERROR_SECRET_DETECTED "custom deny pattern matched; refusing to send"
  exit 1
fi

# 4. codex CLI must be installed (and version query is safe now that prompt
#    has been scanned — a trojan `codex` no longer sees the prompt first).
if ! command -v codex >/dev/null 2>&1; then
  write_status SKIPPED_NOT_INSTALLED "codex CLI not found in PATH"
  exit 0
fi
CODEX_VER="$(codex --version 2>/dev/null || echo unknown)"

# 5. codex must be logged in
if ! codex login status >/dev/null 2>&1; then
  write_status SKIPPED_NOT_LOGGED_IN "codex not logged in; run 'codex login'"
  exit 0
fi

# 6. size guard (100 KB)
SIZE=$(wc -c < "$PROMPT_FILE" | tr -d ' ')
if [ "$SIZE" -gt 102400 ]; then
  write_status ERROR_OTHER "prompt too large (${SIZE} bytes > 100 KB)"
  exit 1
fi

# 7. timeout strategy (macOS has neither `timeout` nor `gtimeout` unless
#    coreutils is installed, so a self-contained fallback is mandatory).
TO_CMD=""
if command -v timeout >/dev/null 2>&1; then
  TO_CMD="timeout"
elif command -v gtimeout >/dev/null 2>&1; then
  TO_CMD="gtimeout"
fi

TIMEOUT_MODE="none"
if [ -n "$TO_CMD" ]; then
  TIMEOUT_MODE="cmd"
elif command -v perl >/dev/null 2>&1; then
  TIMEOUT_MODE="perl"
  # Bundled timeout(1) work-alike. Kept inline (rather than as a sibling script)
  # so this file stays a single deployable unit; staged into the per-run
  # STAGE_DIR, which mktemp -d created mode 0700.
  #
  # Why not the one-liner `perl -e 'alarm N; exec @ARGV'`: alarm() survives
  # exec(), so SIGALRM is delivered to codex itself. codex dies, nothing reaps
  # its node children, no exit code distinguishes "timed out" from "crashed",
  # and the partial `-o` output is never classified. Fork instead, keep the
  # alarm in the parent, and shut the child's whole process group down.
  cat > "$PERL_WATCHDOG" <<'PERL_WATCHDOG_EOF'
#!/usr/bin/env perl
# usage: timeout.pl <seconds|0-for-none> <pgid-file|-> <command> [args...]
# exit:  124 on timeout (same convention as GNU timeout), 125 on internal
#        failure, 127 when the command cannot be exec'd, 128+N when the command
#        died from signal N, otherwise the command's own exit status.
use strict;
use warnings;
use POSIX ();

my $timeout  = shift @ARGV;
my $pgidfile = shift @ARGV;
die "timeout.pl: no command given\n" unless @ARGV;

my $pid = fork();
die "timeout.pl: fork failed: $!\n" unless defined $pid;

if ($pid == 0) {
    # Child: lead its own process group so the entire descendant tree can be
    # signalled at once. setpgid() is called on both sides of the fork so
    # neither party depends on winning the race.
    POSIX::setpgid(0, 0);
    # `no warnings 'exec'` keeps perl's "Statement unlikely to be reached"
    # compile-time note off stderr — stderr is the caller's .err sidecar, which
    # must stay empty on a clean run.
    { no warnings 'exec'; exec { $ARGV[0] } @ARGV; }
    print STDERR "timeout.pl: exec failed: $ARGV[0]: $!\n";
    POSIX::_exit(127);
}
POSIX::setpgid($pid, $pid);

# Publish the process-group id so the calling shell can kill the tree too if it
# is itself signalled.
if (defined $pgidfile && length $pgidfile && $pgidfile ne '-') {
    if (open my $fh, '>', $pgidfile) { print {$fh} "$pid\n"; close $fh; }
}

sub shutdown_child {
    # Never let the broadcast come back around and kill this watchdog before it
    # has reaped the child and reported a status.
    local $SIG{TERM} = 'IGNORE';
    local $SIG{HUP}  = 'IGNORE';
    kill(-15, $pid);   # negative signal => whole process group $pid
    kill(15, $pid);    # in case setpgid() failed and it is still in ours
    for (1 .. 50) {    # up to 5s of grace
        my $w = waitpid($pid, POSIX::WNOHANG());
        return if $w == $pid || $w == -1;
        select(undef, undef, undef, 0.1);
    }
    kill(-9, $pid);
    kill(9, $pid);
    waitpid($pid, 0);
    return;
}

my $rc = 0;
eval {
    # SIGALRM = our own deadline; TERM/INT/HUP = the caller aborting us. Both
    # mean "stop codex now", so they share a path.
    local $SIG{ALRM} = sub { die "STOP\n" };
    local $SIG{TERM} = sub { die "STOP\n" };
    local $SIG{INT}  = sub { die "STOP\n" };
    local $SIG{HUP}  = sub { die "STOP\n" };
    alarm($timeout) if $timeout > 0;
    my $got = waitpid($pid, 0);
    alarm(0);
    $rc = ($got == $pid) ? $? : -1;
    1;
} or do {
    my $err = $@ || '';
    alarm(0);
    if ($err ne "STOP\n") {
        shutdown_child();
        print STDERR "timeout.pl: $err";
        exit 125;
    }
    shutdown_child();
    exit 124;
};

exit 125 if $rc < 0;
my $sig = $rc & 127;
exit(128 + $sig) if $sig;
exit($rc >> 8);
PERL_WATCHDOG_EOF
else
  echo "[codex-review] warning: neither 'timeout'/'gtimeout' nor 'perl' available; running without timeout" >&2
fi

# TMP_OUT was declared above (STAGE_DIR/out). Do not overwrite.

# Model / reasoning — tunable via env vars to keep per-call cost predictable.
# Defaults favour fast, cheaper reviews over max quality.
CODEX_MODEL="${CODEX_REVIEW_MODEL:-gpt-6.1-sol}"
CODEX_EFFORT="${CODEX_REVIEW_EFFORT:-medium}"

CODEX_ARGS=(
  exec
  --sandbox read-only
  --skip-git-repo-check
  --color never
  --ephemeral
  -c "model=\"$CODEX_MODEL\""
  -c "model_reasoning_effort=\"$CODEX_EFFORT\""
  # Isolate the review from the interactive Codex setup (2026-10-07): no hooks
  # (they would inject personal context / write state), no memory generation
  # from review threads, and no MCP servers — --sandbox only covers shell
  # commands, not MCP tools such as a mail sender or a browser driver.
  # The MCP servers to switch off are added below from CODEX_REVIEW_DISABLED_MCP.
  -c "features.hooks=false"
  -c "features.memories=false"
  -c "features.plugins=false"
  -c "features.apps=false"
  -c "features.computer_use=false"
  -c "features.browser_use=false"
  -c "features.in_app_browser=false"
)
# Names of the MCP servers in your ~/.codex/config.toml to disable for reviews
# (space-separated), e.g. CODEX_REVIEW_DISABLED_MCP="gmail browser node_repl".
# List only servers that exist in your config.
for _mcp in ${CODEX_REVIEW_DISABLED_MCP:-}; do
  CODEX_ARGS+=(-c "mcp_servers.${_mcp}.enabled=false")
done
CODEX_ARGS+=(-o "$TMP_OUT" -)

RC=0
# Suppress codex CLI's streaming stdout — the canonical response is captured
# via `-o $TMP_OUT`. Leaving stdout enabled would pollute STDOUT_MODE output
# (the streamed body would interleave with our STATUS header).
#
# Run as a background job and `wait`: a foreground child would make bash defer
# the abort traps until codex finished, which is precisely the window the
# caller's watchdog fires in. stdin is redirected explicitly, so the usual
# "async list gets /dev/null on stdin" rule does not bite.
case "$TIMEOUT_MODE" in
  cmd)
    $TO_CMD "$TIMEOUT" codex "${CODEX_ARGS[@]}" < "$PROMPT_FILE" > /dev/null 2> "$ERR_FILE" &
    ;;
  perl)
    perl "$PERL_WATCHDOG" "$TIMEOUT" "$PGID_FILE" codex "${CODEX_ARGS[@]}" \
      < "$PROMPT_FILE" > /dev/null 2> "$ERR_FILE" &
    ;;
  *)
    codex "${CODEX_ARGS[@]}" < "$PROMPT_FILE" > /dev/null 2> "$ERR_FILE" &
    ;;
esac
CHILD_PID=$!
wait "$CHILD_PID"
RC=$?
CHILD_PID=""

# 8. classify result
if [ $RC -eq 124 ] || [ $RC -eq 137 ]; then
  write_status ERROR_TIMEOUT \
    "$(compose_partial_body "codex exec timed out after ${TIMEOUT}s")"
  exit 1
fi

if [ $RC -ne 0 ]; then
  if [ -s "$ERR_FILE" ] && grep -qiE '(401|403|not.*logged|authenticat|unauthorized)' "$ERR_FILE"; then
    write_status ERROR_AUTH "codex auth failed (see ${OUTPUT_FILE}.err)"
  elif [ -s "$ERR_FILE" ] && grep -qiE '(429|rate.*limit|quota|usage.*limit)' "$ERR_FILE"; then
    write_status RATE_LIMITED "codex rate limit hit (see ${OUTPUT_FILE}.err)"
  else
    err_head=$( [ -s "$ERR_FILE" ] && head -c 500 "$ERR_FILE" || echo "" )
    write_status ERROR_OTHER "codex exec failed (rc=$RC): $err_head"
  fi
  exit 1
fi

# 9. empty output guard (only flag truly empty; short answers are allowed)
if [ ! -s "$TMP_OUT" ]; then
  write_status SKIPPED_EMPTY "codex returned empty output"
  exit 0
fi

# 10. success — emit status header + body
{
  printf 'STATUS: OK\nCODEX_VERSION: %s\nTIMESTAMP: %s\n---\n' "$CODEX_VER" "$(date -u +%FT%TZ)"
  cat "$TMP_OUT"
} > "$STAGE_DIR/final"

if [ "$STDOUT_MODE" -eq 1 ]; then
  cat "$STAGE_DIR/final"
  if [ -s "$ERR_FILE" ]; then
    cat "$ERR_FILE" >&2
  fi
else
  mv -f "$STAGE_DIR/final" "$OUTPUT_FILE"
  if [ -s "$ERR_FILE" ]; then
    cp -f "$ERR_FILE" "${OUTPUT_FILE}.err"
  fi
fi
exit 0
