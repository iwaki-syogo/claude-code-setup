# API / Security / Service Rules

### 8. 課金操作プリフライトチェック（課金承認手順の正本。CLAUDE.md 危険操作カテゴリ A から参照される）
外部 API を呼び出す前に以下を必ず確認する:
- **これは課金が発生する操作か？** — API ドキュメントの料金ページを確認
- **最新の料金はいくらか？** — 公式ドキュメントで裏取り。ハードコード値を鵜呑みにしない
- **ユーザーに金額を提示し、承認を得たか？** — AskUserQuestion で「この操作で約 $X かかります。実行しますか？」と確認
- **「テストだから」は免除理由にならない** — テスト実行でも課金は発生する

### 9. 外部 API 統合チェックリスト
新しい外部 API を呼び出す実装を追加する前に以下を確認する:
- **必須パラメータの完全列挙**: curl 例だけでなく、公式 API Reference の request schema を直接参照し、"Required" マーク付きフィールドを全て列挙する
- **サンプルに登場しない必須パラメータに注意**: curl 例はサンプルの最小構成で、必須パラメータが省略されていることがある（例: Runway の `ratio`）
- **エラーレスポンス形式の確認**: 検証エラーの構造、再試行可能なステータスコード
- **ローカル curl 検証**: 実装前にローカルで curl を実行してリクエスト/レスポンスを確認

#### 課金 API のバグ修正における鉄則（背景: ~/.claude-knowledge/rules/incidents.md#r9）
- **ローカル失敗 ≠ サーバー側未実行**: POST で課金を開始した後、ポーリングで local がクラッシュしても、サーバー側は完了して課金済みの可能性がある。エラー = 無課金と判断しない
- **reflex retry は禁止**: 原因を特定せずに「もう一度試す」だけで課金が多重発生する。原因を確定してから意図的に 1 回だけ再実行する
- **HTTP method ベース retry 必須**: GET/HEAD/PUT/DELETE/OPTIONS は冪等なので retry 可。POST/PATCH は非冪等なので retry 禁止（5xx を POST で retry すると課金が multiple 発生し得る）
- **pre-flight check は無料 endpoint で**: API キーの有効性確認は GET + 課金なしの endpoint（models list 等）で行う。本番 endpoint を "ちょっと試す" のは禁止
- **startGeneration 失敗時の警告**: 課金 API を呼ぶコードは例外時に必ず「課金されている可能性がある」旨を stderr に出力する
- **プロジェクト単位で spend cap を必ず設定**: 新規プロジェクト作成時は課金上限をセットで設定する。未設定のプロジェクトで本番 API を叩かない

### 10. ユーザーに手順を案内する前の裏取り必須化（全タスク共通）

ユーザーに「◯◯のやり方」「設定の場所」「コマンドの打ち方」「ボタンの位置」を指示する前に、**必ず裏取りしてから**案内する。モデル内部知識だけで断定的に書かない。

**裏取り対象**: OS の UI メニュー・設定パス、ブラウザ操作手順、外部サービスのダッシュボード UI（Supabase / Vercel / Stripe 等）、CLI のフラグ・サブコマンド（`git` / `gh` / `supabase` 等）、設定ファイルのキー名、Claude Code 内部仕様（`settings.json` key / directory convention / hook interface 等）、URL を含む SPEC の参照文献。

**裏取り方法**: 公式ドキュメントを WebFetch / WebSearch / CBA で実機確認 / ユーザー環境を先行確認（`sw_vers` / `--version` 等）/ `--help` / `man` でローカル確認。

**禁止**: モデル内部知識だけで断定的に書くこと。裏取り不能な場合は「バージョン依存で断言できない」と明示し、必要な出力の共有依頼は AskUserQuestion で選択肢化して出す（CLAUDE.md の AskUserQuestion 原則に従う。秘密情報の受け取りのみ平文依頼可）。

背景: ~/.claude-knowledge/rules/incidents.md#r10

### 11. 外部ツール紹介時のスタンス確認
MCP サーバー／SDK／フレームワーク等の情報整理を依頼された場合、「採用候補か／採用しない前提か／情報収集のみか」を最初の応答冒頭で短く確認する。確認前にデフォルト肯定トーンで書かない。

### 12. 二系統ルーティングのヘルスチェック必須化
外部サービス連携で Webhook + Polling のような二系統ルーティングを持つ場合:
- 起動時にどちらが active かヘルスチェックを行い、排他関係に違反していたら warning を通知する
- silent failure を許容しない。エラーや 409 Conflict は必ずログに記録する
- README またはコード内コメントに排他性を明文化する

背景: Telegram Bot API webhook と getUpdates は排他（~/.claude-knowledge/rules/incidents.md#r12）。

### 13. Telegram Bot routing の単一方式徹底
新規プロジェクトで Telegram Bot を利用する場合、**routing 方式を 1 つに統一**する:
- **Webhook 方式**: setWebhook を登録し、getUpdates は呼ばない
- **Polling 方式**: setWebhook を呼ばず、getUpdates で long-polling する

両方を混在させると getUpdates が 409 Conflict で失敗する。同一 Bot トークンを複数プロセスで共有する場合も方式を一貫させる。

### 14. 外部ツール導入前のセキュリティ監査必須化

`npm install -g` / `pip install` / `brew install` / `claude plugin install` / `claude plugin marketplace add` / `gem install` / `cargo install` / `go install` / `pnpm add -g` / `yarn global add` / `bun install -g` を実行する前に必ず以下を確認する。PreToolUse フック（`~/.claude/hooks/tool-install-audit.sh`）が監査前の導入を止める。

