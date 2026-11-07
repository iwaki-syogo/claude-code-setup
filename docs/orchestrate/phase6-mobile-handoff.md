# /orchestrate Phase 6 — スマホ実機ハンドオフ仕様

> state ファイルは orch-id ごとの個別ファイルに分ける（全セッション共有の単一ファイルだと、並行セッションの checkpoint を上書き・削除してしまうため）。運用詳細は mobile-handoff-runbook.md の State files 節が正本。

## 目的

`/orchestrate` が Phase 6 (QA) を完了した時点で、ユーザーがすぐにスマホで実機テストできる状態にする。Web は VPN 経由でスマホから開ける dev URL を渡し、iOS は TestFlight にアップロードして内部テスター配信する。ユーザーの「OK」を待ってから Phase 7 (マージ) に進む。「NG」が返ったら Phase 5 (実装) に巻き戻す。

## 適用範囲

- 対象: `~/.claude/commands/orchestrate.md` の Phase 6 → Phase 7 遷移
- 関連コマンド: `~/.claude/commands/orchestra-qa.md`、`~/.claude/commands/orchestra-merge.md`
- 影響プロジェクト:
  - Web: `package.json` を持ち dev サーバーで動くもの（Next.js など）
  - iOS/macOS: `*.xcodeproj` / `*.xcworkspace` を持つもの

## 前提

- スマホと開発用 Mac が同じプライベート VPN（例: Tailscale）に入っていて、スマホから `http://<Mac の VPN IP>:<dev port>` で Mac の dev サーバーを開ける
- 各プロジェクトの dev port を、自分で用意するプロジェクト一覧ファイル（例: プロジェクトごとに「dev port:」行を書いた一覧）に 1 プロジェクト 1 ポートで書いておく

## Phase 6 完了時のフロー

### A) Web プロジェクトの場合

```
1. プロジェクト種別判定
   - package.json が存在 → Web flow
   - *.xcodeproj または *.xcworkspace が存在 → iOS flow (B 参照)
   - どちらでもない → スマホハンドオフをスキップして Phase 7 へ

2. dev port 解決
   - プロジェクト一覧ファイルの該当プロジェクト行から "dev port:" を取得
   - 見つからなければ ERROR を出してユーザーに介入依頼

3. dev サーバー reuse 判定
   - lsof -ti:PORT で LISTEN 中のプロセス検出
   - 検出された場合:
     - curl -s -o /dev/null -w "%{http_code}" http://localhost:PORT が 200 → reuse 採用
     - 200 以外 → 既存プロセスを kill して新規起動 (4.)
   - 検出されなかった場合 → 新規起動 (4.)

4. dev サーバー新規起動
   - package.json の scripts.dev を読み、ロックファイルからパッケージマネージャ判定
     - bun.lockb → bun run dev
     - pnpm-lock.yaml → pnpm dev
     - yarn.lock → yarn dev
     - 上記なし → npm run dev
   - バックグラウンド起動 (& 末尾 or nohup)。PID と port を `~/.claude/state/orchestrate-handoff-{orch-id}.json` の `web` フィールドに記録
   - 起動後 curl http://localhost:PORT を 1 秒ごとに最大 30 秒間ポーリング、200 が返るまで待機
   - 30 秒タイムアウトしたら起動失敗としてユーザーに介入依頼

5. VPN の IP 取得
   - VPN クライアントの CLI で自分の IPv4 を取得
   - 成功 → IPv4 アドレス取得
   - 失敗 → VPN の接続を試行、それでも失敗ならチャットで「VPN がつながっていません。手動で起動してください」と AskUserQuestion で介入依頼

6. URL 構築
   - ベース: http://{VPN_IP}:{PORT}
   - orchestrate の作業対象ページが特定できる場合 (タスク定義に "/items ページに X 追加" のような記述がある場合):
     - 該当ページ URL を主 URL とする
     - チャットには「作業対象: {page_url} / プロジェクト top: {top_url}」両方を併記

7. 通知送信 (2 系統同時)
   - チャット: 作業対象 URL と top URL を Markdown コードブロックで表示
   - PushNotification: 同 URL を含む 1 行メッセージ (< 200 文字)

8. ユーザー検証待ち (タイムアウトなし)
   - checkpoint を保存してセッションを終え、ユーザーが `/orchestrate resume` で再開する（詳細は runbook の Step 3）
   - 緩和策 1: 30 分後 / 2 時間後 / 8 時間後 / 24 時間後に再リマインド（4 回で終了）
   - 緩和策 2: dev サーバー watchdog を 1 分間隔で起動 (起動方法は「スクリプト」節)
   - 緩和策 3: orchestrate の現在 phase / dev サーバー PID / URL を `~/.claude/state/orchestrate-handoff-{orch-id}.json` に保存 (Claude Code 再起動でも復元可能に)

9. ユーザー応答ハンドリング
   - 「OK」/「approve」/「lgtm」等 → 緩和策で立てたバックグラウンドプロセスを全て停止 → Phase 7 へ進む
   - 「NG」/「修正」/「修正必要」+ 内容 → 緩和策プロセス停止 → Phase 5 (実装) に NG 内容を渡して巻き戻す
   - その他テキスト → 「OK か NG か明示してください」と再質問
```

