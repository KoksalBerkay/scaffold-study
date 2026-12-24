"""The Notes agent: one long-running conversation per course that keeps that course's notes.

After every reviewed tutor answer it records what was taught (section-level edits, so long notes are never
rewritten from scratch). A Notes reviewer checks each change before it is saved. Under the answer the student
sees a card with what changed, and can reply to it ("no, put the derivation first"); the agent fixes the note
and saves lasting preferences as rules in the course's memory.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from fastapi import Body, HTTPException

from . import llm
from .chat import (TOOL_RE, ChatGone, broadcast, chat_course, chat_dir, load_meta, parse_json, read_summary, router,
                   save_meta)
from .config import (WORKSPACE, course_memory_path, course_slug, get_course_memory, load_settings, read_json,
                     render_prompt, write_atomic)
from .files import normalize_math, note_target, notes_tree, write_note
from .planner import plan_dir
from .rules import new_rules

GENERAL = "General"
HISTORY_KEEP = 10            # messages of the agent's own conversation sent each time (the rest is summarized)
MAX_FILE_CHARS = 12_000      # notes up to this size are given in full; longer ones as outline + relevant sections
SECTION_BUDGET = 10_000      # characters of relevant sections given from a long note
UNDO_MAX = 40_000            # sections larger than this (old + new) are not kept for Undo
TOP_SECTION_MAX = 6_000      # a short top-level section (e.g. "# Memorize") of a long note is always given in full
# an edit block ends at its closing line (models sometimes write SECTION>> or SECTION>>>>), the next block, or the
# SUMMARY line, so none of these markers can end up inside a note
_BLOCK_END = r"(?:\n[ \t]*{0}[ \t]*>{{2,}}[ \t]*(?=\n|\Z)|(?=\n[ \t]*<<<(?:SECTION|FILE|RULE|RENAME|DELETE|MOVE))|(?=\nSUMMARY:)|\Z)"
SECTION_RE = re.compile(r"<<<SECTION\s+(.+?)\s*\n(.*?)" + _BLOCK_END.format("SECTION"), re.S)
FILE_RE = re.compile(r"<<<FILE\s+(.+?)\s*\n(.*?)" + _BLOCK_END.format("FILE"), re.S)
RULE_RE = re.compile(r"<<<RULE\s+(.*?)\s*RULE>>>", re.S)
RENAME_RE = re.compile(r"<<<RENAME\s+(.+?)\s*->\s*(.+?)\s*RENAME>>>", re.S)
DELETE_RE = re.compile(r"<<<DELETE[ \t]+(.+?)[ \t]*\n[ \t]*(.+?)[ \t]*\n[ \t]*DELETE[ \t]*>{2,}")
MOVE_RE = re.compile(r"<<<MOVE[ \t]+(.+?)[ \t]*\n[ \t]*(.+?)[ \t]*\n[ \t]*AFTER[ \t]+(.+?)[ \t]*\n[ \t]*MOVE[ \t]*>{2,}")
EXCERPT_RE = re.compile(r"^----- excerpt\b.*-----[ \t]*(?:\n|\Z)", re.M)
SUMMARY_RE = re.compile(r"^SUMMARY:\s*(.+)$", re.M)
TOOL_ROUNDS = 4              # model calls per agent turn (tool calls in between)
PROJECT_MAX_BYTES = 512_000  # project files larger than this are not read
PROJECT_LINES = 200          # lines given per read_project_file call when no range is asked (at most 400)
PROJECT_CHARS = 16_000       # characters per read_project_file result
SOURCE_FOR_REVIEW = 12_000   # characters of the tutor's source material (exam text, command output) given to the Notes reviewer
READS_FOR_REVIEW = 12_000    # characters of the agent's project reads passed on to the Notes reviewer
EDIT_FOR_REDO = 24_000       # characters of the agent's unsaved edit carried into a redo turn
SKIP_DIRS = {"node_modules", "build", "dist", "out", "target", "bin", "obj", "__pycache__", "venv", "env"}
_locks: dict[str, asyncio.Lock] = {}
_tasks: set[asyncio.Task] = set()


def _spawn(coro):
    """Run in the background, keeping a reference (the event loop holds only a weak one)."""
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ---------------- where a course's notes live ----------------

def course_of(meta: dict) -> str:
    return chat_course(meta) or GENERAL


def course_folder(course: str) -> str:
    """The course's folder inside the notes folder: the one set on the chat folder, else a folder with the
    course's name (an existing one is reused, compared case-insensitively)."""
    from .chat import load_folders
    for f in load_folders():
        if f["name"] == course and f.get("notes_folder"):
            return f["notes_folder"].strip("/")
    if course == GENERAL:
        return ""
    from .config import notes_dir
    nd = notes_dir()
    for d in nd.iterdir() if nd.exists() else []:
        if d.is_dir() and d.name.lower() == course.lower():
            return d.name
    return course


def _rel(path: str) -> str:
    path = path.strip().strip("`")
    return path[len("notes/"):] if path.startswith("notes/") else path


def _folder_files(folder: str) -> list[str]:
    pd = plan_dir() + "/"
    return [n["path"] for n in notes_tree()
            if (not folder or n["path"].startswith(folder.rstrip("/") + "/")) and not n["path"].startswith(pd)]


# ---------------- the agent's own conversation ----------------

def _hist_path(course: str) -> Path:
    return WORKSPACE / "notes_agents" / f"{course_slug(course)}.jsonl"


def _load_history(course: str) -> list[dict]:
    p = _hist_path(course)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def _append_history(course: str, *msgs: dict):
    p = _hist_path(course)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        for m in msgs:
            f.write(json.dumps({**m, "ts": time.time()}) + "\n")


def _condense(message: str) -> str:
    """Student feedback is kept in full (it is what the agent must remember); lessons are kept short."""
    if message.startswith(("STUDENT FEEDBACK", "STUDENT REQUEST", "NOTES REVIEWER", "NOT SAVED")):
        return message[:2000]
    return message[:900] + (" …" if len(message) > 900 else "")


def _summary_path(course: str) -> Path:
    return WORKSPACE / "notes_agents" / f"{course_slug(course)}.summary.md"


def _history_for_model(course: str) -> list[dict]:
    hist = _load_history(course)
    keep = hist[-HISTORY_KEEP:]
    if keep and keep[0]["role"] == "assistant":
        keep = keep[1:]
    out = []
    sp = _summary_path(course)
    if len(hist) > len(keep) and sp.exists():
        out = [{"role": "user", "content": "(What happened earlier in this course's notes conversation)\n" + sp.read_text()},
               {"role": "assistant", "content": "SUMMARY: understood"}]
    return out + [{"role": m["role"], "content": m["content"]} for m in keep]


async def _refresh_summary(course: str):
    hist = _load_history(course)
    if len(hist) <= HISTORY_KEEP or len(hist) % 6:
        return
    sp = _summary_path(course)
    older = "\n\n".join(f"{m['role'].upper()}: {m['content'][:3000]}" for m in hist[:-HISTORY_KEEP][-24:])
    prompt = ("Summarize this notes agent's earlier work for one course in under 25 lines: which notes exist and what "
              "they cover, and every correction or preference the student gave about the notes (keep those word for word).")
    try:
        out = await llm.complete("notes", prompt, [{"role": "user", "content": f"PREVIOUS SUMMARY:\n{sp.read_text() if sp.exists() else '(none)'}\n\nOLDER MESSAGES:\n{older}"}])
        write_atomic(sp, out.strip() + "\n")
    except Exception:
        pass


# ---------------- applying edits ----------------

def _heading_level(line: str) -> int:
    m = re.match(r"^(#{1,6})\s", line)
    return len(m.group(1)) if m else 0


_FENCE_RE = re.compile(r"[>\s]*(?:(?:[-*+]|\d+[.)])\s+)*(`{3,}(?!.*`)|~{3,})")


def _fence_step(fence: str, line: str) -> tuple[str, bool]:
    """Reads one line: (the code block that is open after it, or ""; whether the line belongs to a code block)."""
    if fence:
        body = line.strip("> \t")
        return ("" if len(body) >= len(fence) and set(body) == {fence[0]} else fence), True
    m = _FENCE_RE.match(line)
    return (m[1], True) if m else ("", False)


def _fences(lines: list[str]) -> tuple[list[bool], bool]:
    """(for every line whether it belongs to a code block, whether the last code block is left open)."""
    inside, fence = [], ""
    for line in lines:
        fence, code = _fence_step(fence, line)
        inside.append(code)
    return inside, bool(fence)


def _heading_positions(lines: list[str]) -> list[int]:
    """Indexes of the heading lines outside code blocks."""
    code, _ = _fences(lines)
    return [i for i, line in enumerate(lines) if not code[i] and _heading_level(line)]


def _section_end(lines: list[str], start: int, level: int) -> int:
    fence = ""
    for j in range(start + 1, len(lines)):
        fence, code = _fence_step(fence, lines[j])
        if not code and 0 < _heading_level(lines[j]) <= level:
            return j
    return len(lines)


def _heading_text(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip().lstrip("#").strip()).lower()


