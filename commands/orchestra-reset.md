オーケストレーションの状態をリセットする。履歴はアーカイブに保存する。

## セッション選択

1. `.orchestra/orch-*/status.json` を Glob で検索する。**phase による除外はしない**（`merged` も対象に含める）
   - `merged` は「マージ済み＝アーカイブすべき完了状態」であり、`orchestrate.md` の resume ハンドラも `phase: "merged"` に対して「すでにマージ済みです。`/orchestra-reset` でリセットしてください」と案内する。**除外すると、まさに reset すべきセッションが対象外になる**
   - 完了済みかどうかは選択時に**表示して伝える**（下記手順 1）。除外して見えなくしない
2. 結果が 0件 → 「リセットするオーケストレーションがありません」と表示して終了
3. 結果が 1件 → そのセッションを自動選択（orch-id をユーザーに表示しない）
4. 結果が複数件:
   a. $ARGUMENTS に orch-id（`orch-` で始まる文字列）が含まれる → そのセッションを選択
   b. $ARGUMENTS が "all" → 全セッションをリセット
   c. $ARGUMENTS に orch-id がない → 一覧表示 + **AskUserQuestion ツール** で「どのセッションをリセットしますか？（"all" で全て）」と尋ねる

## 旧形式の移行チェック

`.orchestra/status.json` が存在し、`.orchestra/orch-*/` ディレクトリが存在しない場合:
- 旧形式として `.orchestra/status.json` を Read し、内容を表示する
- 旧形式のリセットを実行する（従来の archive 処理）

## 手順

1. 選択されたセッションの現在の状態を表示する:
   - `.orchestra/{orch-id}/status.json` の内容（あれば）
   - 現在のフェーズ

2. **worktree / feature ブランチの後始末（archive の前に実行・`.orchestra` 成果物は touch しない）**:

   archive で `.orchestra/{orch-id}` を移動する前に、そのセッションが残した git worktree（W_orch）と feature ブランチを撤去する。**`.orchestra/{orch-id}` ディレクトリ自体は main ツリー側の成果物なので Read するだけで書き換え・削除しない**:

   a. `.orchestra/{orch-id}/status.json` を Read し `worktree_dir`（W_orch の完全展開絶対パス）と `feature_branch` を取得する
   b. `worktree_dir` が非 null の場合、**worktree remove → branch -d の順**（逆順は `cannot delete branch used by worktree` で exit=1）で撤去する:
      - **dirty 対策**: dev 生成物（node_modules・.next 等）で worktree が dirty だと `git worktree remove` が停止する。reset は archived 確定経路なので `git worktree remove --force "${worktree_dir}"` を使う（または先に dev サーバー停止＋生成物削除してから remove）
      - 続けて `git branch -d {feature_branch}`（未マージで `-d` が拒否されたら、archive＝破棄確定なので `-D` で強制削除してよい）
   c. `worktree_dir` が null（in-place／旧セッション）の場合は worktree remove／branch 削除をスキップ
   d. **orphan sweep（status.json に載らない残置）**: Phase 1 のクラッシュ窓（worktree add 成功〜暫定 status.json 書込前）で生成され、どの status.json にも紐づかない worktree ディレクトリと孤児 feature ブランチが残ることがある。

   🚨 **sweep 対象は「今いる repo に属する worktree」だけ。`~/.claude/worktrees/` を横断で消してはならない。**

   `~/.claude/worktrees/orch-*` は**全プロジェクトが共用する置き場**である。一方この reset が読める `.orchestra/` は**今いる repo のものだけ**。したがって「`~/.claude/worktrees/orch-*` を glob して、今の repo の status.json に載っていなければ孤児」と判定すると、**別プロジェクトの生きた worktree を孤児と誤断して作業を消す**。

   **起こりうる事故**: `~/.claude/worktrees/orch-*` には別プロジェクトの worktree が残っていることがある。それが `origin/main` に無い固有コミットを持ち、別プロジェクト側のセッション（例: `phase: fixing_from_mobile_qa` で修正中）から参照されている場合に、今の repo の status.json だけで孤児と判定して `--force` remove ＋ `branch -D` すると、そのコミットが失われる。

   **正しい手順**:
   1. `git worktree prune`（現在の repo のメタデータ掃除。これは常に安全）
   2. `git worktree list --porcelain` で**現在の repo に登録されている** worktree だけを列挙する（`~/.claude/worktrees/` を `ls` で glob しない。**所属 repo の判定を git に任せる**）
   3. そのうち `~/.claude/worktrees/orch-*` 配下で、かつ**現在の repo の**アクティブな `.orchestra/orch-*/status.json` のどれにも `worktree_dir` として載っていないものだけを孤児候補とする
   4. 孤児候補でも、消す前に **`git -C <wt> log --oneline <base>..HEAD` で固有コミットが 0 本であること**を確認する。1 本でもあれば**消さずに報告する**（Phase 1 クラッシュ窓の真の孤児はコミット 0 本のはず。コミットがあるなら孤児判定が間違っている）
   5. 上記を満たしたものだけ `git worktree remove --force` する（best effort・エラーで止まらない）

   `git worktree list` に出てこない `~/.claude/worktrees/orch-*` ディレクトリは**他プロジェクトのもの**なので、**存在を報告するだけで一切触らない**。

3. **アーカイブに保存する**:

```bash
mkdir -p .orchestra/archive
mv .orchestra/{orch-id} .orchestra/archive/
```

4. 以下を表示:

```
🔄 オーケストレーション状態をリセットしました。

### アーカイブ
→ .orchestra/archive/{orch-id}/

### 過去のアーカイブ一覧
（.orchestra/archive/ 内のディレクトリをリスト表示）

### 次のステップ
/orchestrate [要望] で新しいタスクを開始してください。
```

## "all" の場合

全セッションディレクトリを1つずつ処理する。各セッションについて **archive する前に**手順2と同じ worktree／feature ブランチ後始末（status.json の `worktree_dir` を Read → `git worktree remove --force` → `git branch -d/-D`）を行ってから mv する（`.orchestra/orch-*` ディレクトリ自体は Read のみで touch しない）:

```bash
mkdir -p .orchestra/archive
for dir in .orchestra/orch-*/; do
  # 1) 手順2の worktree / feature ブランチ後始末を実施する:
  #    - "$dir"/status.json の worktree_dir（非 null）→ git worktree remove --force "${worktree_dir}"
  #      → git branch -d/-D {feature_branch}（worktree remove → branch 削除の順を厳守）
  # 2) archive へ移動
  mv "$dir" .orchestra/archive/
done
# 3) 全 dir 処理後に orphan sweep。手順 2-d の 5 ステップをそのまま適用する:
#    git worktree prune → git worktree list --porcelain で「現在の repo に登録された」worktree のみ列挙
#    → 現在の repo の status.json に載らないものを孤児候補 → 固有コミット 0 本を確認 → remove --force
#    🚨 ~/.claude/worktrees/ を ls で glob しないこと。他プロジェクトの生きた worktree を消す。
#       git worktree list に出てこないディレクトリは他プロジェクトのもの。報告のみで触らない。
```
