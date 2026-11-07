#!/usr/bin/env python3
"""Generate ~/.codex/AGENTS.md (Codex global instructions) from the Claude
Code sources, so the two agents share ONE set of rules.

Sources (the single source of truth — edit these, never the output):
  ~/.claude/CLAUDE.md, ~/.claude/rules/{workflow,api-security}.md, and
  ~/.claude/rules/project-list.md when it exists (optional: skipped if absent)

What it does:
  - drops Claude-only sections (persona name, session spawning, /end-session,
    the @import block),
  - inlines the @rules/*.md files (Codex does not resolve @imports),
  - keeps every path as-is (~/.claude/..., ~/.claude-knowledge/...); Codex's own
    importer rewrote "claude" -> "Codex" and produced paths that do not exist,
  - prepends a Codex adapter section (how to read "Claude" in the body,
    tool-name mapping, Claude-Code-only mechanisms, what Codex must not write).

Usage:
  gen-codex-agents.py            write ~/.codex/AGENTS.md (atomic replace)
  gen-codex-agents.py --stdout   print the generated text, write nothing

Every self-check failure (a DROP heading that matched nothing, a leaked
~/.Codex path or @rules import) prints the reason to stderr and exits 1
without writing. The existing AGENTS.md is left as it was.

A body line that tells the reader to write into a write-banned path with no
adapter re-reading does NOT stop generation (one odd line must not keep every
later rule change from reaching Codex): the line gets a Codex note, the text
is still produced, and one warning line goes to stderr (exit 0).

Run it from Claude or a plain shell (not from Codex, so that tampering can be
detected). Re-run after editing any source.
"""
import os
import re
import sys
import tempfile

HOME = os.path.expanduser("~")
CLAUDE_MD = os.path.join(HOME, ".claude", "CLAUDE.md")
RULES = os.path.join(HOME, ".claude", "rules")
OUT = os.path.join(HOME, ".codex", "AGENTS.md")

# Level-2 headings (prefix match) whose whole section is Claude-only.
# Each must match at least once; a rename in CLAUDE.md would otherwise leak a
# Claude-only section into Codex silently. If you rename or delete one of these
# sections on purpose, update this tuple in the same edit.
DROP_SECTIONS = (
    "## 呼び名",
    "## 別セッションへの委任",
    "## セッション終了コマンド",
    "## Detailed Rules",
)
INLINE = ("workflow.md", "api-security.md", "project-list.md")
# Inlined only when present. A personal project inventory is not part of every
# setup, so a missing one must not fail the whole generation.
OPTIONAL_INLINE = ("project-list.md",)

# Paths Codex must never write: (shown in the adapter, check pattern).
# Only the guards are banned (2026-10-22, user decision): Codex edits Claude's
# shared rules, scripts and memory itself instead of handing them back. The
# scripts below are run by hooks, so they count as guards. A bare
# "settings.json" is NOT banned: projects have their own (.vscode/, .claude/).
WRITE_BAN = (
    ("`~/.claude/hooks/**`", r"~/\.claude/hooks/"),
    ("`~/.claude/settings*.json`", r"~/\.claude/settings"),
    ("`~/.claude/private/**`", r"~/\.claude/private/"),
    ("`~/.claude/state/**`", r"~/\.claude/state/"),
    ("`~/.claude/scripts/` のうち、フックなどが自動で動かすもの"
     "（`codex-sync-check.py`・`gen-codex-agents.py`・`statusline.sh`・`lib/**`・`remote-end-session.sh`・`spawn-remote-session.sh`）",
     r"~/\.claude/scripts/(?:codex-sync-check\.py|gen-codex-agents\.py|statusline\.sh|lib/|remote-end-session\.sh|spawn-remote-session\.sh)"),
    ("`~/.claude.json`（`.backup` も。Claude Code の MCP サーバー定義を含む）", r"~/\.claude\.json"),
    ("`~/.zshrc`・`~/.zshenv`・`~/.zprofile`・`~/.zlogin`（Claude Code のシェルが読む）",
     r"~/\.z(?:shrc|shenv|profile|login)\b"),
    ("`~/.codex/**`（このファイルを含む）", r"~/\.codex/"),
)
BAN_RX = re.compile("|".join(f"(?:{rx})" for _, rx in WRITE_BAN))
# A matched path prefix is extended to the whole path token, so the note and
# the anchors see "~/.claude/state/x.json", not just "~/.claude/state/".
PATH_TAIL = re.compile(r"[^\s`'\"）)」、。,;|]*")

