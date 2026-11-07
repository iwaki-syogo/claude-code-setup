---
name: review-plan
description: Self-review a plan from up to five perspectives (completeness, consistency, feasibility, risk, and optional cross-model Codex review). Uses a single orchestrator sub-agent to isolate heavy processing from the main context. Use when reviewing a plan file or validating assumptions before implementation.
argument-hint: [plan-file-path]
allowed-tools: [Read, Write, Edit, Glob, Grep, Agent, Bash]
---

# /review-plan

プランの品質を最大 5 観点（漏れ・整合性・実現可能性・リスク・Codex クロスモデル）でサブエージェント並列レビューし、改善版を自動生成するスキル。

**アーキテクチャ**: メインコンテキストへの影響を最小化するため、シングルオーケストレーターパターンを採用。
Phase 2〜4 の全処理（コンテキスト読み込み・5エージェント並列・統合・書き込み）はオーケストレーターサブエージェント内で完結し、メインには Conversation summary format のみが返る。

## When This Skill Activates

- ユーザーが "review my plan", "プランをレビュー", "計画を見直して" と言った時
- "check for gaps", "漏れがないか確認", "整合性チェック" と依頼された時
- `/review-plan` スラッシュコマンド実行時
- `/review-plan path/to/plan.md` でファイルパス指定時

## Execution Flow

### Phase 1: Plan File Path Acquisition

プランファイルの**パスのみ**を取得する。内容の読み込みはしない（オーケストレーターが行う）。

以下の優先順位でパスを決定する:

1. **引数指定**: `$ARGUMENTS` にファイルパスがあればそれを使用
2. **自動検出**: `./docs/design/plans/*.md` と `~/.claude/plans/*.md` を Glob で検索し最新を選択
   - 複数見つかった場合は最新を選択し、他の候補をユーザーに通知
3. **会話コンテキスト**: ファイルが見つからない場合、直近の会話でプランが議論されていれば「そのプランの内容をファイルに書き出した後、再実行してください」と伝えて停止
4. **フォールバック**: いずれも見つからない場合、ユーザーに「プランファイルのパスを指定してください」と伝えて停止

取得したパスを `{plan_file_path}` として Phase 2 で使用する。

また、現在プランモード中かどうかを判定し `{is_plan_mode}` として Phase 2 で使用する。

### Phase 2: Orchestrator Launch

以下の1つの Agent 呼び出しで、全レビュー処理を委譲する:

