プランの品質を5観点（漏れ・整合性・実現可能性・リスク、および Codex のクロスモデルレビュー）でレビューし、改善版を自動生成する。
メインコンテキストの節約のため、レビュー全体を1つのオーケストレーターサブエージェントに委譲する。

---

## Input

$ARGUMENTS

---

## Execution

**重要: レビュー全体をサブエージェントに委譲し、メインコンテキストにはサマリーのみ返す。**

1. プランファイルのパスを特定する（$ARGUMENTS → docs/design/plans/*.md の最新 → 会話コンテキスト順）
2. 以下のプロンプトで Agent ツールを使い **1つのオーケストレーターサブエージェント** を起動する:

```
あなたはプランレビューオーケストレーターです。以下の手順で全フェーズを実行し、最後にサマリーのみを返してください。

プランファイル: {特定したプランファイルパス}

## 実行手順

1. 以下を Read して必要な情報を揃える:
   - {プランファイルパス}（レビュー対象）
   - ~/.claude/skills/review-plan/SKILL.md（実行フロー定義）
   - ~/.claude/skills/review-plan/review-checklist.md（チェックリスト）
   - ~/.claude/skills/review-plan/output-template.md（出力テンプレート）
   - プロジェクト直下の CLAUDE.md（あれば）

2. SKILL.md の Phase 2 内の STEP 2 に従い、最大5つのレビューサブエージェントを並列起動する（5つ目は Codex のクロスモデルレビュー）。
   各サブエージェントには プラン全文 + 担当観点のチェックリスト を渡す。

3. 全サブエージェントの結果を受け取ったら SKILL.md の Phase 2 内の STEP 3 に従い指摘を統合する。

4. 修正済みプランを output-template.md のフォーマットで生成し、元のプランファイルに Write で上書きする。

5. 以下のサマリーのみを返す（詳細な指摘一覧は返さない）:
   - **Modified plan**: {ファイルパス}
   - **Issues found**: {合計} (Critical: N, High: N, Medium: N, Low: N)
   - **Critical / High 一覧**: 各1行
   - **CLAUDE.md compliance**: 4項目の判定結果
   - **Codex Review Status**: STATUS / version / findings

あなたが返す内容は上記サマリーのみ。指摘の詳細全文・各サブエージェントの出力・プラン全文は返さないこと。
```

3. サブエージェントから受け取ったサマリーをそのまま表示する（SKILL.md の Phase 3: Output に当たる）。
