QA フェーズのみを単体で実行する。

## セッション選択

1. `.orchestra/orch-*/status.json` を Glob で検索する（phase が "merged" のものは除外）
2. 結果が 0件 → 「アクティブなオーケストレーションはありません」と表示して終了
3. 結果が 1件 → そのセッションを自動選択（orch-id をユーザーに表示しない）
4. 結果が複数件:
   a. $ARGUMENTS に orch-id（`orch-` で始まる文字列）が含まれる → そのセッションを選択
   b. $ARGUMENTS に orch-id がない → 一覧表示 + **AskUserQuestion ツール** で「どのセッションの QA を実行しますか？」と尋ねる

## 前提条件

`.orchestra/{orch-id}/status.json` が存在し、実装済みのコードがあること。

## 手順

1. `.orchestra/{orch-id}/status.json` を Read して現在の状態を確認する

2. 前提条件チェック:
   - status.json が存在しない → 「オーケストレーションが開始されていません」と表示して終了
   - phase が `"planning"` → 「実装がまだ完了していません」と表示して終了

3. `.orchestra/{orch-id}/status.json` を更新: `phases.qa.status: "in_progress"`, `phases.qa.started_at: "{ISO8601}"`

4. **Agent ツール** で QA サブエージェントを起動する:

```
subagent_type: general-purpose
model: opus
description: "QA: テスト項目作成と自動テスト実行"
prompt:
  あなたは QA エンジニアです。

  ## 手順
  1. ~/.claude/agents/qa.md を Read して QA 観点を確認すること
  2. .orchestra/{orch-id}/task.md と .orchestra/{orch-id}/result.md を Read すること
  3. 変更内容に基づいてテスト項目を作成すること
  4. 自動テストの検出と実行:
     - package.json の test スクリプト → npm test / yarn test
     - pytest / go test / swift test
     - Makefile の test ターゲット
     → 見つかれば実行し、結果を記録する
  5. .orchestra/{orch-id}/qa.md にチェックリスト + テスト実行結果を Write すること

  ## 重要
  - コードの編集は一切しない
  - テスト実行結果は Pass/Fail を明記する
  - 手動確認が必要な項目は操作手順を具体的に記載する
  - .orchestra/{orch-id}/test-spec.md があれば Read してテストカバレッジの十分性を確認すること

  ## 実機検証 evidence の必須化（UI / framework integration を含む変更時）
  task.md の変更対象に UI / Server Component / middleware / framework binding（next/image, next/font 等）/ ブラウザ API が含まれる場合、qa.md に **実機 evidence 3 点セット** を必ず記載しなければ Pass にしない:
  1. **navigate URL**: 実機で navigate した完全 URL
  2. **期待文字列マッチ結果**: `mcp__browser__read_page` の出力から期待 token をどの ref に何件含まれるか grep 相当で照合
  3. **screenshot + 文字列読み合わせ**: `mcp__browser__screenshot` を取得し、画像内テキストを 1 行ずつ読んで期待 token を視覚で確認した位置を列挙

  禁止: 視覚的印象だけの判定 / ユニットテスト GREEN を実機 evidence の代替として使うこと
  Pass の一次根拠は read_page の文字列マッチ。screenshot は補助証拠。
  （`mcp__browser__*` はブラウザ操作 MCP の例。使っているブラウザ自動化ツールの同等の機能に読み替える）

  ## Dev サーバー起動状況の記録（スマホ実機ハンドオフ連携）
  QA が dev サーバーを起動した場合、または起動済みの dev サーバーを利用した場合は、qa.md の冒頭に以下のセクションを必ず追加する:

  ```
  ## Dev Server
  - status: running | not_started
  - port: 3000  (running の場合のみ)
  - pid: 12345  (running の場合、lsof -ti:PORT で取得)
  - command: pnpm dev  (running の場合、起動した実コマンド)
  - started_by: qa | external  (qa = この QA で起動、external = 既に起動していた)
  ```

  not_started の場合は port / pid / command / started_by を省略してよい。
  この情報は Phase 6.5（スマホ実機ハンドオフ）で reuse 判定に使われる。背景: phase6-mobile-handoff.md
```

5. サブエージェント完了後:
   - `.orchestra/{orch-id}/status.json` を更新: `phases.qa.status: "completed"`, `phases.qa.completed_at: "{ISO8601}"`
   - `.orchestra/{orch-id}/qa.md` を Read して結果サマリーをユーザーに表示する
   - **dev サーバー情報を status.json に転記**: qa.md 冒頭の `## Dev Server` セクションを parse し、`status.json.dev_server: { status, port, pid, command, started_by }` に書き込む。セクションがなければ `{ status: "not_started" }` を記録する