def apply_section(text: str, section: str, after: str = "") -> tuple[str, str, str]:
    """Replace the section that starts with the same heading line. A heading that exists only at another level
    (###### X written as ### X) is the same section and keeps the note's own heading line. A section that is not
    in the note yet goes right after the section `after` names, else at the end. Returns (new_text, old, action)."""
    section = section.strip("\n")
    head = section.split("\n", 1)[0].strip()
    level = _heading_level(head)
    lines = text.split("\n")
    heads = _heading_positions(lines)
    start = next((i for i in heads if level and lines[i].strip() == head), None)
    if start is None and level:
        same = [i for i in heads if _heading_text(lines[i]) == _heading_text(head)]
        if len(same) == 1:  # one section with that title: it is the one meant, whatever its level
            start = same[0]
            level = _heading_level(lines[start])
            section = lines[start].strip() + ("\n" + section.split("\n", 1)[1] if "\n" in section else "")
    if start is None:
        anchor = next((i for i in heads if after and lines[i].strip() == after.strip()), None)
        if anchor is not None:
            at = _section_end(lines, anchor, _heading_level(lines[anchor]))
            before_part = "\n".join(lines[:at]).rstrip("\n")
            rest = "\n".join(lines[at:])
            new = before_part + "\n\n" + section + "\n" + ("\n" + rest if rest.strip() else "")
            return new, "", "added"
        new = text.rstrip("\n") + "\n\n" + section + "\n"
        return new, "", "added"
    end = _section_end(lines, start, level)
    old = "\n".join(lines[start:end]).strip("\n")
    new_lines = lines[:start] + section.split("\n") + ([""] if end < len(lines) else []) + lines[end:]
    return "\n".join(new_lines).rstrip("\n") + "\n", old, "updated"


def _split_siblings(section: str) -> list[str]:
    """A SECTION block cut at every heading of its own level or higher. apply_section replaces only the section the
    first heading names, so anything after such a heading would otherwise be inserted as a second copy of it."""
    lines = section.strip("\n").split("\n")
    level = _heading_level(lines[0].strip())
    if not level:
        return [section]
    cuts = [0] + [i for i in _heading_positions(lines) if i and _heading_level(lines[i]) <= level] + [len(lines)]
    parts = ["\n".join(lines[a:b]).strip("\n") for a, b in zip(cuts, cuts[1:])]
    out: list[str] = []
    for part in parts:  # a heading written twice in a row is one section
        if out and "\n" not in out[-1] and _heading_text(out[-1]) == _heading_text(part.split("\n", 1)[0]):
            out[-1] = part
        else:
            out.append(part)
    return out


def _ref(line: str) -> list[str]:
    """"### Exercise 7 > #### Solution" as its heading lines."""
    return [w.strip() for w in re.split(r"\s+>\s+(?=#)", line.strip())]


def _spans(text: str, want: list[str]) -> list[tuple[int, int, list[int]]]:
    """Every section with this heading line under these parents: start, end and the lines of the headings above it.
    Parents may be left out, but a section directly under the ones named comes before a deeper one."""
    lines, stack, out = text.split("\n"), [], []
    for i in _heading_positions(lines):
        level = _heading_level(lines[i])
        stack = [j for j in stack if _heading_level(lines[j]) < level]
        above = iter(lines[j].strip() for j in stack)
        if lines[i].strip() == want[-1] and all(w in above for w in want[:-1]):
            out.append((i, _section_end(lines, i, level), list(stack)))
        stack.append(i)
    direct = [s for s in out if [lines[j].strip() for j in s[2]][-len(want):][-(len(want) - 1):] == want[:-1]] if len(want) > 1 else []
    return direct or out


def _place(text: str, part: str, after: str = "") -> tuple[str, str] | None:
    """Makes a section edit unambiguous: (section, after) for apply_section. Many exercises have a "#### Solution", so an
    edit of one of them becomes an edit of the closest section above it whose heading is unique, with only that
    Solution changed. None when it is not clear which section is meant."""
    head, _, body = part.partition("\n")
    want = _ref(head)
    part = want[-1] + ("\n" + body if body else "")
    lines = text.split("\n")
    heads = [lines[i].strip() for i in _heading_positions(lines)]

    def within(above: list[int], a: int, b: int) -> tuple[str, str] | None:
        """`part` in place of lines a to b, as an edit of the closest unique section around them."""
        top = next((i for i in reversed(above) if heads.count(lines[i].strip()) == 1), None)
        if top is None:
            return None
        end = _section_end(lines, top, _heading_level(lines[top]))
        whole = "\n".join(lines[top:a]).rstrip("\n") + "\n\n" + part.strip("\n") + "\n\n" + "\n".join(lines[b:end]).strip("\n")
        return whole.rstrip("\n"), ""

    spans = _spans(text, want)
    if len(spans) > 1:  # the one that already holds most of these lines
        new = {_norm(l) for l in _content_lines(part)}
        score = [len(new & {_norm(l) for l in _content_lines("\n".join(lines[a:b]))}) for a, b, _ in spans]
        if not max(score) or score.count(max(score)) > 1:
            return None
        spans = [spans[score.index(max(score))]]
    if spans:
        a, b, above = spans[0]
        return (part, after) if heads.count(want[-1]) == 1 else within(above, a, b)
    if after:
        anchors = _spans(text, _ref(after))
        if len(anchors) > 1:
            return None
        if anchors:
            a, b, above = anchors[0]
            return (part, lines[a].strip()) if heads.count(lines[a].strip()) == 1 else within(above, b, b)
    if len(want) > 1:  # a new section of the section named before it
        parents = _spans(text, want[:-1])
        if len(parents) != 1:
            return None
        a, b, above = parents[0]
        return within(above + [a], b, b)
    return part, after


def _find_section(text: str, ref: str) -> tuple[int, int] | None:
    """Line range of the one section `ref` names ("# Theory > ## Lab Session 3"). None when there is none or several."""
    found = _spans(text, _ref(ref))
    return found[0][:2] if len(found) == 1 else None


def _unclear(out: str, folder: str, restructure: bool = False) -> list[tuple[str, str]]:
    """(note, heading) of the edits that could mean more than one section, or a delete or move of one that is not there."""
    bad: list[tuple[str, str]] = []
    plan_changes(out, folder, restructure, unclear=bad)
    return bad


def delete_section(text: str, ref: str) -> str | None:
    span = _find_section(text, ref)
    if span is None:
        return None
    lines = text.split("\n")
    out = "\n".join(lines[:span[0]] + lines[span[1]:])
    return out.rstrip("\n") + "\n"


def move_section(text: str, ref: str, after: str) -> str | None:
    span, dest = _find_section(text, ref), _find_section(text, after)
    if span is None or dest is None or span[0] <= dest[0] < span[1]:
        return None
    lines = text.split("\n")
    block = "\n".join(lines[span[0]:span[1]]).strip("\n").split("\n") + [""]
    at = dest[1]
    if at >= span[1]:
        at -= span[1] - span[0]
    rest = lines[:span[0]] + lines[span[1]:]
    head = "\n".join(rest[:at]).rstrip("\n").split("\n") + [""]
    return "\n".join(head + block + rest[at:]).rstrip("\n") + "\n"


def _section_opts(path: str) -> tuple[str, bool, str]:
    """`notes/X.md REPLACE` marks a section edit that may delete existing lines (the student asked for it).
    `notes/X.md AFTER ### Heading` says where a new section goes: after that section."""
    path, _, after = path.strip().partition(" AFTER ")
    path = path.strip()
    replace = path.endswith(" REPLACE")
    return (path[: -len(" REPLACE")].strip() if replace else path), replace, after.strip()


def _section_mode(path: str) -> tuple[str, bool]:
    return _section_opts(path)[:2]


