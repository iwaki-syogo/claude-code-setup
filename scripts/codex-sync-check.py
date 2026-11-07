#!/usr/bin/env python3
"""Keep Codex in step with the Claude Code setup as projects/skills/rules grow.

Runs at Claude Code SessionStart (matcher "startup") and by hand. Silent when
everything is in order; otherwise prints a short report that lands in the
session context.

Fixes automatically (mechanical, reversible):
  1. ~/.codex/AGENTS.md is regenerated (gen-codex-agents.py --stdout) and
     written only when its content differs. A file without the generated
     header is backed up to AGENTS.md.bak-<timestamp> first. A generated file
     changed by someone else (its hash is not one this check recorded in
     ~/.codex/.AGENTS.md.sha256) is copied to AGENTS.md.bak-last and reported
     before it is restored; a regen caused by a source edit stays silent.
  2. A skill added under ~/.claude/skills gets a link in ~/.agents/skills
     (Codex's user skill dir) when its SKILL.md (or, for a category dir, every
     nested */SKILL.md) has name/description frontmatter. Existing entries
     there are never touched; EXCLUDED_SKILLS are never linked.

Reports only (needs a person or an LLM summary):
  3. Project CLAUDE.md over 32 KiB (bytes) without the agent head section in
     its first 32 KiB — Codex silently truncates project instructions there.
  4. Project AGENTS.md that hides CLAUDE.md from Codex (Codex reads AGENTS.md
     instead of CLAUDE.md when both exist) and has no pointer to it.
  5. Guard hooks wired in Claude's settings.json that Codex does not run, or
     that Codex runs for fewer tools (matcher drift); Codex hooks that run.sh
     will refuse (no manifest line, not in run.sh's allowlist); and guard
     scripts whose hash no longer matches ~/.codex/hooks/manifest.sha256.

Noise control: an item about the session's own project (hook stdin "cwd") and
an item that means a wired Codex guard blocks every call (run.sh on_fail=2) are
printed every time; everything else is printed when the set of findings
changed, or once a day (state: $HOOK_STATE_DIR or ~/.claude/state,
codex-sync-check.last). `--all` prints everything without touching that state.
CODEX_SYNC_NO_MARK=1 (for unattended launchers) prints as usual but records
nothing as told, so the day's first attended session still sees it.

Read-only towards project repos and ~/.claude/hooks. Never prints secrets.
"""
import datetime
import hashlib
import json
import os
import re
import select
import subprocess
import sys
import tempfile

HOME = os.path.expanduser("~")
CLAUDE = os.path.join(HOME, ".claude")
CODEX = os.path.join(HOME, ".codex")
# Root of your repos, laid out as <root>/<category>/<repo>. Override with CLAUDE_PROJECTS_DIR.
PROJECTS = os.environ.get("CLAUDE_PROJECTS_DIR") or os.path.join(HOME, "projects")
STATE_DIR = os.environ.get("HOOK_STATE_DIR") or os.path.join(CLAUDE, "state")
STATE_FILE = os.path.join(STATE_DIR, "codex-sync-check.last")
LIMIT = 32 * 1024
HEAD_MARK = "## エージェント共通の要点"
PTR_MARK = "<!-- BEGIN:agent-pointer -->"
GEN_HEADER_MARK = "自動生成"  # first line of a generated ~/.codex/AGENTS.md
# Hashes of AGENTS.md contents this check wrote or confirmed (newest last).
# Kept in ~/.codex, to detect tampering. Several entries so a
# concurrent session that read the previous version is not taken for an edit.
AGENTS_HASHES = os.path.join(CODEX, ".AGENTS.md.sha256")
AGENTS_HASHES_KEEP = 8
# Must stay below the SessionStart hook timeout in settings.json (15 s).
GEN_TIMEOUT = 10
# Claude hooks that are deliberately NOT run by Codex (Claude-session plumbing).
# main-agent-code-edit-guard relies on the subagent agent_id payload field that
# only Claude Code sends; screen-takeover-guard is not ported to Codex (its
# sandbox does not run GUI automation anyway).
CLAUDE_ONLY_HOOKS = {"ide-lock-cleanup", "iterm-grid-register", "session-end-close-terminal",
                     "notify-telegram", "codex-sync-check",
                     "main-agent-code-edit-guard", "screen-takeover-guard"}
