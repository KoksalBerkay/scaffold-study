"""A multiple-choice question bank, read from one of the student's own PDFs. No model is involved.

Layout: question pages (a running header, then "30. Stem (id)", "A)", option text, …), then the answer key ("30   A").
A question has 3 to 5 options and is used only when its options and its key agree; the others are reported as skipped.

Which file: the setting "quiz_file", or the only PDF in the materials folder whose name looks like a question bank.
With several, the student chooses. Only the chosen file is ever opened.

A topic pack (workspace/topics/<fingerprint>.json, see topics.py) can correct wrong answers of that key and add questions."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from . import materials
from .config import WORKSPACE, load_settings, materials_dir, read_json

LETTERS = "ABCDE"
MAX_CANDIDATES = 25
_NAME = re.compile(r"quiz|mcq|multiple[\s_-]*choice|(?:question|test|item)s?[\s_-]*bank", re.I)
_PAGE_NO = re.compile(r"(?:page|pag\.|p\.)?\s*\d+(?:\s*(?:/|of)\s*\d+)?", re.I)
_START = re.compile(r"(\d{1,4})\.(?:\s+(.*))?$")
_OPTION = re.compile(r"([A-E])\)\s*(.*)$")
_KEY = re.compile(r"(?<!\S)(\d{1,4})\s+([A-E])(?!\S)")
_ID = re.compile(r"\s*\((\d{2,6})\)$")
_cache: dict = {}


def _lines(page: str) -> list[str]:
    return [l for l in (" ".join(l.split()) for l in page.splitlines()) if l]


def _top(lines: list[str]) -> list[str]:
    """The lines of a page before its first question, option or key entry: where a running header can be."""
    out = []
    for l in lines[:8]:
        if _START.match(l) or _OPTION.match(l) or _KEY.match(l) or re.fullmatch(r"\d+|[A-E]", l):
            break
        out.append(l)
    return out


def _without_headers(pages: list[list[str]]) -> list[list[str]]:
    """Drop the header lines that at least half of the pages repeat (numbers may differ), and page numbers at the end."""
    def norm(line):
        return re.sub(r"\d+", "#", line).casefold()

    def often(n):
        return n >= 2 and 2 * n >= len(pages)
    count = Counter(n for lines in pages for n in {norm(l) for l in _top(lines)})
    numbered = often(sum(bool(lines and _PAGE_NO.fullmatch(lines[-1])) for lines in pages))
    out = []
    for lines in pages:
        k = len(_top(lines))
        lines = [l for l in lines[:k] if not often(count[norm(l)])] + lines[k:]
        out.append(lines[:-1] if numbered and lines and _PAGE_NO.fullmatch(lines[-1]) else lines)
    return out


def parse(pages: list[str]) -> tuple[dict[int, dict], list[int]]:
    """({number: question}, numbers that could not be read safely)."""
    cleaned = _without_headers([_lines(p) for p in pages])
    split = next((i for i, p in enumerate(cleaned) if i and not any(_OPTION.match(l) for l in p)
                  and len(_KEY.findall("\n".join(p))) >= 3), None)
    if split is None:
        raise ValueError("This PDF has no answer key that Scaffold can read (lines like “12  B” after the questions).")
    key: dict[int, str] = {}
    bad: set[int] = set()
    for n, letter in _KEY.findall("\n".join(l for p in cleaned[split:] for l in p)):
        if key.setdefault(int(n), letter) != letter:
            bad.add(int(n))

    found: dict[int, dict] = {}
    cur: dict | None = None
    letters = 0  # option lines seen in the current question
    for page, lines in enumerate(cleaned[:split], 1):
        for line in lines:
            m = _START.match(line)
            n = int(m[1]) if m else 0
            # "2. …" can also be a line of a stem or of an option: a new question has the next number, after options
            if m and (n <= min(key) + 2 if cur is None else
                      cur["n"] < n <= cur["n"] + 3 and letters >= 2 and cur["options"] and cur["options"][-1]):
                cur = found[n] = {"n": n, "text": m[2] or "", "options": [], "page": page}
                letters = 0
                continue
            if cur is None:
                continue
            o = _OPTION.match(line)
            letters += bool(o)  # also counts options out of order, so a bad question does not swallow the next one
            if o and o[1] == LETTERS[len(cur["options"]):][:1]:
                cur["options"].append(o[2])
            elif o:
                bad.add(cur["n"])  # options out of order: something between them was not readable
            elif cur["options"]:
                cur["options"][-1] = f"{cur['options'][-1]} {line}".strip()
            else:
                cur["text"] = f"{cur['text']} {line}".strip()

    out = {}
    for n, q in found.items():
        qid = _ID.search(q["text"])
        q["id"], q["text"] = (qid[1] if qid else ""), _ID.sub("", q["text"])
        q["answer"] = key.get(n, "")
        if n in bad or not q["text"] or len(q["options"]) not in (3, 4, 5) or not all(q["options"]) \
                or not q["answer"] or q["answer"] not in LETTERS[:len(q["options"])]:
            continue
        out[n] = q
    return dict(sorted(out.items())), sorted((set(key) | set(found)) - set(out))


def candidates() -> list[str]:
    """PDFs whose name looks like a question bank, relative to the materials folder. Their contents are not read."""
    root = materials_dir()
    out = []
    for p in materials.walk_files(root, ".pdf") if root else ():
        if _NAME.search(p.stem):
            out.append(str(p.relative_to(root)))
            if len(out) == MAX_CANDIDATES:
                break
    return out


def inside(rel) -> Path | None:
    """The PDF at this path, only if it really is inside the materials folder."""
    root = materials_dir()
    if not root or not rel or not isinstance(rel, str) or not rel.lower().endswith(".pdf"):
        return None
    p = (root / rel).resolve()
    return p if p.is_relative_to(root) and p.is_file() else None


def find() -> Path | None:
    chosen = inside(load_settings().get("quiz_file"))
    if chosen:
        return chosen
    names = candidates()
    return inside(names[0]) if len(names) == 1 else None


def bank(rel: str | None = None) -> dict | None:
    """{"file", "path", "questions", "skipped"} of this file (default: the one in use), or None without one.
    Parsed once per version of the file."""
    p, root = inside(rel) if rel else find(), materials_dir()
    if not p:
        return None
    k = (str(root), str(p), p.stat().st_mtime)
    if k not in _cache:
        questions, skipped = parse(materials.extract_pages(p))
        if not questions:
            raise ValueError("No question in this PDF could be read safely.")
        _cache.clear()
        _cache[k] = {"file": p.name, "path": str(p.relative_to(root)), "questions": questions, "skipped": skipped}
        _cache[k]["fingerprint"] = fingerprint(_cache[k])
    return with_pack(_cache[k])


def pack(bank: dict) -> dict:
    """The student's topic pack for exactly this bank, or {}."""
    data = read_json(WORKSPACE / "topics" / f"{fingerprint(bank)}.json", {})
    return data if isinstance(data, dict) else {}


