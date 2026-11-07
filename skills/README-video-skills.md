# make-anime / make-video — Claude Code の動画づくりスキル

Claude Code に動画を作らせるための、自作のスキル 2 つです。Built with Claude: Japan 2026 の期間中（2026-11）に、提出作品 Otodoke の動画を作りながら作りました。

| スキル | 何を作るか |
|---|---|
| `make-anime/` | 手描き 2D アニメ調の短編（キャラが動いて物語を演じる。声なし・曲と効果音つき）。絵と効果音は全部 Python のコードで描き・合成する。メインのエージェントが監督になり、担当ごとのサブエージェントに作画させ、静止画を見て直し続ける手順と、土台のコード（`kit/`） |
| `make-video/` | 紹介動画・デモ動画・縦型広告など。HTML で映像を作る HyperFrames に、日本語ナレーション（手元の AivisSpeech Engine）、権利を確かめた BGM（Mixkit）、効果音の自動配置、書き出し後の測定を足した手順と道具（`vk`） |

## 使い方

1. このリポジトリの `skills/make-anime/` と `skills/make-video/` を `~/.claude/skills/` に置きます（コピーかシンボリックリンク）。

   ```
   ~/.claude/skills/make-anime/SKILL.md
   ~/.claude/skills/make-video/SKILL.md
   ```

2. Claude Code で「アニメを作って」「デモ動画を作って」のように頼むと、スキルが使われます。手順は各 `SKILL.md` にあります。
3. 作品は既定で `~/videos/<slug>/` に作られます。変えるときは `MAKE_ANIME_VIDEOS_DIR`（make-anime）・`VK_VIDEOS_DIR`（make-video）を設定します。

make-anime は曲の取得に make-video の `vk music-fetch` を使うので、2 つとも置いてください。

## 必要なもの（各自で入れる）

このリポジトリには、コードと手順だけが入っています。道具・音声モデル・曲・効果音・フォントは入っていません。**どれも各自で入れ、各素材の規約を各自で確かめてください。**

- macOS（Apple Silicon で確認。`/System/Library/Fonts/` のフォントを使う所があります）
- Claude Code
- ffmpeg / ffprobe（9 で確認）
- **make-anime**: Python 3.12 と numpy・scipy・pillow・opencv-python-headless（確かめた版は `make-anime/kit/README.md`。`kit/new_project.sh` が venv を作るコマンドを表示します）
- **make-video**:
  - Node.js と、Claude Code のプラグイン HyperFrames（https://github.com/heygen-com/hyperframes ）。`vk`・`hf` は `~/.claude/plugins/cache/hyperframes/hyperframes/<版>/` を探します
  - AivisSpeech Engine（https://github.com/Aivis-Project/AivisSpeech-Engine ）の macOS arm64 版を、`run` が `~/.hyperframes/aivis-engine/macOS-arm64/run` に来るように展開します。起動は `make-video/scripts/aivis-start.sh`（127.0.0.1:10101 だけで待ち受け。初回は音声モデルを取得します）。ログイン時に自動で起動したいときは `make-video/scripts/install-engine-autostart.sh`
  - numpy の入った Python。既定は `~/.hyperframes/tts-venv/bin/python`、無ければ `VK_PYTHON` か `python3`
  - 声・音声モデルの規約（AivisSpeech Engine と、使う声のモデルごと）は各自で確かめてください
- 曲: Mixkit の Stock Music Free License の曲を `vk music-fetch` で取得します（`make-video/references/music.md`）。テレビ・ラジオなどには使えない等の制限があります。使う前に Mixkit の規約を見直してください
- 効果音: make-anime は効果音をコードで合成します。make-video と一部の make-anime の道具は、HyperFrames プラグインに同梱の効果音を読みます（このリポジトリには入っていません）
- フォント: 日本語の字幕・ロゴに使うフォント（Noto Sans JP など OFL のもの）は、公式の配布元から各自で取得してください。このリポジトリには同梱していません

最初に `~/.claude/skills/make-video/scripts/vk doctor` を実行すると、足りないものが分かります。

## 入っていないもの

- 書き出した動画・音・画像・キャッシュ
- 手本作品の写し（動画・コマ一覧・プロンプトの原文）
- `make-anime/references/examples/otodoke-2026-11/` は、実際に作ったときの文書（BIBLE・PLAN・指示文）の写しです。中のパスは作者の手元のもので、参照先のファイルは同梱していません。形と粒度の手本として読んでください
- `make-anime/kit/` の `shots/`・`lib/sets/`・`tools/bg_*.py` などは、Otodoke の冒頭アニメの例です。素材（実画面・ロゴ・フォント）を読むショットは、そのままでは描けません

## クレジット

- **The Moss Keeper**（chetaslua）— make-anime は、このアニメのやり方と品質基準を参考にしました。プロンプトの原文やコードは含めていません。
  - https://x.com/chetaslua/status/2117169796290916732
  - https://github.com/ChetasLua/moss-keeper
- **HyperFrames**（HeyGen, Apache-2.0）— make-video はこれを下敷きにしています。https://github.com/heygen-com/hyperframes 。このリポジトリは HyperFrames のコードを含まず、各自が入れたプラグインの CLI を呼び出すだけです（HyperFrames のライセンスと NOTICE は HyperFrames 側に従います）。
- 声: AivisSpeech Engine（各自で導入）。曲: Mixkit（各自で取得）。

## ライセンス

MIT License（リポジトリ直下の `LICENSE`）。このリポジトリのコードと文書が対象です。上に挙げた外部の道具・素材は含まれず、それぞれのライセンスと規約に従います。

---

## English

Two Claude Code skills for making videos, written during Built with Claude: Japan 2026 (November 2026) while making the videos for the hackathon entry Otodoke.

- **make-anime** — a short hand-drawn-style 2D anime (characters act out a story; no voices; music and sound effects). Every frame and every sound effect is drawn or synthesized by Python code. The main agent directs; subagents each own a part (character, backgrounds, sound, edit) and the main agent reviews stills and sends focused fixes. Includes a reusable code kit.
- **make-video** — promo, demo and vertical ad videos with Japanese narration (local AivisSpeech Engine), license-checked music (Mixkit), automatic sound-effect placement and post-render checks, built on top of HyperFrames.

**Install**: copy or symlink `skills/make-anime/` and `skills/make-video/` into `~/.claude/skills/`. Projects go to `~/videos/<slug>/` (override with `MAKE_ANIME_VIDEOS_DIR` / `VK_VIDEOS_DIR`). Run `vk doctor` first.

**Requirements (install them yourself, and check each tool's and asset's license/terms yourself)**: macOS, Claude Code, ffmpeg, Python 3.12 with numpy/scipy/pillow/opencv-python-headless (make-anime), Node.js + the HyperFrames plugin and AivisSpeech Engine (make-video). No music, voice models, sound-effect files or fonts are bundled.

**Credits**: make-anime follows the method and quality bar of *The Moss Keeper* by chetaslua (https://x.com/chetaslua/status/2117169796290916732, https://github.com/ChetasLua/moss-keeper). The original prompt text and code are not included. make-video builds on HyperFrames by HeyGen (Apache-2.0, https://github.com/heygen-com/hyperframes); no HyperFrames code is included — the skill calls the CLI of the plugin you install.

**License**: MIT (see `LICENSE` at the repository root) for the code and docs in this repository. External tools and assets are not included and keep their own licenses.
