# Mobile Handoff Runbook（orchestrate Phase 6.5 + Phase 7）

**これはランブックであり、スラッシュコマンドではない。** `/orchestrate` 本体が Phase 6 完了後に Read する内部参照ドキュメント。

呼び出し元: `~/.claude/commands/orchestrate.md` の Phase 6 で `phase: "approved"` が立ったタイミング、または resume 時に `phase: "approved"` を検出したタイミング。

背景仕様書: `~/.claude/docs/orchestrate/phase6-mobile-handoff.md`

---

## State files（orch-id ごとに分離）

> **設計方針**: state ファイルは **orch-id ごとの個別ファイル**にする。全セッション共有の単一ファイル（旧パス `orchestrate-handoff.json`）だと、並行する別オーケストレーションの checkpoint を上書き・削除してしまうため。
> **後方互換**: per-id ファイルが無く、旧パスのファイルが存在して `orch_id` が自セッションと一致する場合のみ旧ファイルを読んでよい。**`orch_id` が一致しない旧ファイルは他セッションの checkpoint なので、読まない・書かない・消さない。**

Phase 6.5 / Phase 7 で使う state ファイル:

### 1. `~/.claude/state/orchestrate-handoff-{orch-id}.json`（統合 state）

dev サーバー情報 + checkpoint を兼ねる JSON ファイル（セッションごとに 1 個）。Phase 6.5 開始時に作成、Phase 7 完了時に**自分の orch-id のファイルだけ**削除。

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
  "ios": null,
  "watchdog_pid": 12346,
  "reminder_pid": 12347
}
```

- Web プロジェクトの場合: `web` を populated、`ios` は null
- iOS プロジェクトの場合: `ios` を populated（`{ "test_flight_build": 42 }`）、`web` は null
- `watchdog_pid` / `reminder_pid`: Step 2-A-7 / 2-B-6 で起動した緩和策プロセスの PID。Phase 7 の停止はこの PID（または orch-id を含む pkill パターン）で**自セッション分だけ**行う
- 書き込みは **常に全体を Write**（部分更新ではなく Read → merge → Write の atomic 書き換え）

### 2. `~/.claude/state/orchestrate-reminder-queue-{orch-id}.jsonl`（reminder 発火ログ）

append-only の JSONL。`orchestrate-reminder.sh` に orch-id を渡すとこのファイルに発火ごとに 1 行追加。resume 時に発火回数を表示する参考情報。

```jsonl
{"queued_at":"2026-05-20T10:35:00Z","label":"30min","message":"..."}
{"queued_at":"2026-05-20T12:05:00Z","label":"2h","message":"..."}
```

### 3. `~/.claude/state/orchestrate-handoff-dev-{orch-id}.log`（dev サーバー stdout/stderr）

dev サーバーと watchdog による respawn の出力（watchdog に orch-id を渡すと per-id に分離される）。トラブル時の調査用。Phase 7 クリーンアップでは削除しない。

---

## Phase 6.5: スマホ実機ハンドオフ + ユーザー検証

**目的**: ユーザーがすぐにスマホで実機テストできる状態を作る。Web は VPN 経由でスマホから開ける dev URL、iOS は TestFlight ビルドを届け、「OK」を待ってから Phase 7（マージ）に進む。

> **`ORCH_WORKTREE`（W_orch）の解決（P-A）**: 本ランブックで参照する `ORCH_WORKTREE` は `.orchestra/{orch-id}/status.json.worktree_dir`（Phase 1 で作成した W_orch の完全展開絶対パス。in-place／git 非運用時は `null`）にバインドする。dev サーバー起動・build/test はこの W_orch 内で行う。`ORCH_WORKTREE` が空/`null` なら cwd=main（`$PWD`）で従来通り動作する（後方互換）。**オーケストレーター本体の cwd は常に main 固定で移動しない**（永続 `cd` 禁止＝`.orchestra` 相対参照を壊すため。W_orch へ入るのは `(cd "${ORCH_WORKTREE:-$PWD}" && …)` サブシェルに限定）。

### Step 1: プロジェクト種別判定

1. Glob で以下を確認する:
   - `package.json` が存在 → **Web flow**（Step 2-A へ）
   - `*.xcodeproj` または `*.xcworkspace` が存在 → **iOS flow**（Step 2-B へ）
   - どちらでもない → ハンドオフをスキップして Phase 7（マージ）へ直行

### Step 2-A: Web flow

> 🚨 **認証ゲート付きアプリの自己検証必須**
> ログイン必須のアプリ（未ログインで `/login` 等にリダイレクトされる）では、**ユーザーに「ログインして確認して」と丸投げしない**。ハンドオフ前に Claude 自身が検証できる状態を保証する:
> 1. **テストアカウント確認**: プロジェクト CLAUDE.md の「テストアカウント」節 / git 管理外の非公開の保管場所を確認。
> 2. **あれば**: dev サーバー起動後、Claude がブラウザ自動操作（Chrome MCP 等）でそのアカウントでログインし、変更箇所を実環境で検証（real-env evidence）してからハンドオフする。ユーザーは「最終確認」だけで済む。
> 3. **無ければ**: ハンドオフ前に**一度だけ**ユーザーに検証用ログイン（email/password）を依頼し、git 管理外のローカル秘密置き場に保管 + プロジェクト CLAUDE.md にポインタを追記する（秘密の入力が必要なものは作業の最初にまとめて頼む）。以後はこのアカウントで Claude が自己検証する。
> 4. **禁止**: テストアカウントが無い状態で「ログインして確認して」とだけ伝えて待つこと（ユーザーがログインで詰まる原因になる）。
> なお dev のログイン経路は env 注入が前提になっていることがある（プロジェクト固有のメモを参照）。ログインが資格情報エラーまで到達するかをダミー入力で先に切り分けると env／資格情報／CAPTCHA のどれが原因かを素早く判別できる。

1. **dev port 解決**:
   - プロジェクト名を解決する: cwd basename（`basename "$(git rev-parse --show-toplevel)"`＝cwd は常に main 固定なので実プロジェクト名になる）を第一候補とし、取得できない場合は `.orchestra/{orch-id}/status.json.project`（Phase 1 で記録した cwd basename）へフォールバックする
   - 自分で用意するプロジェクト一覧ファイル（例: プロジェクトごとに「dev port:」行を書いた一覧）を Read し、そのプロジェクト名の「dev port:」行を取得
   - 見つからなければチャットで「dev port がプロジェクト一覧に登録されていません」と表示し、AskUserQuestion で「ポートを手入力する / ハンドオフをスキップする」を選ばせる

2. **dev サーバー reuse 判定**:
   - `.orchestra/{orch-id}/status.json.dev_server` を Read（QA が記録済み）
   - `status: "running"` の場合 → curl http://localhost:{port} で 200 を確認 → 200 なら reuse 採用
   - `status: "not_started"` または 200 以外 → 既存プロセスを kill（`lsof -ti:{port} | xargs kill -TERM`）してから新規起動（Step 2-A-3）

3. **dev サーバー新規起動（W_orch 内で起動）**:
   - `${ORCH_WORKTREE:-$PWD}/package.json` を Read して `scripts.dev` を取得（W_orch は Phase 1 で deps 実体化済み）
   - ロックファイル判定でパッケージマネージャ決定（W_orch 側のロックファイルを見る）:
     - `bun.lockb` → `bun run dev`
     - `pnpm-lock.yaml` → `pnpm dev`
     - `yarn.lock` → `yarn dev`
     - それ以外 → `npm run dev`
   - 起動: `(cd "${ORCH_WORKTREE:-$PWD}" && nohup {pkg_mgr} dev > ~/.claude/state/orchestrate-handoff-dev-{orch-id}.log 2>&1 &)`（W_orch 内で起動する。`ORCH_WORKTREE` 空/`null` なら cwd=main で従来通り＝後方互換。永続 `cd` はしない＝サブシェルに閉じる）
   - 起動後 1 秒間隔で最大 30 秒、curl http://localhost:{port} で 200 を待つ
   - 30 秒タイムアウトなら「dev サーバー起動失敗」をユーザーに報告して停止
   - 起動成功したら `~/.claude/state/orchestrate-handoff-{orch-id}.json` を Write（`web` フィールドに `{ pid, port, command, dev_url: null, page_url: null }`、`ios: null`、`phase: "running"`）

> **注記（worktree ライフサイクル・運用限界／コスト）**:
> - **dev port 衝突（EADDRINUSE）**: 同一プロジェクトを 2 セッション並列で回すと同じ dev port を奪い合い EADDRINUSE になる。これは **worktree 隔離では解けない別軸の運用限界**であり、片方の dev サーバーを止めて対応する（プロジェクト一覧の dev port は 1 プロジェクト 1 ポート）。
> - **コスト（L-9）**: W_orch は uniform 生成（常に作成）で Node リポでは毎回フル deps を実体化するため、doc/config だけの軽微 orchestration でも分オーダー＋数百 MB/worktree のコストがかかる。

4. **VPN の IP 取得**（スマホと Mac を同じプライベート VPN に入れておく前提）:
   - VPN クライアントの CLI で自分の IPv4 を取得する（例: Tailscale なら `tailscale ip -4`）
   - 成功 → IPv4 を取得
   - 失敗 → VPN の接続コマンドを試行（ユーザー承認なしで行ってよいかは自分のルールで決めておく。VPN 内限定で外部公開にはならないことが前提）
   - それでも失敗 → AskUserQuestion で「VPN がつながっていません。手動で起動してください」と通知。ユーザーが OK を返すまで待つ

5. **URL 構築**:
   - Top URL: `http://{vpn_ip}:{port}/`
   - 作業対象ページ URL（特定可能なら）: `task.md` の変更対象に「/items ページに ...」のような自然言語が含まれるか確認。複数ページなら代表 1 つを選ぶ
   - 特定不能なら top URL のみ

