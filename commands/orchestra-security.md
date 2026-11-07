セキュリティ監査フェーズのみを単体で実行する。

## セッション選択

1. `.orchestra/orch-*/status.json` を Glob で検索する（phase が "merged" のものは除外）
2. 結果が 0件 → 「アクティブなオーケストレーションはありません」と表示して終了
3. 結果が 1件 → そのセッションを自動選択（orch-id をユーザーに表示しない）
4. 結果が複数件:
   a. $ARGUMENTS に orch-id（`orch-` で始まる文字列）が含まれる → そのセッションを選択
   b. $ARGUMENTS に orch-id がない → 一覧表示 + **AskUserQuestion ツール** で「どのセッションのセキュリティ監査を実行しますか？」と尋ねる

## 前提条件

`.orchestra/{orch-id}/status.json` が存在し、実装済みのコードがあること。

## 前提条件チェック:
- status.json が存在しない → 「オーケストレーションが開始されていません」と表示して終了
- phase が `"planning"` → 「実装がまだ完了していません」と表示して終了

## 手順

1. `.orchestra/{orch-id}/status.json` を Read して前提条件チェック

2. `.orchestra/{orch-id}/status.json` を更新:
   `phases.security.status: "in_progress"`,
   `phases.security.started_at: "{ISO8601}"`

3. **Agent ツール** で Security Auditor サブエージェントを起動する:

```
subagent_type: general-purpose
model: opus
description: "セキュリティ監査: 脆弱性分析"
prompt:
  あなたはセキュリティ監査の専門家です。

  ## 手順
  1. ~/.claude/agents/security-auditor.md を Read して監査手順を確認すること
  2. プロジェクトの CLAUDE.md を Read して技術スタック・ルールを把握すること
  3. .orchestra/{orch-id}/task.md を Read して PM の指示を確認すること
  4. .orchestra/{orch-id}/result.md を Read して実装報告を確認すること
  5. git diff ${BASE_BRANCH}...${WORKING_BRANCH:-HEAD} で差分を取得すること（${BASE_BRANCH}=status.json.base_branch を Read。未設定なら origin/main → origin/master → git merge-base HEAD @{u} で推定。${WORKING_BRANCH}=status.json.feature_branch を Read で解決する＝単体実行はオーケストレーターからの注入がないため status.json から解決する。未設定なら HEAD にフォールバック）
  6. 変更されたファイルとその周辺を Read して詳細分析すること
  7. .orchestra/{orch-id}/security.md にセキュリティ監査結果を Write すること

  ## 重要
  - コードの編集は一切しない（Read のみ）
  - Must Fix / Should Fix / Nice to Have を厳密に分類する
  - Must Fix がある場合は修正指示を具体的に（ファイル名・行番号・修正案）記載する
```

4. サブエージェント完了後:
   - `.orchestra/{orch-id}/status.json` を更新: `phases.security.status: "completed"`, `phases.security.completed_at: "{ISO8601}"`
   - `.orchestra/{orch-id}/security.md` を Read して結果サマリーをユーザーに表示する

5. Must Fix がある場合:
```
⚠️ セキュリティの Must Fix が {N} 件あります。
修正するには /orchestrate を実行して修正フローに入るか、手動で修正してください。
```