def plan_changes(out: str, folder: str, restructure: bool = False, unclear: list | None = None) -> tuple[list[dict], list[str], str]:
    """Turn the agent's reply into concrete file changes (not yet written). MOVE and DELETE are applied only with
    `restructure`, which is on when the message comes from the student (feedback or /notes), never for a lesson."""
    pending: dict[str, dict] = {}
    pd = plan_dir() + "/"

    def current(rel: str) -> str:
        if rel in pending:
            return pending[rel]["new"]
        try:
            p = note_target(rel)
            return p.read_text() if p.exists() else ""
        except ValueError:
            return ""

    for src, dst in RENAME_RE.findall(out):
        a, b = _rel(src), _rel(dst)
        a, b = (a if a.endswith(".md") else a + ".md"), (b if b.endswith(".md") else b + ".md")
        if a.startswith(pd) or b.startswith(pd) or a == b:
            continue
        pa = note_target(a)
        note_target(b)  # raises on paths outside the notes folder
        text = current(a)
        if not pa.exists() and a not in pending:
            continue
        old_b = current(b)
        # if a copy was already made under the new name, keep the newer content there
        pending[b] = {"path": b, "old": old_b, "new": old_b or text, "action": "renamed", "sections": [], "renamed_from": a}
        pending.pop(a, None)
        pending.setdefault("__deletes__", {"deletes": []})["deletes"].append(a)
    def target(path: str) -> str:
        """The note an edit is for: the path as given if that note exists, else the existing note it names (in the
        course folder, or the only note with that file name), else a new note inside the course folder."""
        rel = _rel(path)
        rel = rel if rel.endswith(".md") else rel + ".md"
        if rel in pending or rel.startswith(pd):
            return rel
        try:
            if note_target(rel).exists():
                return rel
        except ValueError:
            return rel  # outside the notes folder: note_target raises again below
        found = _resolve_note(rel, folder)
        if found:
            return found
        return f"{folder.rstrip('/')}/{rel}" if folder and "/" not in rel else rel

    for path, content in FILE_RE.findall(out):
        rel = target(path)
        if rel.startswith(pd):
            continue
        note_target(rel)  # raises on paths outside the notes folder
        before = current(rel)
        pending[rel] = {"path": rel, "old": before, "new": normalize_math(content.rstrip("\n")) + "\n",
                        "action": "rewrote" if before else "created", "sections": [],
                        **({"renamed_from": pending[rel]["renamed_from"]} if (pending.get(rel) or {}).get("renamed_from") else {})}
    if restructure:
        ops = [(p, ref, None) for p, ref in DELETE_RE.findall(out)] + list(MOVE_RE.findall(out))
        for path, ref, dest in ops:
            rel = target(path)
            if rel.startswith(pd):
                continue
            note_target(rel)
            before = current(rel)
            new = move_section(before, ref, dest) if dest else delete_section(before, ref)
            if new is None and unclear is not None:
                unclear.append((rel, ref))
            if new is None or new == before:
                continue
            entry = pending.setdefault(rel, {"path": rel, "old": before, "new": before, "action": "updated", "sections": []})
            entry["new"] = new
            entry.setdefault("ops", []).append({"heading": ref.split(" > ")[-1].lstrip("# ").strip(), "ref": ref,
                                                "action": "moved" if dest else "deleted", "after": dest or ""})
    for path, content in SECTION_RE.findall(out):
        path, replace, after = _section_opts(path)
        rel = target(path)
        if rel.startswith(pd):
            continue
        note_target(rel)
        first = current(rel)
        existing = {_heading_text(h) for h, _ in _sections(first)}
        first_line, _, rest = normalize_math(EXCERPT_RE.sub("", content)).strip("\n").partition("\n")
        named = _ref(first_line)
        for n, part in enumerate(_split_siblings(named[-1] + "\n" + rest)):
            # a block edits the section it names; another section of the note pasted after it is left where it is
            if n and _heading_text(part.split("\n", 1)[0]) in existing:
                continue
            before = current(rel)
            placed = _place(before, " > ".join(named[:-1] + [part]) if not n else part, after)
            if placed is None:
                if unclear is not None:
                    unclear.append((rel, first_line.strip()))
                continue
            part, after = placed
            new, old, action = apply_section(before, part, after)
            head = (old or part.strip()).split("\n", 1)[0].strip()  # the note's own heading line when it differs in level
            after = head  # a further new section from the same block follows this one
            if new.rstrip("\n") == before.rstrip("\n"):
                continue
            entry = pending.setdefault(rel, {"path": rel, "old": before, "new": before, "action": "updated", "sections": []})
            entry["new"] = new
            entry["sections"].append({"heading": head.lstrip("# ").strip(), "old": old,
                                      "action": action, "replace": replace, "head": head})
            if not before:
                entry["action"] = "created"
    rules = [r.strip() for r in RULE_RE.findall(out) if r.strip()]
    m = SUMMARY_RE.findall(out)
    summary = m[-1].strip() if m else ""
    deletes = pending.pop("__deletes__", {}).get("deletes", [])
    changes = list(pending.values())
    for d in deletes:
        changes.append({"path": d, "old": "", "new": None, "action": "removed (renamed)", "sections": []})
    return changes, rules, summary


def _save_rules(course: str, rules: list[str]) -> list[str]:
    """Add the rules that are really new to the course memory (a rule already there, even reworded, or repeated
    within this batch is skipped). Returns the rules written."""
    if not rules or course == GENERAL:
        return []
    text = get_course_memory(course).rstrip() + "\n"
    rules = new_rules(rules, text)
    if not rules:
        return []
    head = "## Notes style for this course"
    if head not in text:
        text += f"\n{head}\n"
    lines = text.split("\n")
    i = lines.index(head) + 1
    while i < len(lines) and not lines[i].startswith("## "):
        i += 1
    while i > 0 and not lines[i - 1].strip() and lines[i - 1] is not lines[lines.index(head)]:
        i -= 1  # insert after the section's last item, not after its trailing blank line
    lines[i:i] = [f"- {r}" for r in rules]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = re.sub(r"([^\n])\n(## )", r"\1\n\n\2", out)  # a blank line before every section heading
    out = re.sub(r"(## [^\n]+)\n\n(- )", r"\1\n\2", out)
    write_atomic(course_memory_path(course), out.strip() + "\n")
    return rules


# ---------------- the student's project (chats linked to Codex) ----------------

def project_of(meta: dict, asst: dict | None = None) -> dict | None:
    """The project folder of a chat linked to Codex, and the files the Tutor edited or read in `asst`."""
    cwd = (meta.get("codex") or meta.get("project") or {}).get("cwd")
    if not cwd or not Path(cwd).is_dir():
        return None
    tf = (asst or {}).get("tutor_files") or {}
    return {"root": str(Path(cwd).resolve()), "edited": list(tf.get("edited") or []), "read": list(tf.get("read") or [])}


def _assistant_at(cid: str, ts) -> dict | None:
    from .chat import load_messages
    msgs = [m for m in load_messages(cid) if m.get("role") == "assistant"]
    return next((m for m in msgs if ts is not None and m.get("ts") == ts), None) or (msgs[-1] if msgs else None)


def _project_path(root: str, path: str) -> Path:
    """A file inside the project folder; anything outside it (also through symlinks) or hidden is refused."""
    base = Path(root).resolve()
    raw = Path(str(path or "").strip().strip("`")).expanduser()
    p = (raw if raw.is_absolute() else base / raw).resolve()
    if base != p and base not in p.parents:
        raise ValueError(f"Refusing to read outside the project folder: {path}")
    if any(part.startswith(".") for part in p.relative_to(base).parts):
        raise ValueError(f"Refusing to read a hidden file or folder: {path}")
    return p


def read_project_file(root: str, args: dict) -> tuple[str, str | None]:
    """read_project_file {"path", "start"?, "end"?}: numbered lines of a text file in the project.
    Returns (text for the agent, excerpt worth passing to the reviewer or None)."""
    p = _project_path(root, args.get("path", ""))
    rel = str(p.relative_to(Path(root).resolve()))
    if not p.is_file():
        return f"No file {rel} in the project folder. Use find_project_file to look for it.", None
    if p.stat().st_size > PROJECT_MAX_BYTES:
        return f"{rel} is too large to read ({p.stat().st_size} bytes).", None
    raw = p.read_bytes()
    if b"\0" in raw[:8192]:
        return f"{rel} is a binary file, not text.", None
    lines = raw.decode("utf-8", errors="replace").splitlines()
    try:
        start = max(1, int(args.get("start") or 1))
        end = int(args.get("end") or start + PROJECT_LINES - 1)
    except (TypeError, ValueError):
        return "start and end must be line numbers.", None
    end = min(len(lines), end, start + 399)
    if start > len(lines):
        return f"{rel} has only {len(lines)} lines.", None
    body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, end + 1))
    if len(body) > PROJECT_CHARS:
        body = body[:PROJECT_CHARS] + "\n… (cut: ask for a smaller line range)"
    more = f"\n(lines {start}-{end} of {len(lines)}; ask for another range with \"start\" and \"end\")" if end < len(lines) or start > 1 else ""
    head = f"{rel} (lines {start}-{end} of {len(lines)}, read from disk)"
    return f"{head}\n{body}{more}", f"### {head}\n{body}"


def find_project_file(root: str, args: dict) -> str:
    """find_project_file {"name"}: project files whose path contains `name` (case-insensitive), hidden and build
    folders skipped."""
    import os
    want = str(args.get("name") or "").strip().lower()
    if not want:
        return "Give a part of the file name, e.g. {\"name\": \"Restaurant.java\"}."
    base = Path(root).resolve()
    found, seen = [], 0
    for d, dirs, files in os.walk(base):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS)
        for f in sorted(files):
            seen += 1
            rel = str((Path(d) / f).relative_to(base))
            if not f.startswith(".") and want in rel.lower():
                found.append(rel)
        if len(found) >= 40 or seen > 20_000:
            break
    return "\n".join(found[:40]) or f"No file matching '{want}' in the project folder."


def _project_context(project: dict) -> str:
    lines = [f"STUDENT'S PROJECT FOLDER (this chat's Tutor works in it; read its files with read_project_file): {project['root']}"]
    if project.get("edited"):
        lines.append("Files the Tutor edited in the latest answer: " + ", ".join(project["edited"]))
    if project.get("read"):
        lines.append("Files the Tutor read in the latest answer: " + ", ".join(project["read"]))
    if not project.get("edited") and not project.get("read"):
        lines.append("(Which files the Tutor used is not known: find them with find_project_file.)")
    return "\n".join(lines)


# ---------------- the cards under each answer ----------------

def _cards_path(cid: str) -> Path:
    return chat_dir(cid) / "notes_log.json"


_BOOT = time.time()


def load_cards(cid: str) -> list[dict]:
    p = _cards_path(cid)
    data = read_json(p, [])
    if not isinstance(data, list):
        return []
    try:
        stale = p.stat().st_mtime < _BOOT
    except OSError:
        stale = False
    if stale:  # last written before this server started: nothing is working on these cards any more
        for c in data:
            if isinstance(c, dict) and c.get("status") in ("working", "reviewing", "fixing"):
                c.update(status="error", summary="Scaffold was restarted while the Notes agent was working. Ask again.")
    return data


def _save_card(cid: str, card: dict):
    if not chat_dir(cid).exists():
        raise ChatGone()
    cards = [c for c in load_cards(cid) if c["id"] != card["id"]] + [card]
    write_atomic(_cards_path(cid), json.dumps(cards[-200:], indent=2))
    broadcast({"type": "notes_card", "chat": cid, "card": card})


# ---------------- one agent turn ----------------

