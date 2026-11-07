#!/bin/bash
# iterm-grid-restore.sh — Reopen the Claude Code (and, since 2026-11-01, Codex)
# sessions that were running in the iTerm2 4x2 grid, after iTerm2 quit /
# crashed / restarted.
#
# The grid registry (state/grid-registry.json) lists every session started or
# moved into the grid and drops it when it ends on purpose (--close,
# /end-session, /exit, a codex launcher's --forget). Whatever is still listed
# but has no live claude / codex process went down with iTerm2: it is reopened
# with `claude --resume <id>` (same Remote Control / name / extra flags) or
# `codex resume <id>` (entries with agent "codex") into free slots of the main
# grid, in the order of the slots it had. A `pending:<key>` codex entry (a
# launch that never reported its thread id) has nothing to resume and is dropped.
#
# Usage:
#   iterm-grid-restore.sh            # reopen
#   iterm-grid-restore.sh --dry-run  # only list what would be reopened

set -uo pipefail
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

LOG="$HOME/.claude/state/iterm-grid-restore.log"
mkdir -p "$(dirname "$LOG")"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }
die() { echo "error: $*" >&2; log "ERROR $*"; exit 1; }

# shellcheck source=lib/iterm-grid.sh
. "$HOME/.claude/scripts/lib/iterm-grid.sh" || die "cannot load lib/iterm-grid.sh"

DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
[ -s "$GRID_REGISTRY" ] || { echo "nothing to restore (no registry)"; exit 0; }

# One restore at a time (the iTerm2-launch auto run can meet a manual one);
# the live / recent checks below must see what the previous run reopened.
if [ "$DRY" = 0 ]; then
  _grid_lock_acquire "$GRID_STATE/grid-restore.lock" || die "another restore is still running"
  trap 'rm -rf "$GRID_STATE/grid-restore.lock"' EXIT
fi

# Session ids of claude processes that are alive right now (from the processes,
# not ~/.claude/sessions/*.json, which is not written for every process).
LIVE=" $(live_agent_session_ids | tr '\n' ' ') "
# Entries (re)registered in the last 2 minutes by THIS iTerm2 process — "at" is
# local time. A session opened before iTerm2 last started died with it, however
# recent, and must be reopened.
CUTOFF="$(date -v-120S '+%Y-%m-%dT%H:%M:%S')"
ITERM_PID="$(/bin/ps -axo pid=,comm= | awk '$2 ~ /\/iTerm\.app\/Contents\/MacOS\/iTerm2$/ { print $1; exit }')"
if [ -n "$ITERM_PID" ]; then
  ITERM_START="$(LC_ALL=C date -j -f '%a %b %d %T %Y' "$(LC_ALL=C /bin/ps -o lstart= -p "$ITERM_PID" | sed 's/ *$//')" '+%Y-%m-%dT%H:%M:%S' 2>/dev/null)"
  [ -n "$ITERM_START" ] && [[ "$ITERM_START" > "$CUTOFF" ]] && CUTOFF="$ITERM_START"
fi
RECENT=" $(jq -r --arg c "$CUTOFF" '.[] | select((.at // "") > $c) | .sessionId' "$GRID_REGISTRY" | tr '\n' ' ') "

# Entries with an old slot first, in tab / slot number order; unslotted ones after.
# Unit-separator (0x1f) joined: a tab is IFS whitespace, so an empty field (no
# slot) would collapse into its neighbour and shift every later column.
ENTRIES="$(jq -r 'sort_by(.slot == "", (.slot | split("-slot") | map(ltrimstr("tab") | tonumber? // 0))) | .[] | [.sessionId, (.remoteControl|tostring), (if .slot == "" then "-" else .slot end), (.name|@base64), (.cwd|@base64), (.extraArgs|@base64), (.agent // "claude")] | join("\u001f")' "$GRID_REGISTRY")"

