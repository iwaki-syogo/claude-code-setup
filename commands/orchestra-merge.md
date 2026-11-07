承認済みの変更を main ブランチにマージする。

## セッション選択

1. `.orchestra/orch-*/status.json` を Glob で検索する（phase が "merged" のものは除外）
2. 結果が 0件 → 「アクティブなオーケストレーションはありません」と表示して終了
3. 結果が 1件 → そのセッションを自動選択（orch-id をユーザーに表示しない）
4. 結果が複数件:
   a. $ARGUMENTS に orch-id（`orch-` で始まる文字列）が含まれる → そのセッションを選択
   b. $ARGUMENTS に orch-id がない → 一覧表示 + **AskUserQuestion ツール** で「どのセッションをマージしますか？」と尋ねる

## 前提条件

`.orchestra/{orch-id}/status.json` の phase が `"approved"` であること。

## 手順

1. `.orchestra/{orch-id}/status.json` を Read して現在の状態を確認する

2. **feature_branch / base_branch / ORCH_WORKTREE のバインド**:
   - `status.json.feature_branch` フィールドを取得し `{feature-branch}` 変数にバインドする
   - **後方互換**: `feature_branch` フィールドが欠落（旧セッション）または `null` の場合は、`git branch --show-current` の結果をフォールバックとして `{feature-branch}` に使う
   - `status.json.base_branch` を `{base_branch}` にバインドする（欠落／`null` なら `origin/main` をフォールバック）
   - `status.json.worktree_dir` を `ORCH_WORKTREE` にバインドする（Phase 1 で作成した W_orch の完全展開絶対パス。欠落／`null` は in-place／旧セッション＝worktree 非運用。以降の cwd 不変アサーションと worktree 撤去で参照する）

3. 前提条件チェック:
   - status.json が存在しない → 「オーケストレーションが開始されていません」と表示して終了
   - phase が `"approved"` でない → 「まだ承認されていません（現在: {phase}）」と表示して終了

4. 現在のブランチを確認する:
```bash
git branch --show-current
```

5. **マージ実行（並列セッション安全・直列化スクリプト経由）**:
   - **`git checkout main && git merge` を直に叩かない**（複数セッションが並列で main にマージするとコミット取りこぼしが起きる）。Phase 7 と同一経路で直列化スクリプトを使う。
   - **cwd 不変アサーション（merge-safe 直前・実チェック）**:
```bash
if [ "$(git rev-parse --show-toplevel)" = "${ORCH_WORKTREE}" ]; then echo "FATAL: cwd drifted to W_orch"; exit 1; fi
```
   （cwd が W_orch を指すと REPO_HASH が別ロック化し `orchestrate-merge-safe.sh` のリポ単位ロックによる直列化が黙って効かなくなる＝並列マージでコミットを取りこぼす。単一セッションでは絶対露見しない silent bug のため実チェックで置く。`ORCH_WORKTREE` 空/null なら常に不一致で通過）
   - **merge-safe 呼び出し**:
```bash
bash ~/.claude/scripts/orchestrate-merge-safe.sh "$(git rev-parse --show-toplevel)" {feature-branch} {base_branch} "Merge {feature-branch}: {request の要約}"
```
   （第1引数 = repo の toplevel＝現在の作業ツリー、`{base_branch}` = 手順2でバインドした値。スクリプトは mkdir mutex で並列マージを直列化 → `origin/<base>` を fetch 再確認 → base を checkout している worktree を特定 → クリーン確認 → `git merge --no-ff`（コンフリクトは自動 abort）。先頭行 STATUS を parse する）

6. **STATUS が ERROR_* の場合:**
   - `ERROR_MERGE_CONFLICT`: スクリプトが `git merge --abort` 済み（部分状態なし）。「マージコンフリクト。手動で `git checkout {base の local 名} && git merge --no-ff {feature-branch}` で解決してください」と表示して停止する。dev サーバー・orch worktree（`${ORCH_WORKTREE}`）は残す（再開／手動対応できるよう）
   - `ERROR_DIRTY_WORKTREE`: main 作業ツリーに未コミット変更あり → ユーザーに退避を依頼して停止
   - `ERROR_LOCK_TIMEOUT`: 他セッションのマージが継続中（300s 超）→ 時間をおいて再実行を案内して停止
   - いずれも feature ブランチ・orch worktree は残す