6. **通知送信（2 系統同時）**:
   - チャットに以下を Markdown で表示:
     ```
     📱 スマホ実機テストの準備ができました
     - 作業対象: {page_url}（特定できた場合のみ）
     - Top: {top_url}
     ```
   - PushNotification で同 URL を 1 行送信（200 文字以内）

7. **緩和策バックグラウンドプロセス起動**:
   - watchdog: `nohup bash ~/.claude/scripts/orchestrate-dev-watchdog.sh {port} "{project_dir}" "{dev_command}" "{orch-id}" >/dev/null 2>&1 &`（orch-id を必ず第 4 引数で渡す。後で orch-id 指定の pkill で自セッション分だけ止めるため）
   - reminder: `nohup bash ~/.claude/scripts/orchestrate-reminder.sh "スマホ実機テスト未完了。{top_url} で確認してください。" "{orch-id}" >/dev/null 2>&1 &`（同上、第 2 引数で orch-id を渡す）
   - `orchestrate-handoff-{orch-id}.json` を更新: `web.dev_url` / `web.page_url`（Step 2-A-3 で書いた本体に URL を merge）+ `watchdog_pid` / `reminder_pid`（起動直後の `$!` を記録）

8. → Step 3（ユーザー検証待ち）へ

### Step 2-B: iOS flow