def with_pack(bank: dict) -> dict:
    """The bank with the pack's corrected answers ("key" keeps what the PDF says) and added questions."""
    data = pack(bank)
    if not data:
        return bank
    questions = {n: dict(q) for n, q in bank["questions"].items()}
    for n, fix in (data.get("corrections") or {}).items():
        q = questions.get(int(n)) if str(n).isdigit() else None
        if not q or not isinstance(fix, dict):
            continue
        options = fix.get("options") or q["options"]
        if len(options) == len(q["options"]) and fix.get("answer") in tuple(LETTERS[:len(options)]):
            q.update(options=options, answer=fix["answer"], key=q["answer"])
    for x in data.get("extra") or []:
        if x.get("n") not in questions and x.get("answer") in tuple(LETTERS[:len(x["options"])]):
            questions[x["n"]] = {"id": "", "page": 0, **{k: x[k] for k in ("n", "text", "options", "answer")}, "source": x.get("source") or ""}
    return {**bank, "questions": questions, "fingerprint": fingerprint(bank)}


def public(q: dict) -> dict:
    return {k: q[k] for k in ("n", "id", "text", "options", "page", "source") if k in q}


def fingerprint(bank: dict) -> str:
    """Only reuse local study notes when the questions, options and key match."""
    if bank.get("fingerprint"):
        return bank["fingerprint"]
    payload = json.dumps(bank["questions"], sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()