async def _agent_turn(course: str, folder: str, message: str, images: list[str], files_for_context: list[str],
                      project: dict | None = None, extra: str = "") -> tuple[str, list[str]]:
    """One reply of the agent (with its tool calls). `extra` is sent this time only and never kept in its history
    (a redo's unsaved edit). Returns (reply, excerpts of project files it read)."""
    known = _folder_files(folder)
    ctx = [f"COURSE: {course}", f"COURSE NOTES FOLDER: notes/{folder}" if folder else "COURSE NOTES FOLDER: notes/ (no course)",
           "FILES IN THIS FOLDER:\n" + ("\n".join(f"- notes/{p}" for p in known[:200]) or "(none yet)")]
    budget = 36_000
    for rel in dict.fromkeys(files_for_context):
        try:
            p = note_target(rel)
        except ValueError:
            continue
        if not p.exists():
            continue
        body = p.read_text()
        if len(body) > MAX_FILE_CHARS:
            body = _outline_and_relevant(body, message)
        if budget - len(body) < 0:
            break
        budget -= len(body)
        ctx.append(f"CURRENT CONTENT of notes/{rel}:\n{body}")
    if project:
        ctx.append(_project_context(project))
    else:
        ctx.append("(This chat has no project folder: there is no student code you can read.)")
    user = message + "\n\n" + "\n\n".join(ctx) + (f"\n\n{extra}" if extra else "")
    system = render_prompt("notes_agent", course=None if course == GENERAL else course, course_name=course)
    convo = _history_for_model(course) + [{"role": "user", "content": user, "images": images}]
    out = ""
    reads: list[str] = []
    for round_ in range(TOOL_ROUNDS):
        out = await llm.complete("notes", system, convo)
        calls = TOOL_RE.findall(out)
        if not calls or round_ == TOOL_ROUNDS - 1:
            break
        results = []
        for name, raw in calls[:4]:
            try:
                args = json.loads(raw) if raw else {}
                if name == "read_note":
                    res = _read_note_tool(args, folder)
                elif name in ("read_project_file", "find_project_file") and not project:
                    res = "This chat has no project folder: there is no student code to read."
                elif name == "read_project_file":
                    res, excerpt = read_project_file(project["root"], args)
                    if excerpt:
                        reads.append(excerpt)
                elif name == "find_project_file":
                    res = find_project_file(project["root"], args)
                else:
                    res = "Unknown tool"
            except Exception as e:
                res = f"Tool error: {e}"
            results.append(f"### {name} {raw}\n{res}")
        convo = convo + [{"role": "assistant", "content": out}, {"role": "user", "content": "TOOL RESULTS:\n" + "\n\n".join(results)}]
    # remember the gist, not the full texts (they would be re-sent on every later turn)
    _, rules, summary = plan_changes(out, folder) if out else ([], [], "")
    edited = sorted({_section_mode(p)[0] for p, _ in SECTION_RE.findall(out)} | {p for p, _ in FILE_RE.findall(out)}
                    | {m[0] for m in DELETE_RE.findall(out) + MOVE_RE.findall(out)})
    read = sorted({e.split("\n", 1)[0][4:].split(" (lines")[0] for e in reads})
    gist = (f"SUMMARY: {summary or 'nothing to add'}" + (f"\nEdited: {', '.join(edited)}" if edited else "")
            + (f"\nRead from the project: {', '.join(read)}" if read else "")
            + (f"\n(Proposed {len(rules)} rule(s); only new ones reach memory, which lists every saved rule.)" if rules else ""))
    _append_history(course, {"role": "user", "content": _condense(message)}, {"role": "assistant", "content": gist})
    return out, reads


def _reads_block(reads: list[str]) -> str:
    """The project file excerpts the agent read, newest first, deduplicated, within the reviewer's budget."""
    out, used = [], 0
    for r in reversed(list(dict.fromkeys(reads))):
        room = READS_FOR_REVIEW - used
        if len(r) > room:
            if room > 500:
                out.append(r[:room] + "\n…")
            break
        out.append(r)
        used += len(r)
    return "\n\n".join(out)


async def _review(course: str, lesson: str, changes: list[dict], request: str = "", reads: list[str] | None = None,
                  before: dict | None = None, source: str = "", own: dict[str, set[str]] | None = None) -> dict:
    parts = []
    for c in changes:
        condensed = {id(s) for s, _ in _lost(c)} - {id(s) for s, _ in _lost(c, own=own)}
        if c["new"] is None:
            parts.append(f"FILE notes/{c['path']} is removed because it was renamed (its content moved to the new name).")
            continue
        for op in c.get("ops") or []:
            if op["action"] == "moved":
                parts.append(f"FILE notes/{c['path']} · section “{op['ref']}” is MOVED, text unchanged, to after “{op['after']}”")
            else:
                a, b = _find_section(c["old"], op["ref"]) or (0, 0)
                gone = "\n".join(c["old"].split("\n")[a:b])
                parts.append(f"FILE notes/{c['path']} · section “{op['ref']}” is DELETED. Its text was:\n{gone[:8000]}")
        if c.get("ops") and not c["sections"]:
            continue
        if c["sections"]:
            for s in c["sections"]:
                new_sec = c["new"]
                mark = " · marked REPLACE: the agent says the student asked to remove or rewrite lines" if s.get("replace") else ""
                if id(s) in condensed:
                    mark += " · CONDENSED: the removed lines were written by the Notes agent earlier in this same chat"
                parts.append(f"FILE notes/{c['path']} · section “{s['heading']}” ({s['action']}{mark})\nOLD:\n{s['old'] or '(new section)'}\n"
                             f"NEW FILE CONTENT AROUND IT:\n{_around(new_sec, s['heading'])}")
        else:
            parts.append(f"FILE notes/{c['path']} ({c['action']})\nOLD:\n{c['old'][:20000] or '(new file)'}\nNEW:\n{c['new'][:20000]}")
    system = render_prompt("notes_reviewer", course=None if course == GENERAL else course)
    files = _reads_block(reads or [])
    user = (f"LESSON:\n{lesson[:12000]}\n\n"
            + (f"WHAT THE STUDENT ASKED THIS CHANGE TO DO:\n{request[:3000]}\n\n" if request else "")
            + (f"{_before_block(before)}\n\n" if before else "")
            + "PROJECT FILES THE NOTES AGENT READ (the student's real code, read from disk just now, with line numbers):\n"
            + (files or "(none: the agent read no project files, so any code in the change can only come from the lesson)")
            + (f"\n\nSOURCE MATERIAL THE TUTOR USED (course files, exam papers and command output it read for this "
               f"answer; text here counts as the real source):\n{source[:SOURCE_FOR_REVIEW]}" if source.strip() else "")
            + "\n\nCHANGES:\n" + "\n\n".join(parts))
    out = await llm.complete("reviewer", system, [{"role": "user", "content": user}])
    data = parse_json(out) or {"verdict": "approve", "issues": []}
    # memory is written by the memory updater, which the reviewer never sees: such issues cannot be fixed here
    issues = [i for i in data.get("issues") or [] if isinstance(i, dict) and "memory" not in str(i.get("file") or "").lower()]
    if data.get("verdict") == "revise" and not issues:
        data["verdict"] = "approve"
    data["issues"] = issues
    return data


def _edit_blocks(out: str) -> str:
    """The edit blocks of a reply (SECTION, FILE, RENAME), as written, without tool lines or the SUMMARY."""
    found = sorted([(m.start(), m.group(0).strip()) for rx in (SECTION_RE, FILE_RE, RENAME_RE, DELETE_RE, MOVE_RE) for m in rx.finditer(out)])
    text = "\n\n".join(b for _, b in found)
    return text if len(text) <= EDIT_FOR_REDO else text[:EDIT_FOR_REDO] + "\n… (cut)"


def _redo_extra(out: str, request: str, base: str, before_text: str = "") -> str:
    """What every redo turn carries besides the reason: the agent's own unsaved edit and the request it must meet."""
    edit = _edit_blocks(out)
    return ((f"YOUR UNSAVED EDIT (exactly what you output last time; it was NOT saved). {base}\n{edit}\n\n" if edit else "")
            + f"THE REQUEST YOUR EDIT MUST STILL SATISFY (do not drop it while fixing):\n{request[:3000]}"
            + (f"\n\n{before_text}" if before_text else ""))


def _shrunk(changes: list[dict]) -> list[dict]:
    return [c for c in changes if c["new"] is not None and c["action"] == "rewrote" and c["old"]
            and len(c["new"]) < 0.9 * len(c["old"])]


LOST_MIN = 1                 # a section edit that drops even one existing line (in a section of any size) is caught


def _norm(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip())


def _content_lines(section: str) -> list[str]:
    """The lines of a section below its heading that carry text (not blank, not table rules or lone markers)."""
    return [l for l in section.split("\n")[1:] if _norm(l) and not set(_norm(l)) <= set("-*|:> ")]


# progress markers the agent is told to replace when it moves a lesson forward: they are not content to keep
_STALE_RE = re.compile(
    r"^[\s>*_]*(?:\[!todo\][^\n]*in progress|next (?:exact )?step\b|\**final answer\**:?\s*\*?pending\b)", re.I)


def _is_stale_status(line: str) -> bool:
    return bool(_STALE_RE.search(line.strip()))


def _own_lines(cid: str) -> dict[str, set[str]]:
    """The lines the Notes agent itself added to each note from this chat. It may condense them while the chat goes on;
    a line the student changed is no longer the same line, so it stays protected."""
    own: dict[str, set[str]] = {}
    for card in load_cards(cid):
        for path, lines in (card.get("wrote") or {}).items():
            own.setdefault(path, set()).update(lines)
    return own


def _own_headings(own: dict[str, set[str]]) -> str:
    """Tells the agent which sections hold only its own text from this chat."""
    out = []
    for path, lines in own.items():
        try:
            text = note_target(path).read_text()
        except (ValueError, OSError):
            continue
        secs = _sections(text)
        names = [h.strip() for h, _ in secs]
        heads = [h.strip() if names.count(h.strip()) == 1 else f"{h.strip()} (in {_parents(text, sec)})" for h, sec in secs
                 if (body := _content_lines(sec)) and all(_norm(l) in lines or _heading_level(l) for l in body)]
        if heads:
            out.append(f"notes/{path}: " + " · ".join(heads[:20]))
    return ("\n\nSECTIONS THAT HOLD ONLY YOUR OWN TEXT FROM THIS CHAT (you may condense, merge or replace their lines):\n"
            + "\n".join(out)) if out else ""


