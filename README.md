# claude-code-setup

Built with Claude: Japan 2026 の提出作品 [Otodoke](https://github.com/iwaki-syogo/otodoke) を作るときに使った、Claude Code の設定一式です（スキル・コマンド・サブエージェント・フック・CLAUDE.md）。

The Claude Code setup (skills, commands, subagents, hooks, CLAUDE.md) used to build [Otodoke](https://github.com/iwaki-syogo/otodoke). Most text is in Japanese.

## 中身

| フォルダ | 置き場所の目安 | 中身 |
|---|---|---|
| `CLAUDE.md`・`RTK.md`・`rules/` | `~/.claude/` | 全プロジェクト共通の指示（危険操作の分類、ブロック時の判断手順、実装をサブエージェントに任せる、質問は AskUserQuestion で 等） |
| `skills/` | `~/.claude/skills/` | make-anime（コードで描く手描き風アニメ）・make-video（ナレーション付きの紹介動画）・video・review-plan・rca・app-distribution・create-webapp。動画スキルの準備は `skills/README-video-skills.md` |
| `commands/` | `~/.claude/commands/` | `/orchestrate`（PM→実装→レビュー→QA をサブエージェントで回す）と `orchestra-*`・`/review-plan`・`/spawn-remote`・`/end-session` |
| `docs/orchestrate/` | `~/.claude/docs/orchestrate/` | `/orchestrate` のスマホ実機確認とマージの手順書 |
| `agents/` | `~/.claude/agents/` | coder・reviewer・qa・security-auditor などのサブエージェント定義 |
| `hooks/`・`scripts/`・`settings.example.json` | `~/.claude/` | 秘密ファイルの保護、env を含む再帰検索の停止、メインのコード編集の停止、日本語での返答の強制、インストール前の監査 などのフックと、その配線例 |

## 使うときの注意

- 作者の環境（macOS・iTerm2・Codex との併用）に合わせて書いています。そのまま入れずに、必要なものを選んで自分の環境に合わせてください
- `settings.example.json` は見本です。今の `~/.claude/settings.json` に上書きせず、必要な配線だけを足してください
- フックは事故を防ぐ柵で、セキュリティの境界ではありません。承認の記録はエージェント自身も書けるので、同じターンでユーザーが YES を出すことを前提にしています
- `hooks/notify-telegram.sh` は `settings.example.json` に配線していない見本です。使う前にファイル先頭の注意を読んでください
- `hooks/tests/` と `scripts/tests/` のテストの一部は、入れた後の `~/.claude/hooks/` などの版を対象にし、実際の `~/.claude/state/` などに書き込みます。リポジトリの中だけでは完結しないので、中身を読んでから実行してください
- Codex と組み合わせるフック・スクリプト（`iterm-grid-*-codex.sh`・`codex-*`）は、Codex 側の用意（`~/.codex/hooks/` のフック呼び出しの仕組みや `~/.codex/config.toml` などの設定）が別に要ります。このリポジトリには含めていません。`scripts/codex-review.sh` で止めたい MCP があれば `CODEX_REVIEW_DISABLED_MCP` に名前を入れます
- CLAUDE.md・rules・スキルの中の `~/.claude-knowledge/rules/*.md` や memory の名前（`feedback_…`・`lesson_…`）への参照は、作者の手元のファイルを指しています。それらはこのリポジトリに含めていません
- 文中の「アス」は Claude Code、「ロン」は Codex の呼び名です
- 秘密・個人情報・業務に関わる部分は取り除いてあります。例に出てくるアプリ名やパスは置き換えたものです

## ライセンス

MIT（`LICENSE`）。作者が書いた部分が対象です。下敷きにしたツール（HyperFrames など）と素材（曲・声・フォント）は含まず、それぞれの規約に従います。