# ~/.claude/skills entries Codex must not load (synced = claude.ai skills that
# assume Claude-only tools and duplicate other skills).
EXCLUDED_SKILLS = {"synced"}
# Claude tool names -> the Codex tool that does the same job, for comparing
# hook matchers. Tools not listed compare by their own name.
CLAUDE_TO_CODEX_TOOL = {"Read": "Bash", "Grep": "Bash", "Glob": "Bash", "LS": "Bash",
                        "Edit": "apply_patch", "Write": "apply_patch", "MultiEdit": "apply_patch",
                        "NotebookEdit": "apply_patch"}
# Claude tools Codex has no counterpart for: a Claude guard watching them is
# not a gap Codex's matcher could close.
CLAUDE_ONLY_TOOLS = {"WebFetch", "WebSearch", "Task", "Agent", "TodoWrite", "TodoRead", "AskUserQuestion",
                     "NotebookRead", "Skill", "SlashCommand", "ExitPlanMode", "EnterPlanMode",
                     "BashOutput", "KillShell", "KillBash", "ListMcpResourcesTool", "ReadMcpResourceTool"}
CLAUDE_ONLY_TOOL_PREFIXES = ("mcp__claude-in-chrome__", "mcp__claude_ai_")
TOOL_EVENTS = ("PreToolUse", "PostToolUse")

ALWAYS, PROJECT, GLOBAL, EVENT = "always", "project", "global", "event"


class Item:
    """One finding. kind decides when it is printed (see module doc)."""

    def __init__(self, kind, text, repo=None):
        self.kind, self.text, self.repo = kind, text, repo

    def __str__(self):
        return self.text


report = []


def add(kind, text, repo=None):
    report.append(Item(kind, text, repo))


def last_line(s):
    lines = [l for l in (s or "").strip().splitlines() if l.strip()]
    return lines[-1].strip()[:300] if lines else ""


