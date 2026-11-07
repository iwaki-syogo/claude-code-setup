レビューフェーズのみを単体で実行する。

## セッション選択

1. `.orchestra/orch-*/status.json` を Glob で検索する（phase が "merged" のものは除外）
2. 結果が 0件 → 「アクティブなオーケストレーションはありません」と表示して終了
3. 結果が 1件 → そのセッションを自動選択（orch-id をユーザーに表示しない）
4. 結果が複数件:
   a. $ARGUMENTS に orch-id（`orch-` で始まる文字列）が含まれる → そのセッションを選択
   b. $ARGUMENTS に orch-id がない → 一覧表示 + **AskUserQuestion ツール** で「どのセッションをレビューしますか？」と尋ねる

## 前提条件

`.orchestra/{orch-id}/status.json` が存在し、実装済みのコードがブランチ上にあること。

## 手順

1. `.orchestra/{orch-id}/status.json` を Read して現在の状態を確認する

2. 前提条件チェック:
   - status.json が存在しない → 「オーケストレーションが開始されていません」と表示して終了
   - phase が `"planning"` → 「実装がまだ完了していません」と表示して終了

3. `.orchestra/{orch-id}/status.json` を更新: `phases.review.status: "in_progress"`, `phases.review.started_at: "{ISO8601}"`

4. **Agent ツール** で Reviewer サブエージェントを起動する:

```
subagent_type: general-purpose
model: opus
description: "レビュー: コード差分の評価"
prompt:
  あなたはシニアエンジニアのコードレビュアーです。

  ## 手順
  1. ~/.claude/agents/reviewer.md を Read してレビュー観点を確認すること
  2. .orchestra/{orch-id}/task.md を Read して PM の指示を確認すること
  3. .orchestra/{orch-id}/result.md があれば Read して実装報告を確認すること
  4. git diff ${BASE_BRANCH}...${WORKING_BRANCH:-HEAD} で差分を取得すること（${BASE_BRANCH}=status.json.base_branch を Read。未設定なら origin/main → origin/master → git merge-base HEAD @{u} で推定。${WORKING_BRANCH}=status.json.feature_branch を Read で解決する＝単体実行はオーケストレーターからの注入がないため status.json から解決する。未設定なら HEAD にフォールバック）
  5. 変更されたファイルを Read して詳細確認すること
  6. .orchestra/{orch-id}/review.md にレビュー結果を Write すること

  ## 重要
  - コードの編集は一切しない（Read のみ）
  - Must Fix / Should Fix / Nice to Have を厳密に分類する
  - Must Fix がある場合は修正指示を具体的に記載する
  - .orchestra/{orch-id}/test-spec.md があれば Read してテスト仕様と実装の整合性を確認すること
  - **モックの妥当性チェック**: テストが framework binding（next/image, next/font, middleware 等）をモックしている場合、result.md に実機 evidence（navigate URL + read_page 文字列マッチ + screenshot）が無く、かつ変更が UI / framework 統合層を含むなら Must Fix とする（ユニットテストの GREEN は実機で動く証拠にならないため）

# Cross-model Review (Code) サブエージェント — Codex（同じメッセージ内で同時起動、スキップ可）
# スキップ条件: ORCH_SKIP_CODEX=1 / CI=true / codex 未インストール or 未ログイン / status.json に "skip_codex": true
subagent_type: general-purpose
model: opus
description: "Codex クロスモデルレビュー"
prompt:
  あなたは Codex（別モデル）に差分レビューを代行させるサブエージェントです。
  Codex への問い合わせは必ず `~/.claude/scripts/codex-review.sh` 経由で行い、直接 `codex exec` を呼ばないこと。
  既存 Reviewer と観点が重複しないよう、プロンプトテンプレ（concurrency / edge cases / performance / alt-approach / test-strategy weaknesses）に従うこと。

  ## 手順
  1. `~/.claude/commands/prompts/codex-code-review.ja.md` を Read
  2. `git diff "${BASE_BRANCH:-origin/main}"...${WORKING_BRANCH:-HEAD}` で差分を取得し `.orchestra/{orch-id}/codex-diff.txt` に保存（80 KB 上限、超過時はファイル単位で絞る。BASE_BRANCH は status.json.base_branch、WORKING_BRANCH は status.json.feature_branch を Read で解決＝単体実行はオーケストレーター注入がないため status.json から解決、未設定なら HEAD）
  3. テンプレの `{{DIFF_AND_CODE}}` を差分で置換して `.orchestra/{orch-id}/codex-code-prompt.md` に Write
  4. `bash ~/.claude/scripts/codex-review.sh .orchestra/{orch-id}/codex-code-prompt.md .orchestra/{orch-id}/codex-review.md 300`
  5. 出力先頭 4 行の STATUS ヘッダを parse し、優先度別件数と STATUS 値を報告（silent failure 禁止）

  ## 重要
  - コードの編集は一切しない
  - Codex 出力の `-->` は `-- >` にエスケープしたまま codex-review.md に残すこと
```

5. サブエージェント完了後:
   - `.orchestra/{orch-id}/status.json` を更新: `phases.review.status: "completed"`, `phases.review.completed_at: "{ISO8601}"`
   - **Codex クロスモデル結果のマージ**（`.orchestra/{orch-id}/codex-review.md` が存在する場合）:
     - STATUS=OK かつ `NO_CODEX_FINDINGS` でない → Codex の Critical/High を review.md の Must Fix/Should Fix に `[Codex]` ラベル付きで追記、Medium/Low は `## Codex 追加指摘` セクションに追記
     - STATUS ≠ OK → review.md 末尾に `## Codex Review Status` セクションで STATUS と理由を明記
   - `.orchestra/{orch-id}/review.md` を Read して結果をユーザーに表示する

6. Must Fix がある場合:
```
⚠️ Must Fix が {N} 件あります。
修正するには /orchestrate を実行して修正フローに入るか、手動で修正してください。
```
