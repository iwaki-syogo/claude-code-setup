---
name: video
description: 動画ファイルの読み取り・内容理解・編集・クラウド入出力。info / extract-frames / transcribe / understand / cut / concat / subtitle / speed / fetch / upload サブコマンドを提供。
argument-hint: <subcommand> [args]
allowed-tools: [Read, Write, Edit, Bash, Glob, Grep]
---

# video skill

動画ファイルの読み取り・内容理解・編集を行う Claude Code スキル。

## 依存ツール

以下のコマンドラインツールが必要です。

- `ffmpeg` — 動画デコード・フレーム抽出
- `ffprobe` — メタ情報取得（ffmpeg 同梱）
- `whisper-cli` — 音声文字起こし（whisper.cpp）
- `yt-dlp` — YouTube 等からの動画ダウンロード（fetch コマンド）
- `aws` — AWS CLI（S3 からの fetch / S3 への upload）
- `rclone` — Google Drive 等への upload
- `node` >= 18
- `pnpm`

### インストール（macOS）

```bash
brew install ffmpeg whisper-cpp node yt-dlp awscli rclone
npm install -g pnpm
```

### 事前設定

- **AWS CLI**: `aws configure` で認証情報を設定
- **rclone**: `rclone config` でリモート（例: `drive`）を設定

## サブコマンド

### Phase 1: 読み取り・理解

### 1. `info`
`ffprobe` を使って動画のメタ情報（長さ・解像度・コーデック・fps 等）を JSON で出力します。

### 2. `extract-frames`
`ffmpeg` で指定間隔のサムネイルフレームを抽出し、contact sheet（格子状の 1 枚画像）を生成します。

出力先は `/tmp/claude-video/<uuid>/frame_0001.jpg` …（結果の `output_path` と `frames` に実パスが入る）。成功時は一時フォルダを**残す**ので、返されたパスをそのまま `Read` で読める。エラー時だけ削除する。不要になったら呼び出し側が `output_path` を削除する（OS の一時領域なので再起動でも消える）。

### 3. `transcribe`
`whisper-cli` を使って音声トラックを文字起こしし、SRT / JSON を出力します。

### 4. `understand`
**2 段階動作**のサブコマンドです。

1. **第 1 段階（このスキル）**: `extract-frames` + `transcribe` を内部で実行し、contact sheet 画像と SRT ファイルを生成して stdout に出力パスを JSON で返します。
2. **第 2 段階（Claude 本体）**: Claude が出力された contact sheet 画像と SRT テキストを `Read` で読み込み、それらを根拠に動画内容を要約・説明します。

スキル側は LLM 呼び出しを行わず、Claude 本体のマルチモーダル理解に委ねます。

### Phase 3: 編集

### 5. `cut`
`ffmpeg` で動画をトリミングします。`-c copy` によるストリームコピーで高速・無劣化。

- `from` / `to` は `HH:MM:SS` 形式

### 6. `concat`
複数の動画を `ffmpeg` で結合します。解像度・fps・サンプルレートが一致する場合は concat demuxer（高速）、不一致の場合は自動 normalize して再エンコードします。

### 7. `subtitle`
`ffmpeg` で字幕を付与します。

- `burn=true`: ハードサブ（映像に焼き込み、Noto Sans JP フォント指定）
- `burn=false`（デフォルト）: ソフトサブ（mov_text トラックとして mux）

### 8. `speed`
`ffmpeg` で動画の再生速度を変更します。

- 映像: `setpts` フィルタ
- 音声: `atempo` フィルタ（0.5-2.0 の範囲制約に自動対応）+ `loudnorm` (I=-16 LUFS)
- 音声トラックなしの場合は映像のみ処理

### Phase 4: クラウド入出力

### 9. `fetch`
YouTube や S3 から動画をダウンロードします。

- YouTube URL → `yt-dlp` で取得（mp4 形式、プレイリスト無効）
- S3 URL（`s3://` または `https://bucket.s3.amazonaws.com/`）→ `aws s3 cp` で取得
- SSRF 防止: プライベート IP・未許可ホストは拒否
- タイムアウト: 10 分
- エラー時は不完全ファイルを自動削除

**注意**: YouTube からのダウンロードは著作権法を遵守してください。自分がアップロードした動画や、明示的にダウンロードが許可されている動画のみが対象です。

### 10. `upload`
ローカル動画ファイルをクラウドにアップロードします。

- `s3://bucket/key` → `aws s3 cp` でアップロード
- `drive:path` → `rclone copy` でアップロード
- `public: true` で S3 の場合は `--acl public-read` を付与
- アップロード後に存在確認を実施（失敗時は warning に追加）

**注意**: upload は破壊的操作です。既存ファイルの上書きに注意してください。

### 出力ファイル規約（Phase 3 共通）

- デフォルト出力名: `./out_<cmd>_<timestamp>.mp4`
- 既存ファイルが存在する場合は `force=true` なしでエラー（無警告上書き禁止）

## 出力規約

- **stdout**: 1 行の JSON（機械可読）。
- **stderr**: 進捗ログ・診断メッセージ（人間可読）。

この分離により、呼び出し側は stdout のみを JSON としてパースできます。

## 動画の生成について

動画の**生成**（紹介動画・デモ動画・アニメ等）は video Skill では扱いません。紹介動画・デモ動画は make-video スキル、手描きアニメ調の短編は make-anime スキルの担当です。

**video Skill の担当範囲**: 読み取り（info / extract-frames / transcribe / understand）・編集（cut / concat / subtitle / speed）・クラウド入出力（fetch / upload）

## 準備と呼び出し方

初回だけ、このフォルダで依存を入れてビルドします（`dist/cli.js` ができます）。

```bash
cd ~/.claude/skills/video && pnpm install && pnpm build
```

依存を更新した後も同じ手順で組み立て直します。利用者に見える変化（エラーの中身・受け付ける値の範囲）は `CHANGELOG.md` にあります。

CLI は「サブコマンド ＋ JSON 1 つ」で呼びます。結果は stdout に 1 行の JSON で返ります。

```bash
node ~/.claude/skills/video/dist/cli.js info '{"path":"./sample.mp4"}'
node ~/.claude/skills/video/dist/cli.js cut '{"path":"./sample.mp4","from":"00:01:00","to":"00:02:30"}'
```

テストは `pnpm test`（vitest）です。

## 起動方法

- スラッシュコマンド: `/video <subcommand> [args]`
- 自然文トリガ: 「この動画の内容を要約して」「動画のメタ情報を教えて」等

## 例

```bash
/video info ./sample.mp4
/video extract-frames ./sample.mp4 --interval 5
/video transcribe ./sample.mp4 --lang ja
/video understand ./sample.mp4
/video cut ./sample.mp4 --from 00:01:00 --to 00:02:30
/video concat ./part1.mp4 ./part2.mp4 -o merged.mp4
/video subtitle ./sample.mp4 ./subs.srt --burn
/video speed ./sample.mp4 --rate 1.5
/video fetch https://www.youtube.com/watch?v=VIDEO_ID -o downloaded.mp4
/video fetch s3://my-bucket/videos/clip.mp4
/video upload ./output.mp4 s3://my-bucket/videos/output.mp4
/video upload ./output.mp4 drive:videos/output.mp4
```
