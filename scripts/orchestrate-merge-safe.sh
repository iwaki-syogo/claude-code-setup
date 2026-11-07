#!/usr/bin/env bash
# orchestrate-merge-safe.sh
# /orchestrate Phase 7 の feature→base(main) マージを、複数セッション間で安全に直列化する。
# 背景: lesson_git_branch_f_drops_parallel_merge（並列セッションのマージ取りこぼし・コミット消失）。
# macOS には flock が標準で無いため mkdir ベースの atomic mutex（stale 検出付き）で直列化する。
#
# Usage: orchestrate-merge-safe.sh <repo_dir> <feature_branch> <base_branch> [<merge_message>]
#   base_branch は "origin/main" でも "main" でも可（ローカル名に正規化する）
# 出力: STATUS: OK | NOOP_ALREADY_MERGED | ERROR_* を先頭行に。OK 時は MERGE_COMMIT/BASE_BEFORE/MERGE_DIR も。
# exit code: 0=OK/NOOP, 2=前提エラー, 3=作業ツリー不整合, 4=コンフリクト, 5=ロック取得失敗

set -uo pipefail

# Homebrew PATH 補強（GUI 起動 Claude Code 子プロセス対策）
case ":${PATH:-}:" in *:/opt/homebrew/bin:*) ;; *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;; esac
case ":${PATH:-}:" in *:/usr/local/bin:*) ;; *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;; esac
export PATH

if [ "$#" -lt 3 ]; then echo "STATUS: ERROR_USAGE"; echo "usage: $0 <repo_dir> <feature_branch> <base_branch> [msg]"; exit 2; fi
REPO="$1"; FEATURE="$2"; BASE="$3"; MSG="${4:-Merge ${2} into ${3#origin/}}"
BASE_LOCAL="${BASE#origin/}"

cd "$REPO" 2>/dev/null || { echo "STATUS: ERROR_NO_REPO"; exit 2; }
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "STATUS: ERROR_NOT_GIT"; exit 2; }
TOPLEVEL="$(git rev-parse --show-toplevel)"

# ---- mkdir mutex（per repo・stale 検出・タイムアウト 300s）----
LOCKROOT="$HOME/.claude/state"; mkdir -p "$LOCKROOT"
REPO_HASH="$(printf '%s' "$TOPLEVEL" | shasum 2>/dev/null | cut -c1-12)"
[ -n "$REPO_HASH" ] || REPO_HASH="$(printf '%s' "$TOPLEVEL" | cksum | cut -d' ' -f1)"
LOCKD="$LOCKROOT/orchestrate-merge-$REPO_HASH.lock.d"

acquired=""
for _ in $(seq 1 300); do
  if mkdir "$LOCKD" 2>/dev/null; then acquired=1; echo "$$" > "$LOCKD/pid"; break; fi
  # stale: ロック保持 PID が死んでいれば奪取
  if [ -f "$LOCKD/pid" ]; then
    holder="$(cat "$LOCKD/pid" 2>/dev/null || true)"
    if [ -n "$holder" ] && ! kill -0 "$holder" 2>/dev/null; then rm -rf "$LOCKD" 2>/dev/null || true; fi
  fi
  sleep 1
done
[ -n "$acquired" ] || { echo "STATUS: ERROR_LOCK_TIMEOUT"; exit 5; }
# ロックは EXIT で必ず解放（自分が握った時のみ削除）
trap '[ "$(cat "$LOCKD/pid" 2>/dev/null || true)" = "$$" ] && rm -rf "$LOCKD" 2>/dev/null || true' EXIT

# ===== critical section（セッション間で直列） =====

git rev-parse --verify "refs/heads/$FEATURE" >/dev/null 2>&1 || { echo "STATUS: ERROR_NO_FEATURE ($FEATURE)"; exit 2; }

# base をリモートから再取得（stale ローカル base の取りこぼし防止）
if git remote get-url origin >/dev/null 2>&1; then git fetch origin "$BASE_LOCAL" >/dev/null 2>&1 || true; fi

# BASE_LOCAL が checkout されている worktree を特定（同一ブランチは2 worktree で checkout 不可）
BASE_WT="$(git worktree list --porcelain 2>/dev/null | awk -v b="refs/heads/$BASE_LOCAL" '
  /^worktree /{wt=substr($0,10)} /^branch /{if(substr($0,8)==b) print wt}')"
if [ -n "$BASE_WT" ]; then MERGE_DIR="$BASE_WT"; else MERGE_DIR="$TOPLEVEL"; fi

# 既にマージ済み（base が feature を含む）なら noop（冪等）
if git -C "$MERGE_DIR" rev-parse --verify "refs/heads/$BASE_LOCAL" >/dev/null 2>&1; then
  if git -C "$MERGE_DIR" merge-base --is-ancestor "$FEATURE" "$BASE_LOCAL" 2>/dev/null; then
    echo "STATUS: NOOP_ALREADY_MERGED"; echo "MERGE_DIR: $MERGE_DIR"; exit 0
  fi
fi

# 追跡ファイルに未コミット変更があれば中断（巻き込み防止）。未追跡ファイル（.orchestra / node_modules /
# docs/plans 等、gitignore 有無に関わらず）はマージを妨げないので dirty 扱いしない（--untracked-files=no）
if [ -n "$(git -C "$MERGE_DIR" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
  echo "STATUS: ERROR_DIRTY_WORKTREE (tracked changes)"; echo "MERGE_DIR: $MERGE_DIR"; exit 3
fi

# MERGE_DIR を BASE_LOCAL に合わせる
if [ "$(git -C "$MERGE_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)" != "$BASE_LOCAL" ]; then
  git -C "$MERGE_DIR" checkout "$BASE_LOCAL" >/dev/null 2>&1 || { echo "STATUS: ERROR_CHECKOUT_BASE"; exit 3; }
fi

BEFORE="$(git -C "$MERGE_DIR" rev-parse HEAD)"
if git -C "$MERGE_DIR" merge --no-ff "$FEATURE" -m "$MSG" >/dev/null 2>&1; then
  echo "STATUS: OK"
  echo "MERGE_COMMIT: $(git -C "$MERGE_DIR" rev-parse HEAD)"
  echo "BASE_BEFORE: $BEFORE"
  echo "MERGE_DIR: $MERGE_DIR"
  exit 0
else
  git -C "$MERGE_DIR" merge --abort >/dev/null 2>&1 || true
  echo "STATUS: ERROR_MERGE_CONFLICT"; echo "MERGE_DIR: $MERGE_DIR"; exit 4
fi