**監査チェックリスト（全項目を裏取りしてから入れる）**:
1. **Publisher provenance**: 公式 org か、maintainer 一覧・repository URL が claim 先と一致するか
2. **依存ツリー**: `npm view <pkg> dependencies` / `pip show` で確認、typosquatting 疑いの依存名がないか
3. **インストール時スクリプト**: `postinstall` / `preinstall` / `prebuild` が無いか、あれば中身を Read
4. **コードエントリポイント**: CLI / daemon / hook が初回実行時に何をするか
5. **ネットワーク露出**: TCP listen の有無、外部 URL fetch、hooks の自動登録
6. **ファイル権限要件**: `~/.ssh` `~/.env` 等の機密ファイルへのアクセス要否
7. **既知 CVE**: インストール対象バージョンの脆弱性

監査を済ませてから入れる。監査に通らなかった・中止したものは入れない。監査結果は会話コンテキストに残す。フックを通す印（`SKIP_TOOL_AUDIT=1`）は、監査の結果を会話に示し、ユーザーが同じターンで明示の YES を出した後にだけ付ける。

背景: ~/.claude-knowledge/rules/incidents.md#r14

### 15. 外部サービス依存の可視化（全プロジェクト必須）

各プロジェクトの CLAUDE.md 末尾に外部サービス依存を明文化する。書式例（ref/ID・プラン名・URL のみ記載、金額・API key は git の外の非公開の保管場所へ）:
```
## 外部サービス依存
- Supabase: ref=`<project ref>`, plan=`Pro`
- Vercel: project=`xxx`, production_url=`https://xxx.vercel.app`
- Apple: Bundle ID=`com.xxx`, IAP商品=[monthly, yearly]
- Stripe: account=`<account id>`, mode=test|live
```

### Human-input secrets 節 (プロジェクト CLAUDE.md で義務化)

各プロジェクト CLAUDE.md に `## Human-input secrets` 節を必ず置く。新規の human-input env は、人が入力する値だと名前で分かる命名規約に従う（ローテーションの前に「誰に新しい値を渡すか」を確かめるため）。背景: `~/.claude-knowledge/rules/incidents.md#r15-human-input`

### 16. プロジェクト停止・archive 時の棚卸しチェックリスト

停止時は `~/.claude-knowledge/rules/incidents.md#r16` のチェックリストを全件実施し、完了ログを auto memory ディレクトリの `archived_<project>.md` に残す。（外部サービス停止 → repo archive → CLAUDE.md 除去の 3 Step）

## セキュリティポリシー
- settings.json の deny ルールで、取り返しのつかない削除・ディスク操作（rm -rf /、dd、mkfs 等）、パッケージの公開（npm publish 等）、秘密ファイルの中身を出すコマンドを止める
- deny は補助で、完全な防御ではない。CLAUDE.md ルール遵守が主防御
- git push --force, git reset --hard 等は deny ではなく確認プロンプトで運用（ユーザー指示時は実行可）
- curl|bash, wget|sh 等のリモートコード実行パターンは実行しない
- .env, .p8, SSH鍵の内容を Read・cat・出力しない
- 機密ファイルへのアクセスは PreToolUse フックでも止める（補助。ルール遵守が主防御）

### .env のキー確認（値を漏らさず構造だけ見る）

`.env` の **値**はコンテキスト／transcript に入れない（漏れた瞬間ローテーション対象）。一方で「どのキーがあるか・set か empty か」は env 未定義のデバッグや新規キー追加に必要なので、以下の 2 段で対応する。秘密を守るフックは、この用途のために緩めない。

- **キー名＋ダミー値を見たい** → 値の入っていないテンプレート（`.env.example` など）を読む。各プロジェクトでこれを整備・最新化するのが第一選択。
- **実ファイルのキー有無を確認したい** → `~/.claude/scripts/env-redact.sh <project-dir>`（プロジェクトのディレクトリを渡す）を使う。`KEY=<set>` / `KEY=<empty>` だけを出力し、値は一切出さない（コメント内の長いトークンもマスク）。
  - 値そのものが要る作業（API キーの疎通テスト等）は値を出力させず、ユーザーに直接実行を依頼するか、git の外の非公開の保管場所から読む形で扱う。

### 機密情報のコミット混入抑止

新規プロジェクト初期化時は秘密ファイル作成**前**に `.gitignore` へ以下を追加してコミット:
`.secrets/`、`secrets/`、`.credentials/`、`.env`、`.env.*`（!.env.example 等を除く）、`*.p8`、`*.pem`、`*.key`、`AuthKey_*`

**4 層防御**:
1. `.gitignore` 契約（秘密情報は git 管理外の場所に置き、上のパターンで除外する）+ グローバルの gitignore が最終防壁
2. `secret-guard.sh` フック（コミットの経路でも秘密ファイルの混入を止める）
3. gitleaks pre-commit hook（各プロジェクトに導入）
4. GitHub Secret Scanning + Push Protection（Public リポは必ず有効化、Private は Free プランでは不可）

事故発生時: commit された瞬間にその値はローテーション対象。history 削除より先にローテーション。即 Issue に記録してユーザーに口頭で通知する。

## Codex クロスモデルレビュー

`/review-plan` と `/orchestrate` で Codex CLI を別モデルレビュアーとして統合。呼び出しは `~/.claude/scripts/codex-review.sh` 経由のみ（`codex exec` 直呼び禁止）。自動スキップ: `CI=true` / `ORCH_SKIP_CODEX=1` / `REVIEW_PLAN_SKIP_CODEX=1` / CLI 未インストール・未ログイン / 機密検知 / 100 KB 超過。RATE_LIMITED 3 連続でハード警告。
