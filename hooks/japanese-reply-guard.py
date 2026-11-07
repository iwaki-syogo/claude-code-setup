#!/usr/bin/env python3
"""Stop hook: send the turn back when user-facing prose drifted into English.

Why: a "reply in Japanese" rule written only in CLAUDE.md / memory text is not
enough. The language of prose follows whatever was read just before (English
tool output, English hand-backs), so the check has to run at output time, by
machine.

What it checks: every assistant text block written since the last message the
human actually typed (origin.kind == "human"), plus last_assistant_message.
A block is "English" when, after removing code / URLs / paths / quotes, it has
almost no hiragana (Japanese sentences always carry particles) and contains
English function words.

Limits (by design):
- Stop runs at the end of the turn. Lines written mid-turn are already on the
  user's screen; this hook makes the model re-issue the report in Japanese.
  A PreToolUse variant is not possible: text written before a tool call is not
  in the transcript yet while the tool runs (measured 2026-10-21).
- When stop_hook_active is true we never block again, so a turn is sent back
  at most once (otherwise the English blocks stay in the transcript and the
  hook would loop until the harness cap).
- Skipped when the latest human message asks for English output.

Failure policy: any parse error -> exit 0 (fail-open on purpose; this is a
style gate, and blocking every Stop on a broken transcript would be worse).
"""
import json
import re
import sys

HIRAGANA = re.compile(r"[ぁ-ゟ]")
FUNCTION_WORDS = re.compile(
    r"(?i)\b(the|to|is|are|was|were|it's|i'm|i'll|i've|i'd|let me|let's|you|your|"
    r"we|this|that|these|those|and|but|so|of|for|with|from|now|will|can|"
    r"here's|there's|what|which|have|has|been|into|about|then|just|"
    r"it|in|on|at|a|an|not|yet|got|be|do|does|did|i|me|my|our|still|also|only)\b"
)
ENGLISH_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]+")
# Only an actual request for English output; "英語で話してしまった" (a complaint) must not match.
ENGLISH_REQUEST = re.compile(
    r"(?i)英語で(書|返|答|出|作|訳|お願い|頼|話して(?!しま))|英文で|英訳|translate|in english"
)


def strip_non_prose(text: str) -> str:
    # Fenced code (``` or ~~~), including an unclosed fence that runs to the end.
    text = re.sub(r"(?ms)^[ \t]*(```|~~~).*?(^[ \t]*\1[^\n]*$|\Z)", "", text)
    text = re.sub(r"`[^`\n]*`", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"(?m)^[ \t]*>.*$", "", text)  # quoted lines
    text = re.sub(r"(?m)^(?: {4}|\t).*$", "", text)  # indented code
    text = re.sub(r"[~/.]?[\w.-]*/[\w./-]+", "", text)  # paths
    return text


def is_english(text: str) -> bool:
    prose = strip_non_prose(text)
    if len(HIRAGANA.findall(prose)) > 1:
        return False
    words = ENGLISH_WORD.findall(prose)
    return len(words) >= 3 and FUNCTION_WORDS.search(prose) is not None


def is_human_prompt(entry: dict) -> bool:
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    origin = entry.get("origin")
    if isinstance(origin, dict):
        return origin.get("kind") == "human"
    content = (entry.get("message") or {}).get("content")
    return isinstance(content, str) and not content.lstrip().startswith("<")


def prompt_text(entry: dict) -> str:
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def codex_entry(entry: dict):
    """Codex rollout lines: ("prompt", text) for what the user typed,
    ("assistant", [texts]) for assistant messages, else None.
    The typed prompt is the UserMessage item; role=user response items also
    carry AGENTS.md and environment context, so they are not prompts."""
    payload = entry.get("payload")
    if not isinstance(payload, dict):
        return None
    if entry.get("type") == "event_msg" and payload.get("type") == "item_completed":
        item = payload.get("item") or {}
        if item.get("type") == "UserMessage":
            content = item.get("content") or []
            return "prompt", " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    if entry.get("type") == "response_item" and payload.get("type") == "message" \
            and payload.get("role") == "assistant":
        content = payload.get("content") or []
        return "assistant", [c.get("text", "") for c in content
                             if isinstance(c, dict) and c.get("type") == "output_text"]
    return None


def texts_since_last_prompt(path: str):
    """Return (latest human prompt text, assistant text blocks after it).
    Reads Claude Code transcripts and Codex rollouts (Codex runs this hook
    through ~/.codex/hooks/run.sh)."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 4_000_000))
        lines = f.read().decode("utf-8", "replace").splitlines()
    blocks = []
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        codex = codex_entry(entry)
        if codex and codex[0] == "prompt":
            return codex[1], list(reversed(blocks))
        if codex:
            blocks.extend(reversed(codex[1]))
            continue
        if is_human_prompt(entry):
            return prompt_text(entry), list(reversed(blocks))
        if entry.get("type") == "assistant":
            content = (entry.get("message") or {}).get("content") or []
            for c in reversed(content if isinstance(content, list) else []):
                if isinstance(c, dict) and c.get("type") == "text":
                    blocks.append(c.get("text", ""))
    return "", list(reversed(blocks))


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if payload.get("stop_hook_active"):
            return 0
        prompt, blocks = "", []
        if payload.get("transcript_path"):
            prompt, blocks = texts_since_last_prompt(payload["transcript_path"])
        last = payload.get("last_assistant_message")
        if isinstance(last, str) and last.strip():
            blocks.append(last)
        if ENGLISH_REQUEST.search(prompt):
            return 0
        hits = [b for b in blocks if b.strip() and is_english(b)]
    except Exception:
        return 0
    if not hits:
        return 0
    sample = re.sub(r"\s+", " ", hits[0]).strip()[:80]
    print(
        "🚨 japanese-reply-guard: ユーザー向けの本文が英語になっています"
        f"（{len(hits)} か所。例: 「{sample}」）。"
        "このターンの報告を日本語で出し直してください。以後の本文・ツールの合間の一言も日本語で書いてください。",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
