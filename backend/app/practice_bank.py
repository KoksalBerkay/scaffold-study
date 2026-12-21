"""Optional starter questions loaded only from the ignored local workspace JSON file."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .config import WORKSPACE

_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_KINDS = {"memorize", "look_up", "derive", "apply"}
_MAX_BYTES = 2_000_000
_MAX_ITEMS = 500


def load_starters(path: Path | None = None) -> dict[str, dict[str, str]]:
    """Load validated starter questions from the one designated local data file, if present."""
    source = Path(path) if path is not None else WORKSPACE / "starter-questions.json"
    try:
        if source.stat().st_size > _MAX_BYTES:
            return {}
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict) or len(raw) > _MAX_ITEMS:
        return {}

    starters: dict[str, dict[str, str]] = {}
    for key, item in raw.items():
        if not isinstance(key, str) or not _ID.fullmatch(key) or not isinstance(item, dict):
            continue
        if set(item) - {"skill", "kind", "prompt", "answer", "source"}:
            continue
        skill, kind, prompt, answer = (item.get(name) for name in ("skill", "kind", "prompt", "answer"))
        source_text = item.get("source", "")
        if not all(isinstance(x, str) for x in (skill, kind, prompt, answer, source_text)):
            continue
        skill, kind, prompt, answer, source_text = (x.strip() for x in (skill, kind, prompt, answer, source_text))
        if not skill or len(skill) > 120 or kind not in _KINDS or not prompt or len(prompt) > 12000 \
                or len(answer) > 24000 or len(source_text) > 500:
            continue
        starters[key] = {"skill": skill, "kind": kind, "prompt": prompt, "answer": answer}
        if source_text:
            starters[key]["source"] = source_text
    return starters


STARTERS = load_starters()