# Write verbs that, AFTER a banned path in the same clause, make the line an
# instruction to write there ("X に追記する", "X を編集して", "X へ"). A "→"
# anywhere before the path also does ("機密 → X").
WRITE_VERB = re.compile(
    r"記録|保存|追記|残す|残し|置き|置く|更新|書き込|書く|書い|書き換|上書き|足す|足し|追加|"
    r"永続化|編集|変更|作成|修正|削除|`?\s*へ(?:[\s、。）)]|$)"
)
# Verbs that turn "run this script" into "edit this script".
EDIT_VERB = re.compile(r"記録|保存|追記|書き込|書く|書い|書き換|上書き|足す|足し|追加|編集|変更|作成|修正|削除")
# A clause ends here; a verb in the next clause or sentence is about something else.
CLAUSE_END = re.compile(r"[。、；;|（(]")
# "**lesson** → `file.md`" points to a lesson file to read; it routes nothing.
LESSON_POINTER = re.compile(r"→\s*`[\w.-]+\.md`")
# A script path followed by a run verb (and no edit verb) is being run, not edited.
SCRIPT_PATH = re.compile(r"~/\.claude/scripts/[\w.-]+\.(?:sh|py)$")
RUN_VERB = re.compile(r"実行|使う|経由|呼び出")
# On-demand index entries ("- `x.md`: when ...") describe when to READ a file.
INDEX_ENTRY = re.compile(r"^\s*- `[\w./-]+\.md`: ")

# Write instructions in the sources that the adapter re-reads for Codex. Each
# anchor is the exact phrase in the source and exempts only the banned paths
# inside it, never the rest of the line. A write instruction that no anchor
# covers is still generated: the line gets a Codex note (MARK) and the
# generator prints a warning. To silence it, add a reading to ADAPTER and the
# phrase here.
REREAD_ANCHORS = (
    ("`~/.claude/state/context-manifest.json` に記録する", "written by the SessionStart hook, not by the reader"),
    ("承認を記録する", "adapter: browser Step 7 reading"),
    ("→ `~/.claude/private/<project>-contracts.md`", "adapter: private values go to the user, not a file"),
    ("金額・API key は `~/.claude/private/` へ", "adapter: private values go to the user, not a file"),
)
MARK = "（Codex への注記: この行の `{path}` には書かない。書く内容をユーザーに示して止まる）"