1. **Build 番号自動インクリメント**:
   - `agvtool next-version -all` を実行（CURRENT_PROJECT_VERSION を +1）
   - 成功したら `git add . && git commit -m "chore: bump build number"` でコミット
   - 失敗時は Implementer subagent に「build 番号を +1 してコミットして」と委譲

**🚨 Archive 前の起動・描画自己検証ゲート（必須・iOS）**:
- `xcrun simctl boot` でシミュレータ起動 → `xcodebuild build -scheme {scheme} -destination 'platform=iOS Simulator,name=iPhone 16'` で Debug ビルド → `xcrun simctl install booted {app}` → `xcrun simctl launch booted {bundle_id}` → `xcrun simctl io booted screenshot /tmp/{project}-launch.png`（起動直後＋今回変更した画面）
- 起動クラッシュ・対象画面に到達不可・空白描画のいずれかなら **以降の Archive / upload を行わず `phase: "blocked"`** にし、`.orchestra/{orch-id}/ios-render.log` とスクショパスを記録してユーザーに報告する（TestFlight 配信は時間がかかり、SwiftUI の描画破綻は配信＋インストール後にしか判明しないため配信前に潰す）。UI の変更は実環境での証拠（起動・対象画面のスクショ）を取ってから先へ進むのが原則
- 問題なければ次の Archive へ進む