def _current_work(own: dict[str, set[str]]) -> str:
    """The section of a long note this chat has been writing, in full. The agent only gets excerpts of long notes, and
    nobody can condense a text they see half of."""
    out = []
    for path, lines in own.items():
        try:
            text = note_target(path).read_text()
        except (ValueError, OSError):
            continue
        count = lambda sec: sum(_norm(l) in lines for l in _content_lines(sec))
        total = count("\n" + text)
        if len(text) <= MAX_FILE_CHARS or not total:
            continue
        fits = [sec for _, sec in _sections(text) if count(sec) >= 0.8 * total and len(sec) <= EDIT_FOR_REDO]
        if fits:
            sec = min(fits, key=len)
            out.append(f"notes/{path}, under {_parents(text, sec)}:\n{sec}")
    return ("\n\nTHE SECTION THIS CHAT HAS BEEN WRITING, IN FULL AS IT IS NOW:\n" + "\n\n".join(out)) if out else ""


def _lost(c: dict, include_replace: bool = False, own: dict[str, set[str]] | None = None) -> list[tuple[dict, list[str]]]:
    """Sections of a change whose existing lines are missing from the new file: [(section entry, lost lines)].
    A section the agent marked REPLACE is skipped unless include_replace, and so are its `own` lines."""
    if c.get("new") is None or not c.get("sections"):
        return []
    # compare with the sections this edit wrote, not the whole note: a line that also appears in another part of
    # the note (a repeated formula, a duplicated section) is still lost from this one
    written = [_section_in(c["new"], s.get("head") or (s.get("old") or "").split("\n", 1)[0]) for s in c["sections"]]
    have = {_norm(l) for w in written if w for l in w.split("\n")}
    # a line only re-written in the app's math style ($…$) is not lost
    out = []
    for sec in c["sections"]:
        if sec.get("replace") and not include_replace:
            continue
        body = [l for l in _content_lines(sec.get("old") or "") if not _is_stale_status(l)]
        mine = (own or {}).get(c["path"], ())
        gone = [l for l in body if _norm(l) not in have and _norm(normalize_math(l)) not in have and _norm(l) not in mine]
        if len(gone) >= LOST_MIN:
            out.append((sec, gone))
    return out


def _blocks(text: str) -> list[list[str]]:
    """The lines of a text as whole blocks: a heading, a code block, a table, a list, a paragraph."""
    out: list[list[str]] = [[]]
    fence = ""
    for line in text.strip("\n").split("\n"):
        was = fence
        fence, code = _fence_step(fence, line)
        if code:
            if not was and not re.match(r"\s*([-*+]|\d+[.)])\s", line) and not re.match(r"\s", line):
                out.append([])  # a code block inside a list stays with its list
            out[-1].append(line)
            if was and not fence and not re.match(r"\s", line):
                out.append([])
        elif _heading_level(line):
            out += [[line], []]
        elif line.strip():
            out[-1].append(line)
        else:
            out.append([])
    return [b for b in out if b]


def _merge_section(old: str, new: str, gone: list[str]) -> str:
    """The new version of a section with the lines that must stay put back where they were. A line goes back into its
    list, table or paragraph; code, formulas, and a block that is not there any more go back as a whole."""
    keep = {_norm(l) for l in gone}
    olds, news = _blocks(old), _blocks(new)
    # line up both versions, in order, so a heading or a line that repeats is matched with the right one
    a = [(b, i) for b, block in enumerate(olds) for i in range(len(block))]
    b_ = [(b, i) for b, block in enumerate(news) for i in range(len(block))]
    plain = lambda line, side: _norm(line) if re.search(r"\w", line) and not _FENCE_RE.match(line) else side
    matcher = SequenceMatcher(None, [plain(olds[b][i], "old") for b, i in a], [plain(news[b][i], "new") for b, i in b_], autojunk=False)
    at = {a[m.a + k]: b_[m.b + k] for m in matcher.get_matching_blocks() for k in range(m.size)}
    solid = lambda block: _fences(block)[0].count(True) > 0 or any("$$" in l for l in block)
    after: dict[int, list[list[str]]] = {}               # new block -> blocks that follow it
    inside: dict[tuple[int, int], list[str]] = {}        # line of a new block -> lines that follow it
    last = 0
    for b, block in enumerate(olds):
        found = [(i, at[(b, i)]) for i in range(len(block)) if (b, i) in at]
        lost = [i for i, l in enumerate(block) if _norm(l) in keep and (b, i) not in at]
        last = max([last] + [n for _, (n, _) in found])
        if not lost:
            continue
        table = block[0].lstrip("> ").startswith("|")
        home = [(i, n) for i, n in found if not solid(news[n[0]])]
        if solid(block) or not home or (table and home[0][0] != 0):
            whole = solid(block) or table or block[0].lstrip().startswith(">")
            after.setdefault(last, []).append(block if whole else [block[i] for i in lost])
            continue
        for i in lost:
            n, k = max([n for j, n in home if j < i], default=(home[0][1][0], home[0][1][1] - 1))
            if table and k == 0:
                k = 1  # below the line under the header
            inside.setdefault((n, k), []).append(block[i])
    out = []
    for n, block in enumerate(news):
        lines = list(inside.get((n, -1), []))
        for k, line in enumerate(block):
            lines += [line] + inside.get((n, k), [])
        out += [lines] + after.get(n, [])
    return "\n\n".join("\n".join(b) for b in out)


OPEN_CODE = "a code block that is never closed"


def _problems(text: str) -> list[str]:
    """What would show up broken on the page: an open code block, table rows without a header, code outside a block."""
    lines = text.split("\n")
    skip, open_ = _fences(lines)
    out = [OPEN_CODE] if open_ else []
    math = False
    for i, line in enumerate(lines):  # a formula may hold | and deep indentation
        if skip[i]:
            continue
        marks = re.sub(r"`[^`]*`", "", line).count("$$")
        was, math = math, bool(line.strip()) and math != bool(marks % 2)
        skip[i] = was or math or marks > 0
    row = lambda i: 0 <= i < len(lines) and not skip[i] and re.match(r"[>\s]*\|.*\|\s*$", lines[i])
    for i, line in enumerate(lines):
        if skip[i]:
            continue
        if row(i):
            if not row(i - 1) and not (row(i + 1) and set(lines[i + 1].strip("> \t")) <= set("|:- ") and "-" in lines[i + 1]):
                out.append(f"a table row without its table: {line.strip()[:120]}")
        elif line.strip() in ("done", "fi", "esac") or re.match(r"\s{12,}[^\s\-*+|>\d]", line):
            out.append(f"code outside a code block: {line.strip()[:120]}")
    return out


def _base(c: dict) -> str:
    """The text a change started from: the note as it was, or the one it was renamed from."""
    if not c["old"] and c.get("renamed_from"):
        try:
            return note_target(c["renamed_from"]).read_text()
        except (ValueError, OSError):
            pass
    return c["old"] or ""


def _new_problems(changes: list[dict]) -> list[tuple[dict, list[str]]]:
    """Per note, the faults this edit brings in. What was already in the note is not the agent's to judge."""
    out = []
    for c in changes:
        if c["new"] is not None and (bad := list((Counter(_problems(c["new"])) - Counter(_problems(_base(c)))).elements())):
            out.append((c, bad))
    return out


_ANSWER_RE = re.compile(r"^[>\s]*\*\*Final Answers?:?\*\*:?(.*(?:\n+.*)?)", re.I | re.M)
_EXERCISE_RE = re.compile(r"#+\s*(?:exercise|question|problem|ex|q)\b\W*\d", re.I)
_PROGRESS_RE = re.compile(r"\s*>\s*\[!todo\]\S*\s*in progress", re.I)


def _answered(section: str) -> bool:
    """Whether every Final Answer of the section (at least one) is more than a placeholder."""
    found = [m[1].strip() for m in _ANSWER_RE.finditer(section)]
    return bool(found) and all(t and not re.match(r"[*_(\s]*(?:pending|todo|not yet)\b|#|>\s*\[!todo\]|---|\*\*Final Answer", t, re.I) for t in found)


def _drop_old_markers(changes: list[dict]):
    """An exercise that got its Final Answer is finished: an "In progress" note the edit carried over is wrong."""
    for c in changes:
        if c["new"] is None:
            continue
        lines, before = c["new"].split("\n"), _sections(c["old"] or "")
        had = {_norm(l) for l in (c["old"] or "").split("\n")}
        code, _ = _fences(lines)
        exercises = [i for i in _heading_positions(lines) if _EXERCISE_RE.match(lines[i])]
        drop: set[int] = set()
        for i in exercises:
            end = _section_end(lines, i, _heading_level(lines[i]))
            if any(i < j < end for j in exercises) or not _answered("\n".join(lines[i:end])):
                continue  # the questions inside it are judged one by one
            for k in range(i, end):
                if code[k] or not _PROGRESS_RE.match(lines[k]) or _norm(lines[k]) not in had:
                    continue
                if any(h.strip() == lines[i].strip() and lines[k] in s and _answered(s) for h, s in before):
                    continue  # it stood beside an answer already: another part is still open
                j = k + 1
                while j < end and lines[j].lstrip().startswith(">"):
                    j += 1
                if j < end and not lines[j].strip() and not lines[k - 1].strip():
                    j += 1
                drop.update(range(k, j))
        if drop:
            c["new"] = "\n".join(l for i, l in enumerate(lines) if i not in drop).rstrip("\n") + "\n"


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w{3,}", text.lower()))