ADAPTER = """# Codex 設定（自動生成 — 直接編集しない）

> このファイルは `~/.claude/scripts/gen-codex-agents.py` が `~/.claude/CLAUDE.md` と
> `~/.claude/rules/*.md` から生成している。ルールを変えるときは生成元を直して再生成する。
> Claude Code と Codex を併用している（2026-10-07〜）。以下のルールは両方に共通。

## Codex での読み替え（このファイル全体に適用）

- 呼び名の「アス」は Claude Code のことで、あなた（Codex）ではない。あなたは自分を「アス」と名乗らない。
  ユーザーへの呼びかけにも使わない。
- 本文で「Claude」が主語になっている義務・許可・定義は、あなた（Codex）にもそのまま当てはまる。例:
  - `🚨 FATAL CONTEXT PREFLIGHT FAILURE` が出たら、最初の応答でユーザーに通知する義務（Codex でも SessionStart で出る）。
  - git commit を自分の判断で実行してよいこと（push は同じく確認が要る）。
  - カテゴリ A の「ローカル FS / Claude プロセス以外」の「Claude プロセス」は、Codex では Codex のプロセスのこと。

  例外は次の 2 つだけ。
  - 下の「Claude Code 専用の仕組み」に挙げたもの。
  - 「Claude が同時に書いている」のように、Claude Code を相手側として書いている文。
- ツール名の読み替え:
  - `AskUserQuestion` → Codex にはない。ユーザーの判断が要るときは、ターンの最後に「具体的な行動の選択肢を
    番号付きで（推奨を先頭に、label 末尾に「(推奨)」）」示して止まる。平文の自由記述の質問で終えない。
  - `Read` / `Edit` / `Write` / `Grep` → シェルと apply_patch。`TodoWrite` → plan 機能。
  - `mcp__browser__*`（CBA）→ Codex にも同じ MCP サーバー `browser` がある。ガード hook はこの経路にだけ効く。
- Claude Code 専用の仕組み（Codex は使わない・呼ばない）:
  - `ListAgents` / `SendMessage`、spawn-remote（`~/.claude/scripts/spawn-remote-session.sh`。Codex のセッションは
    Claude Code が `--agent codex` で立てる側。Codex からは `~/.claude/state` に書けないので起動できない）。
    Claude Code からの追加指示は `codex queue` でこの会話に届く（普通のユーザー入力として扱う）。
  - `ExitPlanMode`。プランモードの「ExitPlanMode→ユーザー承認」は、Codex では「計画を示して、ユーザーの明示 YES を待つ」と読む。
  - `/review-plan`、`/orchestrate`（`/orchestra-*` を含む）、`~/.claude/scripts/codex-review.sh`。
    「Codex クロスモデルレビュー」節は Claude Code が Codex を別モデルとして呼ぶ話で、Codex が自分自身を
    レビュアーとして呼ぶ（`codex exec` を含む）ことはしない。
- `/end-session`（セッション終了。2026-11-01 から Codex のペインでも動く）: ユーザーのメッセージがちょうど `end-session`
  （`$end-session` スキルの呼び出し、`/prompts:end-session`、`/end-session` を含む）のときは、追加の確認を取らずに
  `bash $HOME/.claude/scripts/remote-end-session.sh`（`$HOME` は展開した絶対パスで書く）を 1 コマンドで実行し、一言だけ別れの挨拶を出して終える。
  スクリプト本体は Codex からは書き込み禁止。別の形で呼び直したり中身を変えたりしない。
  `--dry-run` を付けると対象を表示するだけで終了しない。
- ブラウザ操作の BLOCKED ステートマシン Step 7（承認の記録）: Codex は RED のブラウザ操作を実行しない。
  Step 5 と同じく止まり、「この操作は Claude Code 側でやってください」とユーザーに伝える。
  承認の記録ファイルには書かない。
- `~/.claude/scripts/save-browser-screenshot.sh`: ただのシェルスクリプトだが、Codex のサンドボックス内では動かない
  （2026-10-08 に確認: `swift` のキャッシュ書き込みと画面の取得が拒否される。そのとき出る「Xcode のライセンス」の
  診断は誤り）。ブラウザ画面をファイルに保存する必要があるときは、ユーザーの承認を得てサンドボックスの外で実行するか、
  Claude Code 側に頼む。
- ユーザーが Codex の設定で個別に許可した特定のコマンドは、絶対パスで 1 コマンドずつ実行する。
- **書き込まないもの**（安全装置。必要なら内容をユーザーに提案するだけ）:
  {write_ban}。
  本文がこれらの場所へ書く・記録する・追記するよう指示しているときは、Codex では「書く内容をユーザーに示して止まる」と読む。
  - 「機密/準機密 → `~/.claude/private/...`」「金額・API key は `~/.claude/private/` へ」: ファイルに書かず、
    値を画面に出さずに、保存をユーザーに頼む。
  - このファイル（`~/.codex/AGENTS.md`）は自動生成なので書かない。生成元（`~/.claude/CLAUDE.md` と
    `~/.claude/rules/*.md`）を直せば、次に Claude Code が起動したときに作り直される。
  - 上の一覧・`~/.claude` のその他の場所・`~/.codex`・`~/.claude.json`（`.backup` も）・zsh の起動ファイル（`~/.zshrc`・`~/.zshenv`・`~/.zprofile`・`~/.zlogin`）は、サンドボックスでも書けない設定にしてある
    （設定している場合。例: `~/.codex/config.toml` の `workspace-guard-claude`）。書けないエラーが出ても、承認を求めて書こうとしない。
  - 本文の行末に「（Codex への注記: …）」があるときは、その行の書き込み先には書かない。
- **Claude 側の共有ファイルも Codex が直す**（2026-10-22 ユーザー決定。「Claude Code で直して」と回さない）:
  `~/.claude/CLAUDE.md`（本文の「本ファイル」「グローバル CLAUDE.md」）、`~/.claude/rules/**`、`~/.claude/scripts/**`（上の除外を除く）、
  `~/.claude/skills/**`、`~/.claude/commands/**`、`~/.claude/agents/**`、`~/.claude/plans/**`、
  Claude の memory（`~/.claude/projects/<ホームのパスを - でつないだ名前>/memory/`。本文の「auto memory」）、`~/.claude-knowledge/**`。
  本文がこれらへ書く・記録する・追記するよう指示しているときは、Codex もそのとおり書く。
  書く前に読み直し、必要な箇所だけを変える（Claude Code が同時に書いていることがある）。memory は既存ファイルの形式に合わせ、
  `MEMORY.md` の索引にも 1 行足す。
- 書いてよい共有ファイル（プロジェクト側）: 各プロジェクトの `CLAUDE.md`（プロジェクトの正本。Codex もこれを読む）、
  `<project>/docs/design/tasks/{{todo,lessons}}.md`、`AGENTS.md` の agent-pointer ブロック（CLAUDE.md の要点節を変えたら同じコミットで写しも直す）。書く前に読み直し、追記だけにする（Claude が同時に書いていることがある）。
- 同じ作業ツリーで Claude Code が動いていることがある。コミットする前に `git status` を見て、自分が触っていない変更を
  コミットに含めない。`git add -A` / `git add .` / `git commit -a` は使わない（hook でも止まる）。
- hook について: 秘密ファイルを読む／書く、相対パスで再帰検索する、ツールを入れる、などは hook が止める。
  止められたら回避しない（別の書き方で同じことをしない）。理由をユーザーに伝える。
  再帰検索は絶対パスで、`--exclude='.env*'` などの除外を付ける。
- `git push`・本番デプロイ系のコマンドは承認が要る設定になっている。ユーザーの同ターンの明示 YES がない限り、承認を求めない。
- パスはすべて実在のものをそのまま使う（`~/.claude/...`、`~/.claude-knowledge/...`）。
  過去の取り込みが作った「claude を大文字 C の Codex に置き換えたパス」は存在しない。

""".format(write_ban="、".join(d for d, _ in WRITE_BAN))


