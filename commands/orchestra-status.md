オーケストレーションの現在の状態を表示する。

## セッション選択

1. `.orchestra/orch-*/status.json` を Glob で検索する（phase が "merged" のものは除外）
2. 結果が 0件 → 「アクティブなオーケストレーションはありません」と表示して終了
3. 結果が 1件 → そのセッションを自動選択（orch-id をユーザーに表示しない）
4. 結果が複数件:
   a. $ARGUMENTS に orch-id（`orch-` で始まる文字列）が含まれる → そのセッションを選択
   b. $ARGUMENTS に orch-id がない → 全セッションの一覧を表示する

## 旧形式の移行チェック

`.orchestra/status.json` が存在し、`.orchestra/orch-*/` ディレクトリが存在しない場合:
- 「旧形式のオーケストレーションが検出されました。`/orchestrate` を実行すると自動的に新形式に移行されます」と表示する

## 単一セッションの場合

Read して以下のフォーマットで表示する:

```
## 📊 オーケストレーション状態

### 基本情報
- **要望**: {request}
- **現在のフェーズ**: {phase}
- **開始**: {created_at}
- **最終更新**: {updated_at}
- **スコープ検証**: {scope_validation.status}（{scope_validation.attempts}/{scope_validation.max_attempts}）
- **修正イテレーション**: {iteration} / {max_iterations}

### フェーズ進捗
| フェーズ | 状態 | 開始 | 完了 |
|---|---|---|---|
| PM | {status} {emoji} | {started_at} | {completed_at} |
| テスト設計 | {status} {emoji} | {started_at} | {completed_at} |
| 実装 | {status} {emoji} | {started_at} | {completed_at} |
| 検証 | {status} {emoji} | {started_at} | {completed_at} |
| レビュー | {status} {emoji} | {started_at} | {completed_at} |
| QA | {status} {emoji} | {started_at} | {completed_at} |
| セキュリティ | {status} {emoji} | {started_at} | {completed_at} |

### タスク一覧（タスク分割がある場合）
| # | タスク名 | 状態 | 並列グループ |
|---|---|---|---|
| 1 | {name} | {status} | {parallel_group} |

### 利用可能なコマンド
- `/orchestrate` — 中断したフェーズから再開
- `/orchestra-review` — レビューを再実行
- `/orchestra-qa` — QA を再実行
- `/orchestra-merge` — main にマージ（承認済みの場合）
- `/orchestra-reset` — リセット（アーカイブ保存）
```

status の emoji マッピング:
- `pending` → ⏳
- `in_progress` → 🔄
- `completed` → ✅
- `skipped` → ⏭️

関連ファイルの存在も確認して表示する:
- `.orchestra/{orch-id}/task.md` — PM の実装指示
- `.orchestra/{orch-id}/test-spec.md` — テスト設計報告（TDD）
- `.orchestra/{orch-id}/result.md` — 実装結果
- `.orchestra/{orch-id}/verify.md` — 検証結果
- `.orchestra/{orch-id}/review.md` — レビュー結果
- `.orchestra/{orch-id}/qa.md` — QA チェックリスト

## 複数セッションの場合

各 status.json を Read し、以下のフォーマットで一覧表示する:

```
## 📊 オーケストレーション一覧

| # | ID | 要望 | フェーズ | 最終更新 |
|---|---|---|---|---|
| 1 | orch-xxx | APIリファクタ | implementing | 2026-04-03 12:30 |
| 2 | orch-yyy | ログイン画面修正 | reviewing | 2026-04-03 13:15 |

詳細: /orchestra-status {orch-id}
```