def _objected(changes: list[dict], issues: list[dict]) -> dict[str, set[str]]:
    """Per note, the lines this edit drops that the reviewer's lost_content points talk about."""
    said = [_words(str(i.get("fix") or "")) for i in issues if i.get("type") == "lost_content"]
    out: dict[str, set[str]] = {}
    for c in changes:
        for _, gone in _lost(c, include_replace=True):
            for l in gone:
                if (w := _words(l)) and any(len(w & s) >= 0.6 * len(w) for s in said):
                    out.setdefault(c["path"], set()).add(_norm(l))
    return out


def _still_missing(changes: list[dict], objected: dict[str, set[str]]) -> dict[str, set[str]]:
    """Of the lines the reviewer wants kept, those the corrected edit has in no wording either."""
    out: dict[str, set[str]] = {}
    for c in changes:
        if c["new"] is None or c["path"] not in objected:
            continue
        new = [_words(l) for s in c["sections"] for l in (_section_in(c["new"], s["head"]) or "").split("\n")]
        out[c["path"]] = {l for l in objected[c["path"]] if not any(len(_words(l) & n) >= 0.6 * len(_words(l)) for n in new)}
    return out


def _section_in(text: str, head_line: str) -> str | None:
    return next((sec for h, sec in _sections(text) if h.strip() == head_line.strip()), None)


def _keep_lost_lines(changes: list[dict], include_replace: bool = False, own: dict[str, set[str]] | None = None) -> int:
    """Last guard before writing: a section edit never silently deletes existing lines. The blocks that hold them go
    back into the new text. Returns how many lines were kept."""
    kept = 0
    for c in changes:
        for sec, gone in _lost(c, include_replace, own):
            head = sec["old"].split("\n", 1)[0]
            new_sec = _section_in(c["new"], head)
            if new_sec is None:
                continue
            c["new"], _, _ = apply_section(c["new"], _merge_section(sec["old"], new_sec, gone))
            sec["replace"] = False
            kept += len(gone)
    return kept


def _lost_message(lossy: list[tuple[dict, dict, list[str]]]) -> str:
    parts = []
    for c, sec, gone in lossy:
        parts.append(f"notes/{c['path']}, section {sec['old'].split(chr(10), 1)[0]}: your edit deletes these "
                     f"existing lines:\n" + "\n".join(gone) + f"\nThe section as it is now:\n{sec['old']}")
    return ("NOT SAVED: a SECTION edit replaces the whole section, and yours deletes existing lines.\n\n"
            + "\n\n".join(parts)
            + "\n\nOutput the section again keeping every existing line as it is, plus what you add. Only if the "
            "student asked to remove or rewrite those lines, output it as <<<SECTION <path> REPLACE instead. "
            "Do not repeat a RULE.")


def _before_block(before: dict) -> str:
    """The sections as they were before a card's update, for a correction of that update."""
    if not before:
        return ""
    return ("THE SECTIONS AS THEY WERE BEFORE YOUR UPDATE (the exact text your update replaced; copy from it word "
            "for word when the student wants something back):\n"
            + "\n\n".join(f"notes/{k.split('#', 1)[0]}:\n{v}" for k, v in before.items()))[:EDIT_FOR_REDO]


def _changed_on_disk(changes: list[dict]) -> set[str]:
    """Paths whose note no longer has the text these changes were planned on."""
    out = set()
    for c in changes:
        if c["new"] is None:
            continue
        try:
            p = note_target(c["path"])
            now = p.read_text() if p.exists() else ""
        except (ValueError, OSError):
            continue
        if now != c["old"]:
            out.add(c["path"])
    return out


def _replan(out: str, folder: str, restructure: bool = False) -> list[dict]:
    """The same reply applied to the notes as they are now (section edits land in the current text)."""
    changes, _, _ = plan_changes(out, folder, restructure)
    return [c for c in changes if c not in _shrunk(changes)]


def _conflicts(planned: list[dict], fresh: list[dict], moved: set[str]) -> list[str]:
    """Edited notes where re-applying is not safe: a full rewrite, or a section the student also edited."""
    before = {c["path"]: [s["old"] for s in c["sections"]] for c in planned}
    return [c["path"] for c in fresh if c["path"] in moved and c["new"] is not None
            and (c["action"] in ("rewrote", "renamed") or not c["sections"] or [s["old"] for s in c["sections"]] != before.get(c["path"])
                 )]


def _resolve_note(path: str, folder: str) -> str | None:
    """The note the agent means: its path as given, else inside the course folder, else the only note with that
    file name. None when there is no such note."""
    rel = _rel(str(path or ""))
    rel = rel if rel.endswith(".md") else rel + ".md"
    tries = [rel] + ([f"{folder.rstrip('/')}/{rel}"] if folder and not rel.startswith(folder.rstrip("/") + "/") else [])
    for t in tries:
        try:
            if note_target(t).is_file():
                return t
        except ValueError:
            continue
    name = rel.rsplit("/", 1)[-1].lower()
    same = [n["path"] for n in notes_tree() if n["path"].rsplit("/", 1)[-1].lower() == name]
    inside = [x for x in same if folder and x.startswith(folder.rstrip("/") + "/")]
    pick = inside or same
    return pick[0] if len(pick) == 1 else None


def _read_note_tool(args: dict, folder: str = "") -> str:
    rel = _resolve_note(args.get("path", ""), folder)
    if not rel:
        files = _folder_files(folder)
        return (f"No note '{args.get('path')}'. Give the path inside the notes folder, e.g. "
                f"\"{files[0] if files else 'Course/Note.md'}\". Notes in this course folder:\n"
                + ("\n".join(files[:60]) or "(none)"))
    text = note_target(rel).read_text()
    heading = (args.get("heading") or "").strip()
    if heading:
        spans = _spans(text, _ref(heading))
        if len(spans) == 1:
            return "\n".join(text.split("\n")[slice(*spans[0][:2])])
        want = _ref(heading)
        same = [sec for h, sec in _sections(text) if len(want) == 1 and _heading_text(h) == _heading_text(want[0])]
        same = same or ["\n".join(text.split("\n")[a:b]) for a, b, _ in spans]
        if len(same) == 1:
            return same[0]
        if same:
            return (f"'{heading}' appears {len(same)} times in that note. Ask again with its parents, as in "
                    "\"## <exam> > ### <exercise>\". It is under:\n" + "\n".join(_parents(text, sec) for sec in same))
        return f"No heading '{args.get('heading')}' in that note. Its outline:\n" + "\n".join(h for h, _ in _sections(text))
    if len(text) > 40_000:
        return (text[:40_000] + "\n\n(the note continues; ask for one section with {\"path\": ..., \"heading\": ...})")
    return text


def _sections(text: str) -> list[tuple[str, str]]:
    """(heading line, full section text) for every heading, outside code blocks."""
    lines = text.split("\n")
    heads = _heading_positions(lines)
    out = []
    for k, i in enumerate(heads):
        lvl = _heading_level(lines[i])
        end = next((j for j in heads[k + 1:] if _heading_level(lines[j]) <= lvl), len(lines))
        out.append((lines[i], "\n".join(lines[i:end])))
    return out


def _outline_and_relevant(body: str, message: str) -> str:
    """A long note as its outline plus the few sections that share the most words with this lesson.
    The agent can still read any section in full with read_note."""
    words = {w for w in re.findall(r"[a-zA-Z]{4,}", message.lower())}
    outline = "\n".join(h for h, _ in _sections(body))
    picked, used = [], 0
    for h, sec in _sections(body):
        # a short top-level section with no subsections (a "# Memorize" or "# Summary" list) is always given in full:
        # the agent adds to it after almost every lesson, and a SECTION edit of it replaces all of it
        if _heading_level(h) == 1 and not any(_heading_level(l) for l in sec.split("\n")[1:]) and len(sec) <= TOP_SECTION_MAX:
            picked.append(sec)
            used += len(sec)
    scored = []
    for h, sec in _sections(body):
        if _heading_level(h) <= 1 or len(sec) > SECTION_BUDGET:
            continue
        score = len(words & set(re.findall(r"[a-zA-Z]{4,}", sec.lower())))
        if score:
            scored.append((score, h, sec))
    for score, h, sec in sorted(scored, key=lambda x: -x[0]):
        if used + len(sec) > SECTION_BUDGET or any(sec in p for p in picked):
            continue
        picked.append(sec)
        used += len(sec)
    return (f"(long note, {len(body)} characters: here is its outline and the sections most related to this lesson. "
            f"A SECTION edit replaces the whole section: before editing a section that is not shown here in full, "
            f"read it with read_note {{\"path\": ..., \"heading\": ...}}.)\nOUTLINE:\n{outline}\n\n"
            + "\n\n".join(f"----- excerpt {n}, from under {_parents(body, sec)} (not connected to the excerpt before it) -----\n{sec}"
                          for n, sec in enumerate(picked, 1)))


def _parents(body: str, sec: str) -> str:
    """The headings a section sits under, e.g. “# Lab Sessions”."""
    stack: list[str] = []
    for h, s in _sections(body):
        level = _heading_level(h)
        stack = [x for x in stack if _heading_level(x) < level]
        if s == sec:
            break
        stack.append(h.strip())
    return "“" + " > ".join(stack) + "”" if stack else "the top of the note"


def _around(text: str, heading: str) -> str:
    i = text.find(heading)
    if i < 0:
        return text[-6000:]
    size = max((len(s) for h, s in _sections(text) if _heading_text(h) == _heading_text(heading)), default=0)
    end = i + min(max(8000, size + 200), 30_000)
    return text[max(0, i - 200): end] + ("\n(… the note goes on; the app cut it here)" if end < len(text) else "")