2. **Archive 作成**:
   - スキーマと workspace/project は `xcodebuild -list` で取得
   - `xcodebuild -workspace {project}.xcworkspace -scheme {scheme} -configuration Release -archivePath /tmp/{project}-{N}.xcarchive archive`
   - 失敗時は xcodebuild ログを `.orchestra/{orch-id}/archive.log` に Write してユーザーに介入依頼

3. **TestFlight アップロード**:
   - `xcrun altool --upload-app -f /tmp/{project}-{N}.ipa -t ios --apiKey <your-asc-api-key-id> --apiIssuer <your-asc-issuer-id>`
   - App Store Connect API キーの ID と Issuer ID は自分の環境で管理している場所（git 管理外の設定ファイル等）から渡す。値をこのファイルに直書きしない
   - 詳細手順は `~/.claude/skills/app-distribution/SKILL.md` を参照（同等のスキルがあれば）

4. **内部テスター自動配信**:
   - ASC API で TestFlight processing 完了をポーリング（最大 30 分、1 分間隔）
   - processing 完了後、internal test group に自動配信
   - リリースノートは Phase 5 の commit message から自動生成（最新 5 件、Conventional Commits の `feat:` `fix:` のみ抽出）
   - 30 分経っても processing が完了しない場合は「processing が長引いています。ASC ダッシュボードを確認してください」と通知して継続待ち

5. **通知送信（2 系統同時）**:
   - チャットに以下を表示:
     ```
     📱 TestFlight アップロード完了
     - Build: {N}
     - 配信先: 内部テスター
     - スマホの TestFlight アプリで確認してください
     ```
   - PushNotification で同内容を 1 行送信

6. **緩和策バックグラウンドプロセス起動**:
   - reminder のみ: `nohup bash ~/.claude/scripts/orchestrate-reminder.sh "TestFlight Build {N} の実機テスト未完了" "{orch-id}" >/dev/null 2>&1 &`
   - `~/.claude/state/orchestrate-handoff-{orch-id}.json` を Write（`ios: { test_flight_build: N }`、`web: null`、`phase: "running"`、`project_type: "ios"`、`reminder_pid: {$!}`）
   - dev サーバー watchdog は iOS では不要（dev サーバーがないため）

7. → Step 3（ユーザー検証待ち）へ

### Step 3: checkpoint 保存 → セッション終了（待機しない）

**コンセプト**: 「AskUserQuestion でタイムアウトなし待機」をやめ、即座にセッションを終了する。ユーザーは検証完了後に `/orchestrate resume` で再開する。これによりメインセッションの context を保持し続けない（context 汚染を防ぐ）。

1. **checkpoint 保存**:
   - `.orchestra/{orch-id}/status.json` を更新:
     - `phase: "awaiting_mobile_qa"`
     - `phases.mobile_handoff.status: "awaiting"`
     - `phases.mobile_handoff.awaiting_since: "{ISO8601}"`
     - `phases.mobile_handoff.attempts: {現在のループ回数 + 1}`（初回は 1）
     - Web の場合: `phases.mobile_handoff.dev_url: "{top_url}"`, `phases.mobile_handoff.page_url: "{page_url or null}"`
     - iOS の場合: `phases.mobile_handoff.test_flight_build: {N}`
   - `~/.claude/state/orchestrate-handoff-{orch-id}.json` を Read → 既存内容にこのフィールドを merge → Write:
     - `phase: "awaiting_mobile_qa"`
     - `awaiting_since: "{ISO8601}"`
     - その他のフィールド（orch_id / project / project_type / feature_branch / web / ios / watchdog_pid / reminder_pid）は Step 2-A-3 または Step 2-B-6 で書いた値をそのまま保持

2. **チャットに最終メッセージを表示**:
   ```
   ✅ Phase 6.5 完了（スマホ実機テスト準備完了）

   📱 検証 URL: {top_url} (Web) または TestFlight Build {N} (iOS)
   {作業対象ページがあれば併記}

   --------------------------------------------------------
   ⏸️  orchestrate セッションをここで終了します。
   理由: 検証中に context を保持し続けないため（context 汚染防止）

   スマホで検証完了後、以下のいずれかで再開してください:
     /orchestrate resume       — 最新の orchestrate を再開
     /orchestrate resume {orch-id}  — orch-id を指定して再開
   --------------------------------------------------------

   ⏰ リマインダーは macOS 通知センター + queue ファイルに記録します
     - 30 分後 / 2 時間後 / 8 時間後 / 24 時間後の 4 回で終了
   ```