### B) iOS プロジェクトの場合

```
1. プロジェクト種別判定 (上記 A-1 参照)

2. Build 番号自動インクリメント
   - agvtool next-version -all で CURRENT_PROJECT_VERSION を +1
   - コミット: "chore: bump build number to {N}"

3. Archive
   - xcodebuild -workspace/-project ... -scheme {SCHEME} -configuration Release \
     -archivePath /tmp/{project}-{N}.xcarchive archive
   - 失敗時は xcodebuild ログをユーザーに提示して停止

4. TestFlight アップロード
   - xcrun altool --upload-app -f /tmp/{project}-{N}.ipa -t ios \
     --apiKey <your-asc-api-key-id> --apiIssuer <your-asc-issuer-id>
   - export options plist はアプリ配布用スキル（例: ~/.claude/skills/app-distribution/）のテンプレを流用
   - App Store Connect API キーの ID と Issuer ID は git 管理外の設定から渡す（この文書に値を書かない）

5. 内部テスター配信
   - ASC API (App Store Connect API) で TestFlight processing 完了をポーリング (最大 30 分)
   - processing 完了後、internal test group に自動配信
   - リリースノートは Phase 5 の commit message から自動生成

6. 通知送信
   - チャット: 「TestFlight アップロード完了。Build {N}。スマホの TestFlight アプリで確認してください。」
   - PushNotification: 同内容を 1 行で

7. ユーザー検証待ち (A-8 と同じ。タイムアウトなし + 緩和策。iOS では watchdog は不要)

8. ユーザー応答ハンドリング (A-9 と同じ。OK → Phase 7、NG → Phase 5 巻き戻し)
```

## Phase 7 完了時のクリーンアップ

```
1. dev サーバー kill (Web の場合のみ)
   - lsof -ti:{PORT} | xargs kill -TERM (起動元を問わず port を listen している全プロセスを kill)
   - 5 秒待って残っていれば kill -KILL

2. watchdog / reminder バックグラウンドプロセス停止（自分の orch-id の分だけ）
   - `~/.claude/state/orchestrate-handoff-{orch-id}.json` と `orchestrate-reminder-queue-{orch-id}.jsonl` を削除

3. iOS の場合は特になし (TestFlight ビルドはそのまま残す)
```

## 事前セットアップ (一度きり)

### Web プロジェクトの package.json

各 Web プロジェクトの scripts.dev を 0.0.0.0 bind にしておく。これにより orchestrate でも手動 dev 起動でも VPN 経由のスマホから見える状態になる。

| 種類 | 変更前 | 変更後 |
|---|---|---|
| Next.js | `next dev` | `next dev -H 0.0.0.0` |
| Vite | `vite` | `vite --host 0.0.0.0` |

注: 各プロジェクトの実際の scripts.dev を読んで、使っているフレームワークに合ったフラグを選ぶ。

### スクリプト

- `~/.claude/scripts/orchestrate-dev-watchdog.sh`
  - 引数: PORT、プロジェクトパス、dev コマンド (再起動用)、orch-id
  - 1 分間隔で curl http://localhost:PORT をポーリング
  - 連続 3 回失敗で dev サーバー再起動
  - SIGTERM を受けたら停止
  - Homebrew PATH 補強を冒頭に含める（GUI から起動した Claude Code の子プロセスでは PATH が欠けるため）

- `~/.claude/scripts/orchestrate-reminder.sh`
  - 引数: メッセージ、orch-id
  - 30 分後 / 2 時間後 / 8 時間後 / 24 時間後の 4 回再リマインドして終了
  - SIGTERM を受けたら停止

