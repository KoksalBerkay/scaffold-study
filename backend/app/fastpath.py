"""When a tutor reply may skip the Reviewer: a routine "okay, next" turn with nothing in it to check.

Deterministic and deliberately strict. Every condition must hold, and any doubt means a normal review:
  - the student only said to continue (no question, value, attempt, attachment or steer);
  - the Tutor ran no tools for this reply, and the previous reply has no open review issues;
  - the draft is short and brings nothing new: no code, formula, number, table, link, page citation, claim or verdict.
The setting "fast_path" turns it off. English only: other languages are always reviewed.
"""
from __future__ import annotations

import re

MAX_USER_CHARS = 60
MAX_DRAFT_WORDS = 80
MAX_NOVEL_WORDS = 6  # longer words the recent conversation has not used yet

# "yes"/"no" are left out on purpose: they can be the answer to the Tutor's question
_PHRASES = (r"ok(?:ay)?|k|alright|all right|cool|great|perfect|thanks|thank you|thx|got it|understood|i understand|makes sense|"
            r"i see|i'?m ready|ready|done|continue|please continue|go on|go ahead|carry on|keep going|proceed|move on|"
            r"let'?s (?:go|continue|move on|go on|keep going)|(?:the )?next(?: (?:one|step|part|question|exercise))?|"
            r"what'?s next|now what|and now|then|now|please|so")
_CONTINUE = re.compile(rf"(?:(?:{_PHRASES})(?:[\s,.!?…]+|$))+", re.I)

_BLOCKS = [
    ("code", re.compile(r"```|~~~|^(?: {4}|\t)\S", re.M)),
    ("formula", re.compile(r"\$\$|\\\(|\\\[|\\[a-zA-Z]+|[=<>≤≥≠≈∑∫√^±×÷→⇒]|\bO\(")),
    ("table", re.compile(r"^\s*\|.*\|", re.M)),
    ("link or image", re.compile(r"\]\(|\[\[|https?://|<<TOOL")),
    ("claim or verdict", re.compile(
        r"\b(because|therefore|hence|thus|implies|means|equals?|defined|definition|called|theorem|lemma|formula|law|proof|"
        r"proves?|always|never|must be|correct(?:ly)?|incorrect|right|wrong|true|false|mistake|error|answer|solution|result|"
        r"zero|positive|negative|memori[sz]e|derive|look up)\b", re.I)),
]
_SPAN = re.compile(r"\$([^$\n]+)\$|`([^`\n]+)`")
_EXERCISE_REF = re.compile(r"\b(?:exercises?|questions?|problems?|parts?|steps?|tasks?|sections?)\s+\(?\d+(?:\.\d+)*", re.I)


def is_continuation(text: str) -> bool:
    t = (text or "").strip().replace("’", "'")
    return 0 < len(t) <= MAX_USER_CHARS and bool(_CONTINUE.fullmatch(t))


def new_substance(draft: str, known: str) -> str:
    """Why this draft needs a review, or "" when it brings nothing that could be wrong. `known` is the recent
    conversation, which was reviewed already."""
    text = draft or ""
    if not text.strip():
        return "empty"
    if len(text.split()) > MAX_DRAFT_WORDS:
        return "length"

    def seen(m: re.Match) -> str:
        # a symbol or name that was already used ($A$, `main`) is not new; a relation or a value is always checked
        span = (m.group(1) or m.group(2) or "").strip()
        return " " if m.group(0) in known and not re.search(r"[\d=<>]", span) and len(span) <= 24 else " = "
    text = _SPAN.sub(seen, text)
    for reason, rx in _BLOCKS:
        if rx.search(text):
            return reason
    if re.search(r"\d", _EXERCISE_REF.sub(" ", text)):
        return "number"
    have = set(re.findall(r"[^\W\d_]{6,}", known.lower()))
    if len(set(re.findall(r"[^\W\d_]{6,}", text.lower())) - have) > MAX_NOVEL_WORDS:
        return "new content"
    return ""


def routine(user_msg: dict, prior: list[dict], draft: str, used_tools: bool) -> bool:
    """True when this reply can go out without a review."""
    if used_tools or user_msg.get("steer") or user_msg.get("attachments") or user_msg.get("image_paths"):
        return False
    if not is_continuation(user_msg.get("content") or ""):
        return False
    talk = [m for m in prior if m.get("role") in ("user", "assistant")]
    last = next((m for m in reversed(talk) if m["role"] == "assistant"), None)
    if not last or (last.get("review") or {}).get("final") == "best_effort":
        return False  # nothing to continue from, or the last answer went out with open issues
    return not new_substance(draft, "\n".join(m.get("content") or "" for m in talk[-6:]))