3. **orchestrate セッション終了**:
   - **次の Tool Use を呼ばずに**、完全に応答を終える
   - dev サーバー / watchdog / reminder スクリプトはバックグラウンドで生存し続ける
   - 完了レポートは出さない（まだマージしていないため）

→ ここで 1 回 Claude Code セッション終了。ユーザーが `/orchestrate resume` を実行するまでメインセッションは再起動しない

---

### Step 4: ユーザー応答処理（resume 時のみ実行）

**呼ばれるタイミング**: ユーザーが `/orchestrate resume` を実行し、status.json の `phase: "awaiting_mobile_qa"` が検出された時。orchestrate.md の resume フローからジャンプして来る。

1. **checkpoint と現状確認**:
   - `~/.claude/state/orchestrate-handoff-{orch-id}.json` を Read。無ければ: (a) 旧パス `orchestrate-handoff.json` が存在し `orch_id` が自セッションと一致する場合のみそれを読む（レガシー後方互換）、(b) それも無ければ status.json から再構築
   - `~/.claude/state/orchestrate-reminder-queue-{orch-id}.jsonl`（無ければ旧共有 `orchestrate-reminder-queue.jsonl`）を Read してリマインダー発火回数をユーザーに表示（参考情報）
   - Web の場合: dev サーバーが生きているか curl で確認。死んでいれば再起動（Step 2-A-3 と同じ手順、ただし `handoff.json.web.port` から port を読む）

2. **AskUserQuestion で応答を聞く**:
   - 質問: 「スマホ実機テストの結果を教えてください（待機: {awaiting_since} から {経過時間}）」
   - 選択肢:
     - (a) **OK**: 問題なし、マージへ進む
     - (b) **NG**: 修正が必要（理由を入力欄に記載）
     - (c) **キャンセル**: orchestrate を停止する

3. **応答ハンドリング**:

   - **(a) OK の場合**:
     - バックグラウンドプロセス停止（**自セッション分のみ**）: handoff json の `watchdog_pid` / `reminder_pid` に `kill -TERM`。PID 不明時のフォールバックは orch-id スコープ付き `pkill -TERM -f "orchestrate-dev-watchdog.sh.*{orch-id}"` / `pkill -TERM -f "orchestrate-reminder.sh.*{orch-id}"`（orch-id なしの全体 pkill は他セッションを巻き込むため禁止）
     - status.json を更新: `phase: "approved"`, `phases.mobile_handoff.status: "approved"`, `phases.mobile_handoff.completed_at: "{ISO8601}"`。`phases.qa.evidence_pending` が `"ui_handoff"` の場合は、この実機 OK が Phase 6 判定で routing した UI evidence の収集完了に当たるため `phases.qa.evidence_pending: "resolved_by_handoff"` に更新する
     - → Phase 7（自動マージ）へ進む

   - **(b) NG の場合**:
     - バックグラウンドプロセス停止（同上）
     - status.json を更新: `phase: "fixing_from_mobile_qa"`, `phases.mobile_handoff.status: "rejected"`, `phases.mobile_handoff.ng_reason: "{ユーザー入力した理由}"`
     - → **Phase 5（実装）に巻き戻し**: Implementer サブエージェントを起動して NG 内容を伝える:
       ```
       subagent_type: general-purpose
       model: opus
       description: "修正: スマホ実機 NG 対応"
       prompt:
         あなたは実装担当エンジニアです。スマホ実機テストで NG が出ました。
         ~/.claude/agents/implementer.md を Read して行動規範を確認すること。
         .orchestra/{orch-id}/task.md と result.md を Read すること。

         ORCH_WORKTREE={status.json.worktree_dir}
         WORKING_BRANCH={feature_branch}
         - cwd は移動しない。ソース編集は `${ORCH_WORKTREE}/…` の絶対パスで行い、build/test/lint は `(cd "${ORCH_WORKTREE:-$PWD}" && …)` サブシェルで W_orch 内で実行すること（`ORCH_WORKTREE` 空/`null` なら cwd=main で従来通り＝後方互換）。永続 `cd` は禁止（`.orchestra` 相対参照を壊す）。対象ファイルを `git checkout/restore/stash` で巻き戻さないこと。

         ## ユーザーから報告された NG 内容
         {ユーザーが AskUserQuestion で入力した NG 理由}

         この NG 内容のみを修正し、W_orch 内でビルド・テスト・lint が通ることを確認後、修正完了報告を返すこと。
         新規ブランチは作らず `${WORKING_BRANCH}`（W_orch に checkout 済みの現在の feature ブランチ）でコミットすること。コミットメッセージに "fix: address mobile QA feedback - {要約}" を含めること。
       ```
     - 修正完了後、Phase 5（Verifier）→ Phase 6（Reviewer/QA）→ Phase 6.5（再度スマホハンドオフ）と進む
     - `phases.mobile_handoff.attempts` が **5 回**に達したら `phase: "blocked"` にして停止。「スマホ QA で 5 回 NG が続いています。手動介入してください」と表示

   - **(c) キャンセルの場合**:
     - バックグラウンドプロセス停止（同上・自セッション分のみ）
     - status.json を更新: `phase: "cancelled_at_mobile_qa"`
     - state ファイルを削除（**自分の orch-id のファイルのみ**: `orchestrate-handoff-{orch-id}.json` / `orchestrate-reminder-queue-{orch-id}.jsonl`。他セッションのファイル・レガシー共有ファイルは orch_id 一致を確認できた場合を除き消さない）
     - feature ブランチはそのまま残す。ユーザーが後で `/orchestra-merge` を手動実行することを案内
     - 停止