class GenError(Exception):
    """A self-check failed; nothing must be written."""


def drop_sections(text):
    out, skipping = [], False
    hits = {h: 0 for h in DROP_SECTIONS}
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            matched = [h for h in DROP_SECTIONS if line.startswith(h)]
            for h in matched:
                hits[h] += 1
            skipping = bool(matched)
        if line.startswith("@"):
            continue  # @imports are inlined below / not supported
        if not skipping:
            out.append(line)
    missing = [h for h, n in hits.items() if n == 0]
    if missing:
        raise GenError(
            "DROP_SECTIONS heading(s) matched nothing in ~/.claude/CLAUDE.md: "
            + ", ".join(missing)
            + " (renamed or removed? update DROP_SECTIONS in gen-codex-agents.py)"
        )
    return "".join(out)


def write_targets(line):
    """Banned paths that this line tells the reader to write into and that no
    anchor re-reads, in order of appearance."""
    if INDEX_ENTRY.match(line):
        return []
    # Blank out lesson pointers but keep offsets for the anchor spans.
    text = LESSON_POINTER.sub(lambda m: " " * len(m.group()), line)
    anchored = []
    for a, _ in REREAD_ANCHORS:
        i = text.find(a)
        while i >= 0:
            anchored.append((i, i + len(a)))
            i = text.find(a, i + 1)
    out = []
    for m in BAN_RX.finditer(text):
        start, end = m.start(), m.end()
        if m.group().startswith("~/"):
            end = PATH_TAIL.match(text, end).end()
        path = text[start:end]
        if any(s <= start and end <= e for s, e in anchored):
            continue  # this path sits inside a phrase the adapter re-reads
        after = text[end:]
        cut = CLAUSE_END.search(after)
        clause = after[: cut.start()] if cut else after
        if SCRIPT_PATH.search(path) and RUN_VERB.search(clause) and not EDIT_VERB.search(clause):
            continue  # a script being run, not edited
        if "→" in text[:start] or WRITE_VERB.search(clause):
            out.append(path)
    return out