async def _process(cid: str, card: dict, course: str, folder: str, message: str, images: list[str],
                   context_files: list[str], lesson: str, request: str = "", project: dict | None = None,
                   before: dict | None = None):
    """`request` is what the student asked for (or "record this lesson"): every redo turn must still meet it, and
    the reviewer checks it. `project` is the chat's Codex project folder, readable by the agent."""
    settings = load_settings()
    request = request or "Record in the notes what this lesson taught (see NEW LESSON)."
    own = _own_lines(cid)
    context = lambda: _before_block(before or {}) + _current_work(own)  # read again for every turn: the student may edit
    restructure = message.startswith(("STUDENT FEEDBACK", "STUDENT REQUEST"))
    try:
        source = (_assistant_at(cid, card.get("msg_ts")) or {}).get("source") or ""
    except Exception:
        source = ""
    out, reads = await _agent_turn(course, folder, message, images, context_files, project, context())
    unclear = _unclear(out, folder, restructure)
    if unclear:
        card.update(status="fixing")
        _save_card(cid, card)
        out, more = await _agent_turn(
            course, folder, "NOT SAVED: these headings appear more than once in the note, or not at all, so it is not clear "
            "which section you mean: " + "; ".join(f"notes/{p}: {h}" for p, h in unclear)
            + ". Name the section with its parents on the first line, as in `### Exercise 7 (5 pts) > #### Solution`, "
            "and output all your edits again. Do not repeat a RULE.",
            [], sorted({p for p, _ in unclear}), project, _redo_extra(out, request, "Keep its content:", context()))
        reads += more
    changes, rules, summary = plan_changes(out, folder, restructure)
    src = out  # the reply `changes` was planned from
    objected: dict[str, set[str]] = {}  # lines the reviewer wants kept
    replace_ok = True  # REPLACE edits may delete lines, unless the reviewer flagged lost content
    shrunk = _shrunk(changes)
    if shrunk:
        # a full rewrite that makes an existing note shorter probably dropped content: never save it as is
        card.update(status="fixing")
        _save_card(cid, card)
        out, more = await _agent_turn(
            course, folder, "NOT SAVED: your full rewrite would make these notes shorter, so content would be lost: "
            + "; ".join(f"notes/{c['path']} ({len(c['old'])} → {len(c['new'])} characters)" for c in shrunk)
            + ". Keep every existing line. Use SECTION edits for what changed, and output your edits again. Do not repeat a RULE.",
            [], [c["path"] for c in shrunk], project,
            _redo_extra(out, request, "Keep its new content, but as SECTION edits that keep every existing line:", context()))
        reads += more
        changes, rules2, summary2 = plan_changes(out, folder, restructure)
        src = out
        rules, summary = rules + rules2, summary2 or summary
        changes = [c for c in changes if c not in _shrunk(changes)]  # still shrinking: drop it rather than lose text
    lossy = [(c, sec, gone) for c in changes for sec, gone in _lost(c, own=own)]
    if lossy:
        # a section edit that deletes existing lines without saying so (REPLACE) is sent back once with those lines
        card.update(status="fixing")
        _save_card(cid, card)
        out, more = await _agent_turn(
            course, folder, _lost_message(lossy), [], sorted({c["path"] for c, _, _ in lossy}), project,
            _redo_extra(out, request, "Keep what it adds:", context()))
        reads += more
        changes2, rules2, summary2 = plan_changes(out, folder, restructure)
        changes2 = [c for c in changes2 if c not in _shrunk(changes2)]
        if changes2:
            changes, src, summary = changes2, out, summary2 or summary
        rules += rules2
    if changes and settings.get("review_notes", True):
        card.update(status="reviewing")
        _save_card(cid, card)
        verdict = await _review(course, lesson, changes, request, reads, before, source, own)
        issues = [i for i in verdict.get("issues") or [] if isinstance(i, dict)]
        card["review"] = {"verdict": verdict.get("verdict"), "issues": issues}
        if verdict.get("verdict") == "revise" and issues:
            card.update(status="fixing")
            _save_card(cid, card)
            fb = "\n".join(f"- notes/{_rel(str(i.get('file') or ''))}: [{i.get('type')}] {i.get('fix', '')}" for i in issues)
            out, more = await _agent_turn(
                course, folder, "NOTES REVIEWER: your last edit was NOT saved yet. Fix these points in it (output the full "
                "corrected edits again; do not repeat a RULE):\n" + fb, [], [c["path"] for c in changes], project,
                _redo_extra(out, request, "Correct this edit; do not start again from the note on disk, which does not "
                            "have it:", context()))
            reads += more
            changes2, rules2, summary2 = plan_changes(out, folder, restructure)
            changes2 = [c for c in changes2 if c not in _shrunk(changes2)]
            objected = _objected(changes, issues)
            if changes2:
                # one review round only: a second one rarely settled anything and doubled the waiting time.
                # The corrected edit is saved; if the reviewer had flagged lost content, no REPLACE may delete lines.
                changes, summary, src = changes2, summary2 or summary, out
                card["review"]["fixed"] = True
                if any(i.get("type") == "lost_content" for i in issues):
                    replace_ok = False
                    restructure = False  # nor may a section the reviewer wants kept be moved or deleted
                    changes = _replan(out, folder)
            rules += rules2
    broken = _new_problems(changes)
    if broken:
        card.update(status="fixing")
        _save_card(cid, card)
        out, more = await _agent_turn(
            course, folder, "NOT SAVED: your edit would show up broken on the page:\n"
            + "\n".join(f"- notes/{c['path']}: {p}" for c, bad in broken for p in bad[:8])
            + "\nOutput the full corrected edits again. Do not repeat a RULE.", [], sorted({c["path"] for c, _ in broken}),
            project, _redo_extra(out, request, "Keep its content and correct its layout:", context()))
        reads += more
        changes2, rules2, summary2 = plan_changes(out, folder, restructure)
        changes2 = [c for c in changes2 if c not in _shrunk(changes2)]
        if changes2 and sum(len(b) for _, b in _new_problems(changes2)) < sum(len(b) for _, b in broken):
            changes, summary, src = changes2, summary2 or summary, out
        rules += rules2
    moved = _changed_on_disk(changes)
    if moved:
        # the student edited a note while the agent was working: never write the old text back over their edit
        fresh = _replan(src, folder, restructure)
        conflict = _conflicts(changes, fresh, moved)
        if conflict:
            card.update(status="fixing")
            _save_card(cid, card)
            out, _ = await _agent_turn(
                course, folder, "NOT SAVED: the student edited these notes while you were working: "
                + ", ".join(f"notes/{p}" for p in conflict) + ". Their current content is below. Keep the "
                "student's edits and output your edits for these files again, based on the current content. Do not repeat a RULE.",
                [], conflict, project,
                _redo_extra(src, request, "Re-apply what it adds on top of the student's current content (their edits win):",
                            context()))
            redo, rules2, summary2 = plan_changes(out, folder, restructure)  # planned and written without a pause: nothing can change in between
            redo = [c for c in redo if c not in _shrunk(redo)]
            rules, summary = rules + rules2, summary2 or summary
            done = {c["path"] for c in redo}
            fresh = [c for c in _replan(src, folder, restructure) if c["path"] not in done and c["path"] not in conflict] + redo
        changes = fresh
    # last guard: existing lines are never deleted silently (a REPLACE the reviewer still calls lost content neither)
    missing = _still_missing(changes, objected)
    kept = _keep_lost_lines(changes, include_replace=not replace_ok, own={p: ls - missing.get(p, set()) for p, ls in own.items()})
    _drop_old_markers(changes)
    broken = [(c, bad) for c, bad in _new_problems(changes) if OPEN_CODE in bad]
    if broken:  # rather no update than a note that is code from here to its end
        changes = [c for c in changes if not any(c is b for b, _ in broken)]
        names = ", ".join(c["path"] for c, _ in broken)
        if not any(c["new"] is not None for c in changes):
            raise ValueError(f"The update of {names} was not saved: it would have left a code block open. The note is as it was before.")
        summary = f"{summary or 'Updated notes'} (not saved: {names}, a code block was left open)"
    if kept:
        summary = f"{summary or 'Updated notes'} (kept {kept} existing line(s) the edit would have deleted)"
    undo = card.get("undo") or {}
    written = []
    for c in sorted(changes, key=lambda c: c["new"] is None):  # write the new name before removing the old one
        if c["new"] is None:
            try:
                p = note_target(c["path"])
                if p.exists() and any(w.get("from") == c["path"] for w in written):
                    p.unlink()
            except (ValueError, OSError):
                pass
            continue
        had = {_norm(l) for l in _base(c).split("\n")}
        added = {_norm(l) for l in normalize_math(c["new"]).split("\n")} - had
        wrote = card.setdefault("wrote", {})
        wrote[c["path"]] = sorted(set(wrote.get(c["path"], [])) | added)
        write_note(c["path"], c["new"])
        whole = f"{c['path']}#"
        if c.get("ops") or whole in undo:
            mine = {k: undo.pop(k) for k in [k for k in undo if k.split("#", 1)[0] == c["path"]]}
            first = mine[whole]["before"] if whole in mine else undo_changes(mine)[0].get(c["path"], c["old"])
            undo[whole] = {"before": first, "after": normalize_math(c["new"])}
        for sec in [] if whole in undo else c["sections"]:
            head = sec.get("head") or (sec["old"] or "").split("\n", 1)[0] or None
            after = _section_in(c["new"], head) if head else None
            if head and after is not None and len(after) + len(sec["old"] or "") <= UNDO_MAX:
                # first text wins: Undo goes back to before the first update of this card, even after corrections
                prev = undo.get(f"{c['path']}#{head}")
                undo[f"{c['path']}#{head}"] = {"before": prev["before"] if prev else sec["old"], "after": after}
        written.append({"path": c["path"], "action": c["action"], **({"from": c["renamed_from"]} if c.get("renamed_from") else {}),
                        "sections": [{"heading": s["heading"], "action": s["action"]} for s in (c.get("ops") or []) + c["sections"]]})
    rules = _save_rules(course, rules)
    if undo:
        card["undo"] = undo
    card.update(status="done" if written else "nothing", files=written, summary=summary or ("Updated notes" if written else "Nothing new to add"),
                rules=card.get("rules", []) + rules, finished=time.time())
    _save_card(cid, card)
    if written:
        meta = load_meta(cid)
        meta["notes_touched"] = list(dict.fromkeys((meta.get("notes_touched") or []) + [w["path"] for w in written]))
        save_meta(meta)
        broadcast({"type": "notes", "paths": [w["path"] for w in written], "chat": cid})
    if rules:
        broadcast({"type": "memory", "summary": f"{course}: notes rule saved", "chat": cid})
    _spawn(_refresh_summary(course))


