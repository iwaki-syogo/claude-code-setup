#!/usr/bin/env bash
# run-all.sh
# Runs all 6 orch-worktree pseudo-harness scenarios in order, aggregates results,
# and exits non-zero if ANY scenario fails.
#   (Test Architect writes these; the Verifier runs them as the verification gate.)
# Every scenario is fully self-contained in its own throwaway scratch git repo and
# touches NEITHER the ~/.claude git repo NOR any real project.
set -uo pipefail

# --- Homebrew PATH 補強 (GUI 起動 Claude Code 子プロセス対策。~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md) ---
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

HERE="$(cd "$(dirname "$0")" && pwd)"

SCENARIOS=(
  "01-worktree-topology.sh"
  "02-mergesafe-mutex.sh"
  "03-phase7-order.sh"
  "04-resume-resolution.sh"
  "05-deps-materialize.sh"
  "06-false-nofindings.sh"
)

printf '########################################\n'
printf '# orch-worktree pseudo-harness: run-all #\n'
printf '########################################\n\n'

declare -a RESULTS
OVERALL=0
for s in "${SCENARIOS[@]}"; do
  bash "$HERE/$s"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    RESULTS+=("PASS  $s")
  else
    RESULTS+=("FAIL  $s (exit=$rc)")
    OVERALL=1
  fi
  printf '\n'
done

printf '================ SUMMARY ================\n'
for r in "${RESULTS[@]}"; do
  printf '  %s\n' "$r"
done
printf '========================================\n'
if [ "$OVERALL" -eq 0 ]; then
  printf 'ALL SCENARIOS PASSED (6/6)\n'
  exit 0
else
  printf 'SOME SCENARIOS FAILED\n'
  exit 1
fi