7. **STATUS が OK / NOOP_ALREADY_MERGED の場合（マージ成功）:**
   - `.orchestra/{orch-id}/status.json` を更新: `phase: "merged"`（merge commit hash はスクリプト出力の `MERGE_COMMIT` を使う。`NOOP_ALREADY_MERGED` は既存 main HEAD＝既にマージ済み）
   - **worktree 撤去 → feature ブランチ削除（この順序を厳守）**: `ORCH_WORKTREE`（status.json.worktree_dir・非 null）があれば先に `git worktree remove "${ORCH_WORKTREE}"` を実行する。**dev 生成物（node_modules・.next 等）で worktree が dirty だと remove が止まる**ため、マージ確定経路なので `git worktree remove --force "${ORCH_WORKTREE}"` を使う（または後続の Phase 7 クリーンアップで dev サーバー停止＋生成物削除後に remove）。`ORCH_WORKTREE` が null（in-place／旧セッション）なら worktree remove はスキップ。続けて feature ブランチを削除するかユーザーに確認し、YES なら `git branch -d {feature-branch}` を実行する（**worktree 撤去より先に `git branch -d` すると `cannot delete branch used by worktree` で exit=1**）

8. **Phase 7 クリーンアップ（スマホ実機ハンドオフ後始末）**:

   仕様: `~/.claude/docs/orchestrate/phase6-mobile-handoff.md`

   以下の処理を順に実行する。エラーが出てもフローを止めず、後続処理を続ける（best effort）:

   a. **dev サーバー kill**:
      - `~/.claude/state/orchestrate-handoff-{orch-id}.json` を Read（無ければ旧パス `orchestrate-handoff.json` を読み、`orch_id` がこのセッションと一致する場合のみ採用。どちらも無ければスキップ。**`orch_id` 不一致の旧ファイルは他セッションの checkpoint なので読まない・消さない**）
      - `project_type` が `"ios"` の場合は本ステップ全体をスキップ
      - `web.port` を取得し、起動元を問わず `lsof -ti:{port} | xargs kill -TERM` を実行
      - 5 秒待って残っていれば `lsof -ti:{port} | xargs kill -KILL`
      - 結果をコンソールに記録

   b. **watchdog / reminder バックグラウンドプロセス停止（自セッション分のみ）**:
      - handoff json の `watchdog_pid` / `reminder_pid` に `kill -TERM`
      - PID 不明時のフォールバック: `pkill -TERM -f "orchestrate-dev-watchdog.sh.*{orch-id}"` / `pkill -TERM -f "orchestrate-reminder.sh.*{orch-id}"`（orch-id なしの全体 pkill は並行セッションを巻き込むため禁止）

   c. **state ファイル削除（このセッションの orch-id のファイルのみ）**:
      - `rm -f ~/.claude/state/orchestrate-handoff-{orch-id}.json`
      - `rm -f ~/.claude/state/orchestrate-reminder-queue-{orch-id}.jsonl`
      - レガシー共有ファイルは `orch_id` 一致を確認できた場合のみ削除可
      - log ファイル（`orchestrate-handoff-dev-{orch-id}.log` / `orchestrate-dev-watchdog.log` / `orchestrate-reminder.log`）は残してよい

   d. **iOS の場合**: dev サーバー処理は a. をスキップ済み。TestFlight ビルドはそのまま残す（ASC 側でユーザー判断）

9. 完了を表示する:
```
✅ マージ完了

- ブランチ: {feature-branch} → main
- コミット: {merge commit hash}

### Phase 7 クリーンアップ結果
- dev サーバー: kill 完了 (port {port}) / または iOS のためスキップ
- watchdog / reminder: 停止完了
- state ファイル: 削除完了

### 次のステップ
- [ ] git push origin main（必要に応じて）
- [ ] /orchestra-reset でクリーンアップ
```

## 注意

複数セッションのマージを同時に実行しないでください（git の状態が競合します）。1つずつ順番にマージしてください。