n=0
while IFS=$'\x1f' read -r id rc slot name64 cwd64 extra64 agent; do
  [ -n "$id" ] || continue
  case "$LIVE" in *" $id "*) continue ;; esac
  # Reopened by another restore run a moment ago (its claude may not have
  # written ~/.claude/sessions yet): do not open the same conversation twice.
  case "$RECENT" in *" $id "*) continue ;; esac
  name="$(printf '%s' "$name64" | base64 -D)"
  cwd="$(printf '%s' "$cwd64" | base64 -D)"; [ -n "$cwd" ] || cwd="$HOME"
  extra="$(printf '%s' "$extra64" | base64 -D)"
  [ "$agent" = codex ] || agent=claude
  # A codex launch that never learned its thread id has nothing to resume.
  case "$id" in
    pending:*)
      echo "skip (pending codex launch): ${name:-<unnamed>} $id"
      log "skip pending: $id"
      [ "$DRY" = 0 ] && grid_reg_remove "$id"
      continue ;;
  esac
  # Temp-dir and vanished-dir sessions were throwaway (tests, scratchpads).
  if grid_cwd_is_throwaway "$cwd"; then
    echo "skip (throwaway dir): ${name:-<unnamed>} $id  $cwd"
    log "skip throwaway dir: $id $cwd"
    [ "$DRY" = 0 ] && grid_reg_remove "$id"
    continue
  fi
  if [ "$agent" = codex ]; then
    # Resumable only when its rollout (or an index entry) exists.
    if [ -z "$(codex_session_transcript "$id")" ]; then
      echo "skip (no rollout): ${name:-<unnamed>} $id"
      log "skip no rollout: $id"
      [ "$DRY" = 0 ] && grid_reg_remove "$id"
      continue
    fi
    # A /rename in the TUI lands in ~/.codex/session_index.jsonl; it wins.
    latest="$(codex_thread_name "$id")"
    [ -n "$latest" ] && name="$latest"
  else
    # A launch that never got as far as a transcript cannot be resumed.
    if ! ls "$HOME"/.claude/projects/*/"$id".jsonl >/dev/null 2>&1; then
      echo "skip (no transcript): ${name:-<unnamed>} $id"
      log "skip no transcript: $id"
      [ "$DRY" = 0 ] && grid_reg_remove "$id"
      continue
    fi
    # A /rename after registration is recorded in the transcript as custom-title;
    # the newest one wins over the name captured at start.
    latest="$(cat "$HOME"/.claude/projects/*/"$id".jsonl 2>/dev/null | jq -r 'select(.type == "custom-title") | .customTitle // empty' 2>/dev/null | tail -1)"
    [ -n "$latest" ] && name="$latest"
  fi
  n=$((n + 1))
  if [ "$DRY" = 1 ]; then
    tag=""; [ "$agent" = codex ] && tag=", codex"
    echo "would reopen: ${name:-<unnamed>}  (was $slot, rc=$rc$tag)  $id"
    continue
  fi

  L="$GRID_STATE/grid-move/$id.sh"; mkdir -p "$(dirname "$L")"
  {
    echo '#!/bin/bash'
    printf '%s\n' "$GRID_ENV_SCRUB"
    printf 'cd %s || cd ~\n' "$(sq "$cwd")"
    if [ "$agent" = codex ]; then
      # Same shape as spawn-remote-session.sh's codex launcher: a normal exit
      # forgets the entry, a crash leaves it for the next restore.
      printf '/usr/bin/python3 -I %s --tty "$(tty)" --iterm-session "${ITERM_SESSION_ID:-}" >/dev/null 2>&1 &\n' "$(sq "$HOME/.claude/scripts/codex-usage-bar.py")"
      printf 'ASU_BAR_PID=$!\n'
      printf 'codex resume %s\n' "$(sq "$id")"
      printf 'kill "$ASU_BAR_PID" 2>/dev/null; wait "$ASU_BAR_PID" 2>/dev/null\n'
      printf '%s\n' "printf '$GRID_TERM_RESET_PRINTF'"   # a killed TUI leaves mouse tracking on
      printf '/bin/bash %s --forget %s >/dev/null 2>&1\n' "$(sq "$HOME/.claude/scripts/spawn-remote-session.sh")" "$(sq "$id")"
    else
      printf 'claude --resume %s' "$(sq "$id")"
      if [ "$rc" = "true" ]; then
        [ -n "$name" ] && printf ' %s' "$(sq "--remote-control=$name")" || printf ' --remote-control'
      fi
      [ -n "$name" ] && printf ' --name %s' "$(sq "$name")"
      printf '%s\n' "$extra"
    fi
    echo "printf '\\033[H\\033[2J\\033[3J'"   # wipe the agent's leftovers: screen, then scrollback
  } > "$L"
  chmod +x "$L"

  grid_lock || die "could not take the grid lock"
  read -r SID NEW_TTY PLACE <<<"$(grid_claim_slot)"
  if [ -z "$SID" ]; then grid_unlock; die "no grid slot for $id"; fi
  grid_write "$SID" "/bin/bash $L"
  if [ "$agent" = codex ]; then
    grid_reg_add "$id" "$name" "$cwd" 0 "" "$PLACE" codex "$NEW_TTY"
  else
    grid_reg_add "$id" "$name" "$cwd" "$([ "$rc" = true ] && echo 1 || echo 0)" "$extra" "$PLACE"
  fi
  sleep 0.5
  grid_unlock
  echo "reopened: ${name:-<unnamed>} -> $PLACE"
  log "reopened $id name=[$name] -> $PLACE"
done <<<"$ENTRIES"

[ "$n" -eq 0 ] && echo "nothing to restore (every registered session is running)"
exit 0