def write_atomic(path, data, mode=0o644):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def regen_codex_agents():
    out = os.path.join(CODEX, "AGENTS.md")
    if not os.path.isdir(CODEX):
        return
    gen = os.path.join(CLAUDE, "scripts", "gen-codex-agents.py")
    timeout = float(os.environ.get("CODEX_SYNC_GEN_TIMEOUT") or GEN_TIMEOUT)
    try:
        r = subprocess.run([sys.executable, gen, "--stdout"], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        add(GLOBAL, f"Codex 用の全体指示書の再生成がタイムアウト（{timeout:g} 秒）: {gen} --stdout")
        return
    if r.returncode != 0:
        add(GLOBAL, f"Codex 用の全体指示書の再生成に失敗: {last_line(r.stderr) or last_line(r.stdout)}")
        return
    # rc 0 with a warning: the text was generated with a "Codex への注記" mark
    # (a line tells the reader to write into a write-banned path). Codex is
    # covered by the mark, but the anchor list needs a human to look.
    for l in (r.stderr or "").splitlines():
        if "gen-codex-agents: warning:" in l:
            add(GLOBAL, f"Codex 用の全体指示書に注記を付けた行がある（読み替えの追加が要る）: {l.strip()[:200]}")
    new = r.stdout
    # Never write something that is not a generated file (e.g. a generator
    # without --stdout that printed "wrote ..." and wrote the file itself).
    if GEN_HEADER_MARK not in new.split("\n", 1)[0]:
        add(GLOBAL, f"Codex 用の全体指示書を再生成できない: {gen} --stdout の出力が生成物でない"
                    f"（先頭行: {new.splitlines()[0][:80] if new.strip() else '空'}）")
        return
    try:
        old = open(out, encoding="utf-8").read()
    except FileNotFoundError:
        old = None
    except (OSError, UnicodeDecodeError):
        old = ""
    known = _recorded_hashes()
    if old == new:
        if _sha(new) not in known:
            _record_hash(known, new)
        return
    if old and GEN_HEADER_MARK in old.split("\n", 1)[0] and known and _sha(old) not in known:
        # A generated file changed by someone else: keep one copy, then restore.
        write_atomic(out + ".bak-last", old)
        add(EVENT, "~/.codex/AGENTS.md が生成器の外で書き換えられていた（手での編集、または gen-codex-agents.py の直接実行）"
                   "ので元に戻した。書き換え後の内容は ~/.codex/AGENTS.md.bak-last。残したい内容は ~/.claude/CLAUDE.md か rules に移す")
    elif old is not None and GEN_HEADER_MARK not in old.split("\n", 1)[0]:
        bak = f"{out}.bak-{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"
        data = open(out, "rb").read()
        try:
            with open(bak, "xb") as dst:
                dst.write(data)
        except FileExistsError:  # same second, e.g. a concurrent session
            bak = f"{bak}.{os.getpid()}"
            with open(bak, "xb") as dst:
                dst.write(data)
        add(EVENT, f"~/.codex/AGENTS.md が生成物でなかった（手で書かれた内容）ので {bak} に退避してから再生成した。"
                   "残したい内容は ~/.claude/CLAUDE.md か rules に移す")
    write_atomic(out, new)
    _record_hash(known, new)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _recorded_hashes():
    try:
        return [l.strip() for l in open(AGENTS_HASHES) if l.strip()]
    except OSError:
        return []


def _record_hash(known, text):
    h = _sha(text)
    keep = [k for k in known if k != h][-(AGENTS_HASHES_KEEP - 1):] + [h]
    try:
        write_atomic(AGENTS_HASHES, "\n".join(keep) + "\n")
    except OSError:
        pass  # without the record the next outside edit is restored unreported


def _frontmatter_problems(path):
    """[] when SKILL.md opens with '---' frontmatter carrying name and description."""
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError as e:
        return [f"読めない（{e.strerror}）"]
    if not lines or lines[0].strip() != "---":
        return ["frontmatter（--- で始まる name/description）が無い"]
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return ["frontmatter が閉じていない"]
    fm = lines[1:end]
    missing = []
    for key in ("name", "description"):
        for i, l in enumerate(fm):
            m = re.match(rf"{key}:(.*)$", l)
            if not m:
                continue
            val = m.group(1).strip()
            if val in ("", ">", "|", ">-", "|-", ">+", "|+"):
                # block scalar / value on following indented lines
                val = fm[i + 1].strip() if i + 1 < len(fm) and fm[i + 1][:1] in (" ", "\t") else ""
            if val.strip("\"'"):
                break
        else:
            missing.append(key)
    return [f"frontmatter に {'・'.join(missing)} が無い"] if missing else []


def skill_problems(p):
    """Problems that keep Codex from loading skill dir p. None = not a skill."""
    top = os.path.join(p, "SKILL.md")
    if os.path.isfile(top):
        return _frontmatter_problems(top)
    nested = []
    for root, dirs, files in os.walk(p):
        depth = os.path.relpath(root, p).count(os.sep) + 1 if root != p else 0
        if depth >= 2:
            dirs[:] = []
        if root != p and "SKILL.md" in files:
            nested.append(os.path.join(root, "SKILL.md"))
    if not nested:
        return None
    probs = []
    for f in sorted(nested):
        for pr in _frontmatter_problems(f):
            probs.append(f"{os.path.relpath(f, p)}: {pr}")
    return probs


def link_new_skills():
    src = os.path.join(CLAUDE, "skills")
    dst = os.path.join(HOME, ".agents", "skills")
    if not (os.path.isdir(src) and os.path.isdir(dst)):
        return
    added, bad = [], []
    for name in sorted(os.listdir(src)):
        p = os.path.join(src, name)
        if name.startswith(".") or name in EXCLUDED_SKILLS or os.path.islink(p) or not os.path.isdir(p):
            continue  # links in ~/.claude/skills point INTO ~/.agents/skills already
        q = os.path.join(dst, name)
        if os.path.lexists(q):
            continue
        probs = skill_problems(p)
        if probs is None:
            continue  # no SKILL.md anywhere: not a skill
        if probs:
            bad.append(f"{name}（{'; '.join(probs)}）")
            continue
        try:
            os.symlink(p, q)
        except FileExistsError:
            continue  # a concurrent session linked it first: same result
        added.append(name)
    if added:
        add(EVENT, "Codex に新しいスキルをリンクした: " + ", ".join(added))
    if bad:
        add(GLOBAL, "Codex が読めないのでリンクしなかったスキル（SKILL.md の先頭に name と description の frontmatter を足す）: "
                    + ", ".join(bad))


def project_dirs():
    if not os.path.isdir(PROJECTS):
        return []
    out = []
    for cat in sorted(os.listdir(PROJECTS)):
        c = os.path.join(PROJECTS, cat)
        if not os.path.isdir(c) or cat.startswith("."):
            continue
        for name in sorted(os.listdir(c)):
            d = os.path.join(c, name)
            if os.path.isdir(os.path.join(d, ".git")) or os.path.isfile(os.path.join(d, ".git")):
                out.append(d)
    return out


def check_projects():
    head = HEAD_MARK.encode("utf-8")
    for d in project_dirs():
        rel = os.path.relpath(d, PROJECTS)
        cm = os.path.join(d, "CLAUDE.md")
        am = os.path.join(d, "AGENTS.md")
        # Codex's 32 KiB cap is in bytes: judge on bytes, whatever the encoding.
        cbytes = open(cm, "rb").read() if os.path.isfile(cm) else b""
        if len(cbytes) > LIMIT and head not in cbytes[:LIMIT]:
            add(PROJECT, f"CLAUDE.md が 32KiB を超えていて先頭 32KiB に「エージェント共通の要点」が無い"
                         f"（Codex は先頭 32KiB しか読まない）: {rel}（{len(cbytes) // 1024}KB）", d)
        if os.path.isfile(am) and cbytes:
            if os.path.realpath(cm) == os.path.realpath(am):
                continue  # one is a symlink to the other: Codex reads the same text
            ctext = cbytes.decode("utf-8", errors="ignore")
            atext = open(am, encoding="utf-8", errors="ignore").read()
            # CLAUDE.md that is only "@AGENTS.md" means AGENTS.md IS the source: fine.
            body = "\n".join(l for l in ctext.splitlines() if l.strip() and l.strip() != "@AGENTS.md")
            if body and PTR_MARK not in atext and "CLAUDE.md" not in atext:
                add(PROJECT, f"AGENTS.md があるので Codex が CLAUDE.md を読まない（AGENTS.md に CLAUDE.md への案内を足す）: {rel}", d)
            # A pointer block that carries a copy of safety lines drifts unless
            # CLAUDE.md says to update the copy in the same commit.
            if PTR_MARK in atext and "agent-pointer" not in ctext:
                blk = atext.split(PTR_MARK, 1)[1].split("<!-- END:agent-pointer -->", 1)[0]
                if len([l for l in blk.splitlines() if l.strip()]) >= 3:
                    add(PROJECT, f"AGENTS.md の agent-pointer に要点の写しがあるのに、CLAUDE.md に"
                                 f"「写しも同じコミットで直す」の注記が無い: {rel}", d)


def _expand_matcher(m):
    """Tool names a hook matcher selects: {'*'} for all, None if not a plain
    alternation of names (optionally ^...$ with one (a|b) group)."""
    m = (m or "").strip()
    if m in ("", "*", ".*", "^.*$"):
        return {"*"}
    m = m[1:] if m.startswith("^") else m
    m = m[:-1] if m.endswith("$") else m
    out = set()
    for alt in _split_top(m):
        g = re.fullmatch(r"([\w]*)\(([\w|]+)\)([\w]*)", alt)
        if g:
            out |= {g.group(1) + a + g.group(3) for a in g.group(2).split("|")}
        elif re.fullmatch(r"[\w-]+", alt):
            out.add(alt)
        else:
            return None
    return out


def _split_top(s):
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "|" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def check_hooks():
    settings = os.path.join(CLAUDE, "settings.json")
    codex_hooks = os.path.join(CODEX, "hooks.json")
    manifest = os.path.join(CODEX, "hooks", "manifest.sha256")
    run_sh = os.path.join(CODEX, "hooks", "run.sh")
    if not (os.path.isfile(settings) and os.path.isfile(codex_hooks)):
        return

    def wired(cfg, marker):
        """{name: {event: set(tools) or None}} for hooks whose command has marker."""
        out = {}
        for event, groups in (cfg.get("hooks") or {}).items():
            for g in groups:
                for h in g.get("hooks", []):
                    c = h.get("command", "")
                    if marker not in c:
                        continue
                    tail = c.split(marker, 1)[1].strip().strip("'\"").split()
                    if not tail:
                        continue
                    name = os.path.basename(tail[0]).removesuffix(".sh")
                    tools = _expand_matcher(g.get("matcher", ""))
                    ev = out.setdefault(name, {})
                    if event not in ev:
                        ev[event] = tools
                    elif ev[event] is None or tools is None:
                        ev[event] = None  # an uncomparable matcher poisons the union
                    else:
                        ev[event] = ev[event] | tools
        return out

    claude = wired(json.load(open(settings)), "/.claude/hooks/")
    codex = wired(json.load(open(codex_hooks)), "/.codex/hooks/run.sh")
    missing = sorted(set(claude) - set(codex) - CLAUDE_ONLY_HOOKS)
    if missing:
        add(GLOBAL, "Claude にはあるが Codex で動いていないフック: " + ", ".join(missing)
                    + "（~/.codex/hooks.json と run.sh と codex-hooks-manifest.sh に足し、Codex の /hooks で信頼し直す）")

    # Matcher drift: tools Claude guards that Codex does not (Codex-only extras are fine).
    drift = []
    for name in sorted(set(claude) & set(codex)):
        for event in TOOL_EVENTS:
            if event not in claude[name]:
                continue
            want, have = claude[name][event], codex[name].get(event, set())
            if want is None or have is None:
                drift.append(f"{name}/{event}（matcher を比べられない形）")
                continue
            if "*" in have:
                continue
            want = {t for t in want if t not in CLAUDE_ONLY_TOOLS and not t.startswith(CLAUDE_ONLY_TOOL_PREFIXES)}
            gap = sorted({"*"} if "*" in want else {CLAUDE_TO_CODEX_TOOL.get(t, t) for t in want} - have)
            if gap:
                drift.append(f"{name}/{event}: " + ", ".join("全ツール" if t == "*" else t for t in gap))
    if drift:
        add(GLOBAL, "Claude のガードが見ているのに Codex の matcher に無いツール（~/.codex/hooks.json の matcher に足し、"
                    "/hooks で信頼し直す）: " + "; ".join(drift))

    # Hooks run.sh will refuse: every Codex call through them exits 2.
    # on_fail per allowed name: 2 = guard (a refusal blocks the call), 0 =
    # advisory (a refusal only skips the hook). Unparsable counts as blocking.
    on_fail = {}
    if os.path.isfile(run_sh):
        text = open(run_sh, encoding="utf-8", errors="ignore").read()
        block = text.split('case "$name" in', 1)[1].split("esac", 1)[0] if 'case "$name" in' in text else ""
        for m in re.finditer(r"^\s*([\w.|-]+)\)([^;]*)", block, flags=re.M):
            f = re.search(r"on_fail=(\d+)", m.group(2))
            for n in m.group(1).split("|"):
                on_fail[n] = int(f.group(1)) if f else 2
    not_allowed = sorted(set(codex) - set(on_fail))
    if not_allowed:
        add(ALWAYS, "Codex の hooks.json にあるが ~/.codex/hooks/run.sh の許可リストに無いフック（呼ばれるたびに止まる）: "
                    + ", ".join(not_allowed) + "。run.sh の case に足す")

    def refused(names, why, fix):
        """Hooks run.sh refuses: wired guards block every call (ALWAYS);
        wired advisory hooks are only skipped and unwired names affect
        nothing (GLOBAL, throttled)."""
        blocking = sorted(n for n in names if n in codex and on_fail.get(n, 2) != 0)
        skipped = sorted(n for n in names if n in codex and on_fail.get(n, 2) == 0)
        unwired = sorted(n for n in names if n not in codex)
        if blocking:
            add(ALWAYS, f"この Codex のガードは呼ばれるたびに止まる（{why}）: " + ", ".join(blocking) + f"。{fix}")
        if skipped:
            add(GLOBAL, f"この Codex のフックは動かず飛ばされている（{why}。止めはしない）: " + ", ".join(skipped) + f"。{fix}")
        if unwired:
            add(GLOBAL, f"改ざん検知の一覧が古い（{why}。Codex の hooks.json では未使用）: " + ", ".join(unwired) + f"。{fix}")

    if not os.path.isfile(manifest):
        refused(set(codex), "~/.codex/hooks/manifest.sha256 が無い", "~/.claude/scripts/codex-hooks-manifest.sh を実行する")
        return
    stale, listed = [], set()
    for line in open(manifest):
        parts = line.split()
        if len(parts) != 2:
            continue
        want, name = parts
        listed.add(name)
        p = os.path.join(CLAUDE, "hooks", name if name.endswith(".py") else name + ".sh")
        have = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.isfile(p) else ""
        if have != want:
            stale.append(name)
    if stale:
        refused(stale, "スクリプトが改ざん検知の一覧と違う",
                "変更を確かめてから ~/.claude/scripts/codex-hooks-manifest.sh を実行する")
    no_hash = sorted(set(codex) - listed)
    if no_hash:
        refused(no_hash, "改ざん検知の一覧 manifest.sha256 に無い", "codex-hooks-manifest.sh の NAMES に足して実行する")


def hook_cwd():
    """cwd from the SessionStart payload on stdin; None if absent/invalid."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return None
        if not select.select([sys.stdin], [], [], 1.0)[0]:
            return None
        data = json.loads(sys.stdin.read() or "null")
        cwd = data.get("cwd") if isinstance(data, dict) else None
        return os.path.realpath(cwd) if isinstance(cwd, str) and cwd else None
    except Exception:
        return None


def inside(cwd, repo):
    if not cwd or not repo:
        return False
    r = os.path.realpath(repo)
    return cwd == r or cwd.startswith(r + os.sep)


def should_print_throttled(key):
    """True when the throttled findings changed or were last shown another day."""
    today = datetime.date.today().isoformat()
    try:
        st = json.load(open(STATE_FILE))
        if st.get("hash") == key and st.get("day") == today:
            return False
    except Exception:
        pass
    if os.environ.get("CODEX_SYNC_NO_MARK") == "1":
        return True  # unattended session: show, but leave it untold for the user
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        write_atomic(STATE_FILE, json.dumps({"hash": key, "day": today}) + "\n")
    except Exception:
        pass  # cannot remember: printing every time beats staying silent
    return True


def select_lines(items, cwd, show_all=False):
    throttled = [i for i in items if i.kind == GLOBAL or (i.kind == PROJECT and not inside(cwd, i.repo))]
    now = [i for i in items if i not in throttled]
    # The key covers every non-urgent finding regardless of cwd, so sessions in
    # different projects share one "already told today" state.
    key = hashlib.sha256("\n".join(sorted(i.text for i in items if i.kind in (GLOBAL, PROJECT))).encode()).hexdigest()
    if show_all:
        shown = items
    elif throttled and should_print_throttled(key):
        shown = items
    else:
        if not throttled:
            should_print_throttled(key)  # remember "nothing pending" so a return is news
        shown = now
    order = {ALWAYS: 0, PROJECT: 1, EVENT: 2, GLOBAL: 3}
    return [i.text for i in sorted(shown, key=lambda i: order[i.kind])]


def main():
    show_all = "--all" in sys.argv[1:]
    cwd = None if show_all else hook_cwd()
    for step in (regen_codex_agents, link_new_skills, check_projects, check_hooks):
        try:
            step()
        except Exception as e:  # a broken check must not break session start
            add(GLOBAL, f"codex-sync-check: {step.__name__} failed: {type(e).__name__}: {e}")
    lines = select_lines(report, cwd, show_all)
    if lines:
        print("<codex-sync-check>")
        print("Claude Code と Codex の併用設定で、手当てが要るもの（ユーザーに伝える）:")
        for r in lines:
            print("- " + r)
        print("</codex-sync-check>")


if __name__ == "__main__":
    main()
