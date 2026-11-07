iTerm2 の今のウィンドウに新しいペインで Claude Code セッションを立ち上げ、**指示を渡して実際に手が動き出すまで**面倒を見る。

起動先は **メインの枠**（目印 `user.asuGridSlot` 付きのペインをいちばん多く持つ iTerm2 ウィンドウ）。前面がどのウィンドウでも、そこの空きマス（目印付き・ログインシェルだけが動いているペイン）に左上から順に入る（基本は 4×2 の 8 分割・ウィンドウを増やさない）。目印の無いペイン（手で開いた端末）には絶対に入れない。空きが無ければメインの枠のウィンドウに 4×2 の新タブ。マス選びはロックで直列化されるので、同時に起動しても同じマスを取らない。終わったセッションのペインは閉じずに空きマスへ戻り、「再開: claude --resume <ID>」が 1 行残る。共通処理は `~/.claude/scripts/lib/iterm-grid.sh`。空の枠だけ先に作りたいときは `spawn-remote-session.sh --new-grid`。

**iTerm2 が落ちたとき**: `bash ~/.claude/scripts/iterm-grid-restore.sh`（`--dry-run` で一覧だけ）。iTerm2 で動いていたセッションは SessionStart フック `iterm-grid-register.sh` と起動・移動スクリプトが `~/.claude/state/grid-registry.json` に記録し、意図した終了（`--close` / `/end-session` / `/exit` / `/clear`）で消す。記録に残っていて生きていないものを枠に開き直す。
**枠の外のセッションを枠へ移す**: `bash ~/.claude/scripts/iterm-move-to-grid.sh [--wait-idle] /dev/ttysNNN`（会話は残る・一度終了して開き直す。質問待ちのセッションは移さない）

`$ARGUMENTS` は **依頼内容**（何をやらせたいか）。空でも可（その場合はただ立ち上げるだけ）。

## Codex に任せるとき

「Codex で」と言われたら、同じスクリプトに **`--agent codex`** を付ける。手順はこの先と同じで、違いは次だけ:

- `--remote-control` 系は効かない（Codex にセッション単位の Remote Control は無い）。`--name` は登録簿の表示名にだけ使われる。
- 出力の `codex_session_id=` が Codex の thread id（uuid）。起動直後は `pending` のことがあり、`--peek` で動き出したあと
  `bash ~/.claude/scripts/spawn-remote-session.sh --resolve <registry_key>` で引き直す（`registry_key=` は同じ出力にある）。
- `--dir` が `~/.codex/config.toml` の trust 一覧に無いと warning が出て、TUI は信頼確認から始まる。**Enter を押さず**内容をユーザーに見せる。
  未信頼のフォルダは、起動する前にユーザーに信頼してもらう（ユーザーがそのフォルダで一度 Codex を開いて信頼を選ぶ）。エージェントは信頼確認を自分で越えようとしない（Claude と同じ）。
- 「動き出した」の確認は `--peek` で返事が始まったこと。
- 追加指示は `SendMessage` では届かない。`codex queue --thread <uuid> --message '<指示>'`（uuid を使う。名前は衝突しうる）。
  送ったら `--peek` で反映を見る。
- 閉じるのは同じ `--close <session_id>`（SIGTERM → 自分で終わるのを待つ → 空きマス）。Codex のペインで `/end-session` に当たるのは、
  文字で **`end-session`** と送ること。スラッシュ付きの `/end-session` は TUI が「Unrecognized command」で弾いてモデルに届かない。
- iTerm の Codex TUI は、Codex Desktop アプリの Remote Control（スマホの一覧）には出ない。報告に「スマホから続きを触れる」は書かない。
  共有デーモンに `codex app-server daemon enable-remote-control` をしない（Remote Control の環境は installation_id ごとに 1 つで、
  Desktop アプリと取り合って 409 "Remote app server already online" のループになり、Desktop の接続を奪う）。
- 起動時に「Background server has incompatible feature settings」が出たら、再起動の選択肢を選ぶ。安全確認ではない画面なので、何を押すかをユーザーに見せてから `--enter` で進め、何を押したかを報告する。
  「Run without daemon」で立てたものには `codex queue` も届かない。
- SIGTERM で止めた Codex は端末を元に戻さないことがある（マウス追跡が ON のまま残り、シェルに `35;58;3M…` が流れ込む）。
  起動・復元スクリプトは Codex の終了直後にマウス・フォーカス・alt screen を OFF にする制御列を端末へ書く。
  それでも残ったら、そのマスで `printf '\033[?1003l\033[?1006l'` を打つか iTerm2 のバナーで Yes。
- Codex のセッションからは spawn できない。立てるのは常に Claude 側。

---