### state ディレクトリ

dev サーバー情報と checkpoint を **1 ファイルに統合**。詳細スキーマは `mobile-handoff-runbook.md` の「State files」節を参照。

- `~/.claude/state/orchestrate-handoff-{orch-id}.json` — 統合 state（dev サーバー + checkpoint）
  ```json
  {
    "schema_version": 1,
    "orch_id": "orch-20260520-...",
    "project": "my-app",
    "project_type": "web",
    "phase": "awaiting_mobile_qa",
    "feature_branch": "feature/...",
    "started_at": "2026-05-20T10:00:00+09:00",
    "awaiting_since": "2026-05-20T10:05:00+09:00",
    "web": {
      "pid": 12345,
      "port": 3000,
      "command": "pnpm dev",
      "dev_url": "http://<vpn-ip>:3000",
      "page_url": "http://<vpn-ip>:3000/items"
    },
    "ios": null
  }
  ```
- `~/.claude/state/orchestrate-reminder-queue-{orch-id}.jsonl` — reminder 発火ログ（append-only）
- `~/.claude/state/orchestrate-handoff-dev-{orch-id}.log` — dev サーバー stdout/stderr

## エラーハンドリング

| 状況 | 振る舞い |
|---|---|
| dev port がプロジェクト一覧にない | チャットでユーザーに「このプロジェクトの dev port を登録してください」と介入依頼 |
| dev サーバー起動が 30 秒以内に 200 を返さない | エラーログを表示してユーザーに介入依頼 |
| VPN がつながっておらず再接続も失敗 | チャットで「VPN を手動で起動してください」と介入依頼 |
| VPN の IP が自分の設定ファイルに書いた値と異なる | warning を出して両方を併記、設定ファイルの更新を提案 |
| TestFlight upload 失敗 | xcodebuild / altool ログを提示してユーザーに介入依頼 |
| TestFlight processing が 30 分で完了しない | 「processing が長引いています。ASC ダッシュボードを確認してください」と通知し、processing 完了待ちを継続 |
| Web プロジェクトの scripts.dev に 0.0.0.0 bind が無い | warning を出してユーザーに事前セットアップ未完了であることを伝える (orchestrate は localhost only URL を送る) |

## 設計上の考え方

- **自動化できるものは自動化する**: TestFlight upload と dev サーバー起動は完全自動化
- **スマホ実機の確認はユーザー本人が行う**: ブラウザ自動操作（Chrome MCP 等）での画面確認は QA フェーズで済ませ、ここではユーザーが自分のスマホで触る
- **リマインダーはセッション外でも動くバックグラウンドスクリプトで実装する**（「あとで知らせます」と口で言うだけにしない）
- **UI/framework 変更は QA フェーズ内で実環境の証拠を取る**。本機能はその後のユーザー検証フェーズを追加するもので、QA の証拠集めを置き換えない
- **未確認を「対象外」にすり替えない**: ユーザー検証 OK が出るまで Phase 7 に進まない

## 実装作業の単位

1. `~/.claude/scripts/orchestrate-dev-watchdog.sh` を作る
2. `~/.claude/scripts/orchestrate-reminder.sh` を作る
3. `~/.claude/commands/orchestrate.md` の Phase 6 → 7 遷移ロジックを本仕様に置き換え
4. `~/.claude/commands/orchestra-qa.md` の出力フォーマットに「dev サーバーの起動状況」を追加 (Phase 6 で reuse 判定するため)
5. `~/.claude/commands/orchestra-merge.md` の冒頭に Phase 7 クリーンアップ処理を追加
6. 各 Web プロジェクトの package.json scripts.dev を 0.0.0.0 bind に修正
7. プロジェクト一覧ファイルに dev port 行を追加・確認
8. 動作確認: 1 つの Web プロジェクトで Phase 6 を空タスクで通して end-to-end 確認

## オープン項目

- Web 以外で package.json 持ちのプロジェクト (ツール類など) は誤判定リスクあり → "next dev" / "vite" / 既知パターンを検出してホワイトリスト化を検討
- VPN の IP が頻繁に変わる環境では URL がすぐ古くなる → VPN の名前解決（例: Tailscale の MagicDNS）の採用を検討
- ユーザーが「OK」を返した後、QA で起動した dev を残したまま Phase 7 完了で kill する仕様だが、次の作業で reuse したいケースがあるかもしれない → 将来必要なら `--keep-dev` フラグ追加