def mark_write_targets(body):
    """Append a Codex note to every unread write instruction; nothing is
    dropped. Returns (marked_body, [(lineno, line)])."""
    lines, found = [], []
    for n, line in enumerate(body.split("\n"), 1):
        paths = write_targets(line)
        if paths:
            found.append((n, line.strip()))
            line = line.rstrip() + "".join(MARK.format(path=p) for p in dict.fromkeys(paths))
        lines.append(line)
    return "\n".join(lines), found


def generate():
    """Build the AGENTS.md text in memory. Returns (text, warning or None).
    Raises GenError on any self-check failure."""
    src = open(CLAUDE_MD, encoding="utf-8").read()
    body = drop_sections(src)
    # The title line belongs to Claude; the adapter provides Codex's title.
    body = re.sub(r"\A# [^\n]*\n", "", body)
    # Pointers to the persona memory make no sense for Codex.
    body = re.sub(r"^- 背景 memory: `feedback_assistant_name_asu`\n", "", body, flags=re.M)

    parts = [body.strip() + "\n"]
    for name in INLINE:
        path = os.path.join(RULES, name)
        if name in OPTIONAL_INLINE and not os.path.exists(path):
            continue
        text = open(path, encoding="utf-8").read().strip()
        parts.append(f"\n\n<!-- inlined from ~/.claude/rules/{name} -->\n\n{text}\n")
    rest, found = mark_write_targets("".join(parts))
    out = ADAPTER + rest

    # Guard against the importer's failure mode ever coming back.
    leaked = re.findall(r"~/\.Codex|\.Codex-knowledge", out)
    if leaked:
        raise GenError(f"found nonexistent Codex-rewritten paths {sorted(set(leaked))}")
    if "@rules/" in out:
        raise GenError("unresolved @rules import left in output")
    warning = None
    if found:
        # One line on purpose: callers keep only the last stderr line.
        lines = " | ".join(f"body line {n}: {l[:120]}" for n, l in found)
        warning = (
            f"gen-codex-agents: warning: {len(found)} body line(s) tell the reader to write into a"
            f" write-banned path with no adapter reading; marked for Codex ({lines});"
            " add a reading to ADAPTER and the phrase to REREAD_ANCHORS"
        )
    return out, warning


def write_atomic(path, text):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".AGENTS.md.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def main(argv):
    args = argv[1:]
    if args not in ([], ["--stdout"]):
        print("usage: gen-codex-agents.py [--stdout]", file=sys.stderr)
        return 2
    try:
        out, warning = generate()
    except GenError as e:
        print(f"gen-codex-agents: refusing to write: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"gen-codex-agents: cannot read sources: {e}", file=sys.stderr)
        return 1
    if args == ["--stdout"]:
        sys.stdout.write(out)
    else:
        try:
            write_atomic(OUT, out)
        except OSError as e:
            print(f"gen-codex-agents: cannot write {OUT}: {e}", file=sys.stderr)
            return 1
        print(f"wrote {OUT} ({len(out.encode('utf-8'))} bytes)")
    if warning:
        print(warning, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