→ OK の場合 Phase 7 へ、NG の場合 Phase 5 へ、キャンセルの場合終了

---

## Phase 7: 自動マージ + クリーンアップ

**目的**: Phase 6.5 でユーザー OK を得たら、自動的に main へマージし、dev サーバー等の後始末をする。

1. （外部通知なし）開始通知は送らない。チャット以外の通知手段（チャットツールへの投稿など）を使いたい場合はここに足す。何もしなければ次のステップへ進む。

2. **feature_branch のバインド**:
   - `.orchestra/{orch-id}/status.json.feature_branch` を取得し `{feature_branch}` 変数にバインド
   - null または欠落 → `git branch --show-current` をフォールバック
   - フォールバックも `main` / `master` の場合 → 「feature ブランチが特定できません」と表示して停止

3. **マージ実行（並列セッション安全・直列化スクリプト経由・⑦）**:
   - **`git checkout main && git merge` を直に叩かない**（複数 /orchestrate セッションが並列で main にマージするとコミット取りこぼしが起きる）。直列化スクリプトを使う:
   - **cwd 不変アサーション（merge-safe 直前・実チェック）**:
     ```bash
     if [ "$(git rev-parse --show-toplevel)" = "${ORCH_WORKTREE}" ]; then echo "FATAL: cwd drifted to W_orch"; exit 1; fi
     ```
     （cwd が W_orch を指すと REPO_HASH が別ロック化し Part2 の直列化がサイレント消失＝コミット取りこぼしが起きる。単一セッションでは絶対露見しない silent bug のため実チェックで置く。`ORCH_WORKTREE` 空/`null` なら常に不一致で通過）
   - **merge-safe 呼び出し**:
     ```bash
     bash ~/.claude/scripts/orchestrate-merge-safe.sh "$(git rev-parse --show-toplevel)" {feature_branch} {base_branch} "Merge {feature_branch}: {request の要約}"
     ```
     （第1引数 = repo の toplevel＝現在の作業ツリー、`{base_branch}` = `status.json.base_branch`）
   - スクリプトは: mkdir mutex で並列マージを直列化 → `origin/<base>` を fetch 再確認 → base を checkout している worktree を特定 → クリーン確認 → `git merge --no-ff`（コンフリクトは自動 abort）。先頭行 STATUS を parse する（`OK` は `MERGE_COMMIT`/`MERGE_DIR` も出力）