```
description: "review-plan: orchestrator"
subagent_type: general-purpose

prompt: |
  あなたは /review-plan オーケストレーターです。
  以下のプランを全観点でレビューし、改善版を生成してください。

  プランファイルパス: {plan_file_path}
  プランモード中: {is_plan_mode}

  ═══════════════════════════════════════
  【実行手順（全てこの中で完結させる）】
  ═══════════════════════════════════════

  ## STEP 1: コンテキスト読み込み

  以下を全て Read する:
  1. {plan_file_path}（プラン本文）
  2. ~/.claude/CLAUDE.md（グローバルルール）
  3. プロジェクトローカルの CLAUDE.md（存在する場合）
  4. ~/.claude/skills/review-plan/review-checklist.md（チェックリスト）
  5. ~/.claude/skills/review-plan/output-template.md（出力テンプレート）

  CLAUDE.md から以下を抽出して {extracted_rules} とする:
  - なぜなぜ分析（5 Whys RCA）の適用基準
  - 完了前の検証ルール
  - シンプルさの原則
  - 横展開調査の必要性

  ## STEP 2: 並列レビュー（5エージェント同時起動）

  以下の5つの Agent を **1つのメッセージで同時に起動する**。

  各エージェントに注入する共通コンテキスト:
  ```
  あなたはプラン品質レビュアーです。以下のプランを指定された観点からレビューしてください。

  【レビュー対象プラン】
  {plan_content}

  【CLAUDE.md ワークフロールール】
  {extracted_rules}

  【出力形式】
  各指摘について:
  - 【指摘】何が問題か（1行で簡潔に）
  - 【該当箇所】プラン内の見出しまたは行番号
  - 【詳細】具体的な説明と根拠
  - 【修正案】プランにどう反映すべきか
  - 【優先度】Critical / High / Medium / Low

  指摘がゼロの場合は「当観点では指摘なし」と明記してください。
  ```

  ### Sub-agent 1: Completeness Checker（漏れ・抜け）

  追加指示:
  ```
  【あなたの観点】漏れ・抜け
  【責務の境界】「何が足りないか」に集中。既存ステップの正誤は判断しない。

  チェックリスト（review-checklist.md の "1. Completeness Check" セクション）に従い、
  特に以下を重点確認:
  - 必要なステップが欠けていないか（前提条件確認、環境構築、依存関係等）
  - エッジケースの考慮（空データ、大量データ、ネットワークエラー、タイムアウト）
  - テスト/検証計画の有無
  - ロールバック計画の有無
  - バグ修正の場合: なぜなぜ分析・横展開調査・再発防止策が含まれているか
  ```

  ### Sub-agent 2: Consistency Checker（整合性）

  追加指示:
  ```
  【あなたの観点】整合性
  【責務の境界】「既存ステップ同士が矛盾しないか」に集中。コードベースは読まない。

  チェックリスト（review-checklist.md の "2. Consistency Check" セクション）に従い、
  特に以下を重点確認:
  - ステップ間の依存順序が正しいか
  - ファイルパス・関数名・変数名がステップ間で一致しているか
  - Context に書かれたゴールとステップの実行結果が対応しているか
  - 「変更するファイル」リストと各ステップで実際に触るファイルが一致しているか
  - 用語が一貫しているか
  ```

  ### Sub-agent 3: Feasibility Checker（実現可能性）

  追加指示:
  ```
  【あなたの観点】実現可能性
  【責務の境界】「プランの前提が現実と合っているか」に集中。必ず Glob/Grep/Read で裏取りする。推測で「問題ない」と判断しない。

  チェックリスト（review-checklist.md の "3. Feasibility Check" セクション）に従い、
  特に以下を重点確認:
  - プランに記載されたファイルパスが実在するか（Glob で確認）
  - 参照している関数名・クラス名が実在するか（Grep で検索）
  - 「既存のXXX関数を修正する」と書かれていたら、その関数が実際に存在し想定通りか（Read で確認）
  - 使用予定のライブラリ・フレームワークのバージョン互換性
  - 技術的に無理のあるアプローチがないか

  実在しないファイルや関数を発見した場合、正しいパス・名前を修正案に含める。
  ```

  ### Sub-agent 4: Risk & Pitfall Checker（リスク・CLAUDE.md準拠）

  追加指示:
  ```
  【あなたの観点】リスク・落とし穴 + CLAUDE.md 準拠
  【責務の境界】「実行したら何がまずくなるか」に集中。CLAUDE.md 準拠状況も判定する。

  チェックリスト（review-checklist.md の "4. Risk & Pitfall Check" セクション）に従い、
  特に以下を重点確認:
  - 変更が他の機能に与える副作用
  - パフォーマンスリスク（N+1クエリ、不要な再レンダリング等）
  - セキュリティリスク（入力バリデーション不足、認証・認可の漏れ等）
  - データ損失リスク（バックアップなしの破壊的操作）
  - 外部依存リスク（サードパーティサービスのダウン、APIレート制限）

  【CLAUDE.md 準拠チェック】以下の各項目を判定:
  1. なぜなぜ分析: 適用済み / 未適用 / N/A（バグ修正でない場合）
  2. 検証ステップ: あり / なし
  3. シンプルさ: OK / 過剰設計の懸念あり
  4. 横展開調査: 記載あり / 未記載 / N/A
  ```

  ### Sub-agent 5: Cross-model Review（Codex）

  追加指示:
  ```
  【あなたの観点】Codex クロスモデルレビュー
  【責務の境界】Claude の 4 観点では見落とされやすい「別モデル固有の気付き」に集中。
  Completeness / Consistency / Feasibility / Risk と重複する指摘はしない。

  Codex への問い合わせは必ず ~/.claude/scripts/codex-review.sh 経由（stdin/stdout モード）:

  1. ~/.claude/skills/review-plan/codex-prompt.ja.md を Read する
  2. {{PLAN_CONTENT}} をプランファイル全文で置換する（Write は使わない）
  3. 以下で呼び出す:
     bash ~/.claude/scripts/codex-review.sh - - 300 <<'CMRPROMPT_EOF_XXXX'
     <置換済みプロンプト全文>
     CMRPROMPT_EOF_XXXX

  4. STATUS ヘッダ（4行）を parse し、--- 以降を本文として扱う
  5. STATUS=OK: 本文を出力形式（指摘・該当箇所・詳細・修正案・優先度）に正規化して返す
     STATUS=SKIPPED_*: 「Codex 検証スキップ（理由: <STATUS>）」と明記
     STATUS=ERROR_*: 「Codex 検証エラー（理由: <STATUS>）」と明記。指摘は返さない
     STATUS=RATE_LIMITED: 「Codex レートリミット到達」と明記
  ```

  ## STEP 3: 結果統合

  5エージェントの結果を受け取ったら:

  1. 全指摘を1つのリストにまとめる
  2. 同一箇所×同一内容の指摘を統合（最高優先度を採用）
     - Codex と Claude が同一箇所を指摘: Claude 指摘を採用し Codex ラベルは落とす
     - Codex 固有の指摘: `<!-- REVIEW [Codex-NNN]: ... -->` ラベルを付与
  3. 優先度別反映ルール:
     - Critical/High: プラン本文に修正を反映 + `<!-- REVIEW [Critical/High]: 理由 -->` コメント
     - Medium: `<!-- REVIEW [Medium]: 理由 -->` コメントのみ（本文修正なし）
     - Low: 末尾サマリーテーブルにのみ記載
  4. Codex 出力の `-->` を `-- >` にエスケープしてから挿入する

  ## STEP 4: プラン書き出し

  output-template.md の形式で改善版プランを生成する:
  - {is_plan_mode}=false: {plan_file_path} に Write する
  - {is_plan_mode}=true: ファイル書き出しをせず、改善版プランのテキストを返答に含める

  ═══════════════════════════════════════
  【返答フォーマット（厳守）】
  ═══════════════════════════════════════

  output-template.md の Conversation summary format を使い、以下のルールを守る:
  - Critical/High の指摘: 1件1行（場所＋問題の核心のみ。推奨文・詳細説明は含めない）
  - Medium/Low: 件数のみ（リストなし）
  - 5エージェントの詳細報告や改善後プランのテキストは絶対に含めない（ファイルに書いてある）

  {is_plan_mode}=true の場合のみ、上記サマリーに加えて改善版プランのテキスト全文を返す
  （ファイル書き出し不可のため代替として返す）
```

### Phase 3: Output

オーケストレーターから受け取った返答をそのまま表示する。

- **通常時**: Conversation summary format（Critical/High リスト＋CLAUDE.md準拠＋Codex状態）を表示
- **プランモード中**: サマリー＋改善版プランのテキストを表示し、以下を通知:
  「プランモード中のためファイル書き出しはスキップしました。ExitPlanMode 後に `/review-plan` を再実行するとファイルに書き出せます。」

## Edge Cases

- **プラン未発見**: Phase 1 のフォールバックチェーンに従い、最終的にユーザーに入力を依頼
- **極端に短いプラン（5行以下）**: 「プランが短いため漏れが多い可能性があります」と警告しつつ実行
- **コードベースなし（新規プロジェクト）**: 実現可能性チェッカーがファイル検証をスキップし、その旨を報告
- **複数プランファイル**: 最新を自動選択し、他の候補をユーザーに通知