## Execution

### 1. 対象を決める

- 依頼内容から対象プロジェクトを自分のプロジェクト一覧（例: `~/.claude/rules/project-list.md`）の呼称で照合し、`--dir` を決める。プロジェクトが特定できない依頼はホーム（`--dir` 省略）で立てる
- 呼称が複数に当てはまる／判別できないときは、起動前に AskUserQuestion で確定させる
- `--name` はプロジェクトの呼称（例: `my-app`）。同名が既に走っていたら末尾に `-2` 等を足す

### 2. 既存セッションを確認する

`ListAgents` を見て、同じプロジェクトの **idle** なセッションがあれば、AskUserQuestion で
「そこに `SendMessage` で投げる」か「新規を立てる」かをユーザーに聞く。busy なら新規を立てる。

### 3. 指示書を書いて起動する

依頼が一文で足りるなら `--prompt`、文脈の引き継ぎが要るなら指示書を書いて `--prompt-file` で渡す。
指示書には最低限これを書く: 対象ディレクトリ / 背景と決定事項 / やること / 完了条件 / やってはいけないこと。

```bash
bash ~/.claude/scripts/spawn-remote-session.sh \
  --name "<セッション名>" \
  --dir "<作業ディレクトリ>" \
  --prompt-file "<指示書のパス>"
```

stdout の `session_id=`（iTerm2 のセッション ID）を次のステップで使う。`placement=` は `tab<T>-slot<N>`（メインの枠のウィンドウの T 番目のタブの N マス目）か `new-grid-tab-slot1` / `new-grid-window-slot1`。`claude_session_id=` は Claude の会話 ID（`--resume` に使える）。

### 4. 手が動き出すまで見届ける（ここまでが仕事）

```bash
bash ~/.claude/scripts/spawn-remote-session.sh --peek <session_id>
```

- 信頼確認（このフォルダを信頼するか）と MCP サーバーの有効化確認（`2 new MCP servers found` など）は、本体の安全確認なので自分で越えようとしない。
  **Enter を押さず**、画面の内容をユーザーに見せる。未信頼のフォルダは、起動する前にユーザーに信頼してもらう
  （ユーザーがそのフォルダで一度 Claude Code を開いて信頼を選ぶ。MCP の有効化も同じくユーザーが選ぶ）
- `--enter <session_id>`（Enter を 1 回だけ送る）で進めてよいのは、本体の安全確認ではない画面だけ。画面の内容と、Enter を押すと何が選ばれるかをユーザーに見せてから送り、**何を押したかは必ずユーザーに報告する**
- 危険操作の許可プロンプト（削除・push・課金 等）は **押さない**。
  内容をそのままユーザーに見せて指示を仰ぐ
- `--peek` で実際に応答が始まったことを確認してから完了報告する。
  数十秒待っても画面が変わらないときは「登録が遅い」ではなく「止まっている」と疑う

### 5. 用が済んだセッションを閉じる

```bash
bash ~/.claude/scripts/spawn-remote-session.sh --close <session_id>
```

claude に SIGHUP を送って**自分で終了するのを待ってから**、ペインを空きマスに戻す（ペインもウィンドウも閉じない）。

- **SIGKILL で落としてはいけない**。Remote Control の登録解除が間に合わず、claude.ai のセッション一覧に **offline のまま残る**。残った登録を消す手段は claude.ai / Claude アプリからの削除だけで、CLI には無い
- 時間内に終わらないときは `--close` が失敗して止まる。ターン処理中か許可プロンプト待ちなので `--peek` で中身を見る。`--force` は上記の代償を承知した上でのみ
- `/end-session`（`remote-end-session.sh`）は**自分が走っている tty しか対象にできない**ので、別セッションを閉じる用途には使えない

### 6. 報告する

セッション名・作業ディレクトリ・`session_id`・どこに開いたか（`placement`）・指示書のパスを伝える。
Remote Control が有効なのでスマホからも続きを触れること、
このセッションから `SendMessage` で追加指示を送れることを添える。

---

## 注意

- 許可モードのフラグは付けない（既定のまま）。`--dangerously-skip-permissions` は使わない
- 閉じるのは `--close`。`kill -9` を自分で打たない
- `--name` は `--remote-control` と `--name` の両方に渡される。`ListAgents` / `SendMessage` が使うのは
  `--name` の方で、`--remote-control=<名前>` だけでは名前で呼べない
- AppleScript の実行が `failed (exit=N)` で失敗するときは、システム設定 > プライバシーとセキュリティ > オートメーション で
  iTerm2 への制御を親プロセスに許可するよう案内する
- 起動したセッションへの追加の指示は `SendMessage` で送る（Codex のセッションは上の `codex queue`）