async def after_answer(cid: str, user_msg: dict, asst: dict):
    """Called after every reviewed tutor answer (when auto-notes is on)."""
    meta = load_meta(cid)
    course = course_of(meta)
    folder = course_folder(course)
    card = {"id": uuid.uuid4().hex[:10], "msg_ts": asst.get("ts"), "status": "working", "course": course,
            "folder": folder, "files": [], "summary": "", "corrections": [], "started": time.time()}
    lock = _locks.setdefault(course, asyncio.Lock())
    try:
        _save_card(cid, card)
        async with lock:
            touched = [p for p in (meta.get("notes_touched") or []) if not folder or p.startswith(folder + "/")][-3:]
            summary = read_summary(cid)
            message = (f"NEW LESSON from the chat “{meta.get('title') or 'untitled'}”"
                       + (f" (started from the plan task: {meta['task']})" if meta.get("task") else "")
                       + f"\n\nSTUDENT: {(user_msg.get('model_content') or user_msg.get('content') or '')[:8000]}"
                       + f"\n\nTUTOR (reviewed answer the student saw): {asst['content']}"
                       + (f"\n\nWHAT THIS CHAT COVERED BEFORE (summary): {summary[:4000]}" if summary else "")
                       + _own_headings(_own_lines(cid)))
            lesson = f"STUDENT: {user_msg.get('content', '')[:6000]}\n\nTUTOR: {asst['content']}"
            request = ("Record in the notes what this lesson taught (if it is worth noting). The student's message was: "
                       + (user_msg.get("content") or "")[:2000])
            await _process(cid, card, course, folder, message, user_msg.get("image_paths") or [], touched, lesson,
                           request, project_of(meta, asst))
    except ChatGone:
        pass
    except Exception as e:
        card.update(status="error", summary=str(e)[:300])
        try:
            _save_card(cid, card)
        except Exception:
            pass


def undo_changes(undo: dict) -> tuple[dict[str, str], list[str]]:
    """The notes with every section of a card put back as it was before the card's update. A section changed since
    (by the student or a later update) is left alone. Returns ({path: new text}, skipped "path · heading")."""
    texts: dict[str, str] = {}
    skipped = []
    for key, rec in undo.items():
        path, head = key.split("#", 1)
        try:
            p = note_target(path)
        except ValueError:
            continue
        text = texts.get(path) if path in texts else (p.read_text() if p.exists() else None)
        if text is None:
            skipped.append(f"{path} · {head.lstrip('# ')}")
            continue
        if not head:  # the whole note: the update moved or deleted a section
            if text == rec["after"]:
                texts[path] = rec["before"]
            else:
                skipped.append(f"{path} · ")
            continue
        now = _section_in(text, head)
        if now is None or now.strip("\n") != rec["after"].strip("\n"):
            skipped.append(f"{path} · {head.lstrip('# ')}")
            continue
        if rec["before"]:
            text, _, _ = apply_section(text, rec["before"])
        else:  # the update added this section: remove it
            lines = text.split("\n")
            i = next(k for k, l in enumerate(lines) if l.strip() == head.strip())
            n = len(now.strip("\n").split("\n"))
            text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines[:i] + lines[i + n:])).rstrip("\n") + "\n"
        texts[path] = text
    return texts, skipped


@router.post("/api/chats/{cid}/notes/{card_id}/undo")
async def notes_undo(cid: str, card_id: str):
    """Put the sections a notes update changed back as they were before it."""
    card = next((c for c in load_cards(cid) if c["id"] == card_id), None)
    if not card:
        raise HTTPException(404, "That notes update was not found.")
    if card["status"] in ("working", "reviewing", "fixing"):
        raise HTTPException(409, "The Notes agent is still working on this. One moment.")
    if not card.get("undo"):
        raise HTTPException(400, "This update has nothing to undo.")
    lock = _locks.setdefault(card["course"], asyncio.Lock())
    async with lock:
        texts, skipped = undo_changes(card["undo"])
        for path, text in texts.items():
            write_note(path, text)
    card["undo"] = {k: v for k, v in card["undo"].items()
                    if f"{k.split('#', 1)[0]} · {k.split('#', 1)[1].lstrip('# ')}" in skipped}
    card.update(status="undone" if not card["undo"] else card["status"],
                summary=("Undone: the notes are back as they were before this update." if not skipped else
                         "Partly undone. Changed since, so left as is: " + ", ".join(skipped)))
    _save_card(cid, card)
    if texts:
        broadcast({"type": "notes", "paths": list(texts), "chat": cid})
    return card


@router.post("/api/chats/{cid}/notes/{card_id}/feedback")
async def notes_feedback(cid: str, card_id: str, body: dict = Body(...)):
    """The student corrects a notes update: the agent fixes the note and may save a lasting rule."""
    text = (body.get("text") or "").strip()
    remember = bool(body.get("remember"))
    if not text:
        raise HTTPException(400, "Write what should change.")
    card = next((c for c in load_cards(cid) if c["id"] == card_id), None)
    if not card:
        raise HTTPException(404, "That notes update was not found.")
    if card["status"] in ("working", "reviewing", "fixing"):
        raise HTTPException(409, "The Notes agent is still working on this. One moment.")
    card["corrections"] = card.get("corrections", []) + [{"text": text, "ts": time.time()}]
    card.update(status="working")
    _save_card(cid, card)

    async def run():
        course, folder = card["course"], card["folder"]
        lock = _locks.setdefault(course, asyncio.Lock())
        try:
            async with lock:
                files = [f["path"] for f in card.get("files") or []]
                message = (f"STUDENT FEEDBACK on your notes update ({', '.join(files) or 'nothing was saved'}): {text}\n"
                           "Apply it to the notes now. "
                           + ("The student also asked to save this to memory; that is done separately, so write no RULE."
                              if remember else
                              "Save a RULE only if this message itself states a new lasting preference for all of this "
                              "course's notes that is not already in the Notes style rules in memory."))
                try:
                    project = project_of(load_meta(cid), _assistant_at(cid, card.get("msg_ts")))
                except Exception:
                    project = None
                before = {k: v["before"] for k, v in (card.get("undo") or {}).items() if v.get("before")}
                await _process(cid, card, course, folder, message, [], files, f"STUDENT FEEDBACK ON THE NOTES: {text}",
                               text, project, before)
        except Exception as e:
            card.update(status="error", summary=str(e)[:300])
            _save_card(cid, card)
    _spawn(run())
    if remember:
        from .chat import remember as save_to_memory

        async def mem():
            res = await save_to_memory(cid, text, f"(The student is correcting the Notes agent's update of the course "
                                                  f"notes: {card.get('summary') or ''})")
            card["memory"] = res["message"]  # the same dict the Notes agent saves, so neither save loses the other's
            try:
                _save_card(cid, card)
            except ChatGone:
                pass
        _spawn(mem())
    return card


async def direct_request(cid: str, text: str) -> dict:
    """/notes <request>: ask the course's Notes agent for something specific, right now."""
    from .chat import load_messages
    meta = load_meta(cid)
    course = course_of(meta)
    folder = course_folder(course)
    msgs = [m for m in load_messages(cid) if m.get("role") == "assistant"]
    card = {"id": uuid.uuid4().hex[:10], "msg_ts": msgs[-1]["ts"] if msgs else None, "status": "working", "course": course,
            "folder": folder, "files": [], "summary": "", "corrections": [{"text": text, "ts": time.time()}],
            "started": time.time()}
    _save_card(cid, card)

    async def run():
        lock = _locks.setdefault(course, asyncio.Lock())
        try:
            async with lock:
                touched = [p for p in (meta.get("notes_touched") or []) if not folder or p.startswith(folder + "/")][-3:]
                last = msgs[-1]["content"] if msgs else ""
                message = (f"STUDENT REQUEST from the chat “{meta.get('title') or 'untitled'}”: {text}\n\n"
                           + (f"LAST TUTOR ANSWER IN THAT CHAT: {last[:8000]}\n\n" if last else "")
                           + (f"CHAT SUMMARY: {read_summary(cid)[:4000]}" if read_summary(cid) else ""))
                await _process(cid, card, course, folder, message, [], touched, f"STUDENT REQUEST: {text}\n\nTUTOR: {last[:6000]}",
                               text, project_of(meta, msgs[-1] if msgs else None))
        except Exception as e:
            card.update(status="error", summary=str(e)[:300])
            _save_card(cid, card)
    _spawn(run())
    return card


__all__ = ["after_answer", "load_cards", "apply_section", "plan_changes"]
