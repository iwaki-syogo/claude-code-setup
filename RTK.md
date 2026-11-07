# RTK

単純コマンドは hook が透過で書き換えるので rtk を意識しなくてよい。**複合コマンド（pipe / `&&` / `$()`）は後段・内側が rewrite されない**ので、そのときだけ `~/.claude-knowledge/rules/rtk-bash-compound-patterns.md` を Read して各セグメントに `rtk` を明示する。

## 入れ方

RTK（Rust Token Killer）は第三者のツールで、この設定一式には含まれていない。使うときは公式の案内に従って入れる。

- 公式サイト: https://www.rtk-ai.app/
- リポジトリ: https://github.com/rtk-ai/rtk
- 入れたあと `rtk init --global` で Claude Code の hook を登録する（公式サイトの案内）
- 入れていなければ、このファイルは読み飛ばしてよい