4. **STATUS が ERROR_* の場合**:
   - `ERROR_MERGE_CONFLICT`: スクリプトが `merge --abort` 済み（部分状態なし）。「マージコンフリクト。手動で `git checkout {base の local 名} && git merge --no-ff {feature_branch}` で解決してください」と表示して停止。dev サーバー・orch worktree は残す
   - `ERROR_DIRTY_WORKTREE`: main 作業ツリーに未コミット変更あり → ユーザーに退避を依頼して停止
   - `ERROR_LOCK_TIMEOUT`: 他セッションのマージが継続中（300s 超）→ 時間をおいて `/orchestrate resume` を案内して停止
   - いずれも feature ブランチ・orch worktree は残す（再開/手動対応できるよう）

5. **STATUS が OK / NOOP_ALREADY_MERGED の場合**:
   - `.orchestra/{orch-id}/status.json` を更新: `phase: "merged"`, `phases.merge.status: "completed"`, `phases.merge.completed_at: "{ISO8601}"`
   - merge commit hash はスクリプト出力の `MERGE_COMMIT` を使う（`NOOP_ALREADY_MERGED` の場合は既存 main HEAD＝既にマージ済み）

6. **クリーンアップ**:

   仕様: `~/.claude/docs/orchestrate/phase6-mobile-handoff.md`

   以下を順に実行する（best effort、エラーで止まらない）:

   a. **dev サーバー kill（Web の場合）**:
      - `~/.claude/state/orchestrate-handoff-{orch-id}.json` を Read（無ければ旧パス `orchestrate-handoff.json` を読み、`orch_id` が自セッションと一致する場合のみ採用。どちらも無ければスキップ）
      - JSON の `web.port` を取得し `lsof -ti:{port} | xargs kill -TERM`
      - 5 秒待って残っていれば `kill -KILL`
      - `project_type` が `"ios"` の場合は本ステップ全体をスキップ

   b. **watchdog / reminder プロセス停止（自セッション分のみ）**:
      - handoff json の `watchdog_pid` / `reminder_pid` に `kill -TERM`
      - PID 不明時のフォールバック: `pkill -TERM -f "orchestrate-dev-watchdog.sh.*{orch-id}"` / `pkill -TERM -f "orchestrate-reminder.sh.*{orch-id}"`（orch-id なしの全体 pkill は並行セッションの watchdog/reminder を巻き込むため禁止）

   c. **state ファイル削除（自分の orch-id のファイルのみ）**:
      - `rm -f ~/.claude/state/orchestrate-handoff-{orch-id}.json`
      - `rm -f ~/.claude/state/orchestrate-reminder-queue-{orch-id}.jsonl`
      - レガシー共有ファイル（`orchestrate-handoff.json` / `orchestrate-reminder-queue.jsonl`）は、`orchestrate-handoff.json` の `orch_id` が自セッションと一致する場合のみ削除してよい。**一致しない場合は他セッションの checkpoint なので絶対に消さない**
      - `~/.claude/state/orchestrate-handoff-dev-{orch-id}.log` は残す（調査用）

7. **worktree 撤去 → feature ブランチの後始末（merge-safe → worktree remove → branch -d の順を厳守）**:
   - **順序厳守**: `git branch -d` を worktree 撤去より先にやると `cannot delete branch used by worktree` で exit=1 になる。必ず worktree remove を先に行う
   - **worktree 撤去**: `ORCH_WORKTREE`（status.json.worktree_dir・非 null）があれば `git worktree remove "${ORCH_WORKTREE}"` を実行する。**dev 生成物（node_modules・.next 等）で worktree が dirty だと remove が止まる**ため、Phase 7 は merged 確定経路なので `git worktree remove --force "${ORCH_WORKTREE}"` を使う（または上記クリーンアップ 6-a で dev サーバー停止＋生成物削除後に remove）。`ORCH_WORKTREE` が null（in-place／旧セッション）なら worktree remove はスキップする（`.orchestra` は main ツリー側なので退避不要・touch しない）
   - **feature ブランチ削除**: AskUserQuestion で「feature ブランチ {feature_branch} を削除しますか？」を聞く（リモート push 済みのため、merge 済みでも残しておいて後で参照したい場合もあるため）
   - YES → `git branch -d {feature_branch}` を実行（worktree 撤去後なので安全に削除できる）

8. （外部通知なし）完了通知は送らない。チャット以外の通知手段を使いたい場合はここに足す。何もしなければ次へ進む。

→ 完了レポートへ（呼び出し元の orchestrate.md の「完了レポート」セクションへ戻る）
