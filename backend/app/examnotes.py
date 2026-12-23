"""Puts a marked exam question into the student's own past-exam note. No model writes here: the question, its images and
the official solution were prepared once and checked, and the only new text is the one-line lesson of the marking.

Optional files in workspace/exam-notes/*.json:
  {"note": "<Course>/<Past exams>.md", "images_folder": "Images",
   "questions": {practice key: {"exam": "<heading text of the paper>", "exercise": 5, "points": 2,
                                "question": markdown, "solution": markdown, "images": ["name.png"]}}}
The images are in workspace/exam-notes/images. "question" may be missing when the note already has the question.

The note has "## <paper>" with "### Exercise <n> (<points> pts)" and "#### Solution" below it. save() only ever adds text:
  - the exercise is missing: the question and the official solution, at its place in the paper
  - its solution is still empty: the official solution
  - always: the lesson, as one "*Self-Reflect Note*" line at the top of the solution
When the note does not look as expected, nothing is written and the student is told why."""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import time

from .config import WORKSPACE, load_settings, notes_dir, read_json, write_atomic
from .files import note_target

LESSON = "*Self-Reflect Note*"
KEEP = 20          # copies of a note from before an update
LESSON_CHARS = 400
_FENCE = re.compile(r"^\s*(`{3,}(?=[^`]*$)|~{3,})(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


class Refused(Exception):
    """The note was left as it is. The message is shown to the student."""


def _folder():
    return WORKSPACE / "exam-notes"


def find(key: str) -> dict | None:
    """The prepared entry of a practice question, with the note it belongs to."""
    for p in sorted(_folder().glob("*.json")):
        pack = read_json(p)
        q = (pack.get("questions") or {}).get(key) if isinstance(pack, dict) else None
        if isinstance(q, dict) and pack.get("note") and q.get("exam") and isinstance(q.get("exercise"), int):
            return {"images_folder": "", "points": None, "question": "", "solution": "", "images": [], **q,
                    "note": pack["note"], **({"images_folder": pack["images_folder"]} if pack.get("images_folder") else {})}
    return None


# ---------------- reading the note ----------------

def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line, level, text) of every heading outside code blocks."""
    out, fence = [], ""
    for i, line in enumerate(lines):
        if m := _FENCE.match(line):
            if not fence:
                fence = m[1]
            elif m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip():
                fence = ""
        elif not fence and (h := _HEADING.match(line)):
            out.append((i, len(h[1]), h[2]))
    return out


def _end(heads, start: int, level: int, total: int) -> int:
    return next((i for i, l, _ in heads if i > start and l <= level), total)


def _number(text: str) -> int | None:
    m = re.match(r"Exercise\s+(\d+)\b", text, re.I)
    return int(m[1]) if m else None


def _exam(lines, heads, exam: str) -> tuple[int, int] | None:
    """The lines of the paper. A note where it cannot be found for sure is refused."""
    found = [i for i, l, t in heads if l == 2 and t == exam]
    if len(found) > 1:
        raise Refused(f"“{exam}” is in the note twice, so I don't know which one to use.")
    if not found:
        if any(re.match(rf"\s*##\s+{re.escape(exam)}\s*$", line) for line in lines):
            raise Refused(f"“{exam}” is inside a code block. A ``` before it is probably not closed.")
        return None
    return found[0], _end(heads, found[0], 2, len(lines))


def _exercise(heads, exam: tuple[int, int], n: int) -> tuple[int, int] | None:
    found = [i for i, l, t in heads if exam[0] < i < exam[1] and l == 3 and _number(t) == n]
    if len(found) > 1:
        raise Refused(f"Exercise {n} is in this paper twice, so I don't know which one to use.")
    return (found[0], _end(heads, found[0], 3, exam[1])) if found else None


def _solution(heads, ex: tuple[int, int]) -> tuple[int, int] | None:
    i = next((i for i, l, t in heads if ex[0] < i < ex[1] and l == 4 and t.lower().startswith("solution")), None)
    return (i, ex[1]) if i is not None else None


def _empty(lines: list[str]) -> bool:
    """Whether a solution has no content yet: nothing, or only its labels and an empty code block."""
    rest = re.sub(r"(?m)^[ \t]*(`{3,}|~{3,})[ \t]*\w*[ \t]*$", "", "\n".join(lines))
    return not re.sub(r"(?i)final answer", "", rest).strip(" \t\r\n*_:.-")


def _one_line(lesson) -> str:
    return " ".join(str(lesson or "").split())[:LESSON_CHARS].strip()


def _lesson_line(lesson: str) -> str:
    today = dt.date.today()
    return f"{LESSON} ({today.day} {today:%b}): {lesson}"


# ---------------- the change ----------------

def _block(text: str) -> list[str]:
    return text.strip("\n").split("\n") if text.strip() else []


def add(text: str, q: dict, lesson: str = "") -> tuple[str, list[str]]:
    """(the new note, what was added: "question", "solution", "lesson"). Pure, so it can be tested on any note."""
    lines, n, did = text.split("\n"), q["exercise"], []
    heads = _headings(lines)
    exam = _exam(lines, heads, q["exam"])
    ex = _exercise(heads, exam, n) if exam else None
    lesson = _one_line(lesson)
    top = [_lesson_line(lesson)] if lesson else []
    if not ex:
        if not q["question"].strip():
            raise Refused(f"Exercise {n} is not in “{q['exam']}” in your note, and its text was not prepared.")
        points = f" ({q['points']:g} pts)" if q["points"] else ""
        new = [f"### Exercise {n}{points}", *_block(q["question"]), "#### Solution", *top, *_block(q["solution"])]
        did = ["question", *(["solution"] if q["solution"].strip() else []), *(["lesson"] if top else [])]
        if exam:  # before the first exercise with a higher number, else at the end of the paper
            at = next((i for i, l, t in heads if exam[0] < i < exam[1] and l == 3 and (_number(t) or 0) > n), exam[1])
        else:
            at, new = len(lines), [f"## {q['exam']}", *new]
        if at == len(lines):  # the end of the file: keep its last line break last
            while at and not lines[at - 1].strip():
                at -= 1
        return "\n".join([*lines[:at], *new, *(lines[at:] or [""])]), did
    sol = _solution(heads, ex)
    if not sol:
        if any(l.strip() for l in lines[ex[0] + 1:ex[1]]) or not q["solution"].strip():
            raise Refused(f"Exercise {n} has no “#### Solution” heading in your note.")
        raise Refused(f"Exercise {n} is empty in your note. Delete its heading and it will be added.")
    body = lines[sol[0] + 1:sol[1]]
    kept = [l for l in body if l.startswith(LESSON)]
    if q["solution"].strip() and _empty([l for l in body if not l.startswith(LESSON)]):
        filled = len("\n".join(body).rstrip().split("\n")) if any(l.strip() for l in body) else 0
        body, did = [*kept, *_block(q["solution"]), *body[filled:]], ["solution"]  # the empty lines at its end stay
    if lesson and not any(lesson in l for l in kept):
        at = next((i for i, l in enumerate(body) if l.strip() and not l.startswith(LESSON)), len(body))
        at = max((i + 1 for i, l in enumerate(body[:at]) if l.startswith(LESSON)), default=0)
        gap = [""] if at < len(body) and body[at].lstrip().startswith("|") else []  # a table needs an empty line before it
        body, did = [*body[:at], *top, *gap, *body[at:]], [*did, "lesson"]
    return "\n".join([*lines[:sol[0] + 1], *body, *lines[sol[1]:]]), did


def _broken(old: str, new: str, q: dict) -> bool:
    """Whether the headings are not exactly the old ones plus ours. That happens when a code block in the note is not
    closed: what comes after it, our text included, would be shown as code."""
    count = lambda text: [(l, t) for _, l, t in _headings(text.split("\n"))]  # noqa: E731
    before, after = count(old), count(new)
    for h in before:
        if h not in after:
            return True
        after.remove(h)
    ours = [(2, q["exam"]), (4, "Solution")]
    return any(h not in ours and not (h[0] == 3 and _number(h[1]) == q["exercise"]) for h in after) or not _section(new, q)


def _lost(old: str, new: str) -> bool:
    """Whether a line with content of the old note is missing or out of order in the new one."""
    rest = iter(new.split("\n"))
    label = re.compile(r"\s*(`{3,}|~{3,})\s*\w*\s*|[\s*_]*final answer[\s*_:]*", re.I)  # what an empty solution may consist of
    return any(line not in rest for line in old.split("\n") if line.strip() and not label.fullmatch(line))


def _section(text: str, q: dict) -> str | None:
    lines = text.split("\n")
    heads = _headings(lines)
    exam = _exam(lines, heads, q["exam"])
    ex = _exercise(heads, exam, q["exercise"]) if exam else None
    return "\n".join(lines[ex[0]:ex[1]]) if ex else None


# ---------------- files ----------------

def _read(note: str) -> tuple:
    try:
        path = note_target(note)
        return path, path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise Refused(f"The note “{note}” is not in your notes folder.")
    except (OSError, ValueError) as e:
        raise Refused(f"The note “{note}” could not be read ({e.__class__.__name__}).")


def _backup(path, text: str):
    folder = WORKSPACE / "backups" / "exam-notes"
    write_atomic(folder / f"{path.stem} {time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}.md", text)
    for old in sorted(folder.glob(f"{path.stem} *.md"))[:-KEEP]:
        old.unlink(missing_ok=True)


def _copy_images(q: dict):
    root = notes_dir()
    folder = (root / q["images_folder"]).resolve()
    if folder != root and root not in folder.parents:
        raise Refused("The images folder is outside your notes folder.")
    todo = []
    for name in q["images"]:
        source, target = _folder() / "images" / name, folder / name
        if name != os.path.basename(name) or not source.is_file():
            raise Refused(f"The prepared image {name} is missing.")
        if not target.exists():
            todo.append((source, target))
        elif target.read_bytes() != source.read_bytes():
            raise Refused(f"Your notes already have a different image called {name}.")
    folder.mkdir(parents=True, exist_ok=True)
    for source, target in todo:
        tmp = target.with_name(f".{target.name}.tmp")
        shutil.copyfile(source, tmp)
        os.replace(tmp, target)


def _write(q: dict, change) -> tuple[str, str, object]:
    """Apply `change(text) -> (new text, result)` to the note. An edit made in another app in the meantime is never overwritten."""
    for _ in range(5):
        path, old = _read(q["note"])
        new, result = change(old)
        if new == old:
            return old, new, result
        _backup(path, old)
        if _read(q["note"])[1] == old:
            write_atomic(path, new)
            return old, new, result
    raise Refused("The note keeps changing in another app. Try again in a moment.")


def _safe(action) -> dict:
    """A note that could not be written never costs the student their marking."""
    try:
        return action()
    except Refused as e:
        return {"status": "error", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "message": f"Your note could not be updated ({e.__class__.__name__})."}


def lessons(key: str) -> list[str]:
    """The lessons already written for this question, so the marking does not repeat one."""
    try:
        q = find(key)
        return [l for l in (_section(_read(q["note"])[1], q) or "").split("\n") if l.startswith(LESSON)] if q else []
    except Exception:  # noqa: BLE001
        return []


def save(key: str, lesson: str = "") -> dict | None:
    """Update the note after `key` was marked. None when nothing was prepared for it, or automatic notes are off.
    {"status": saved | same | error, "path", "where", "did", "message", "undo"}"""
    q = find(key)
    if not q or not load_settings().get("auto_notes"):
        return None

    def change(text):
        new, did = add(text, q, lesson)
        if _lost(text, new):
            raise Refused("The update would have changed your own text, so it was not saved.")
        if did and _broken(text, new, q):
            raise Refused(f"A code block near “{q['exam']}” in your note is not closed. Close it with ``` and try again.")
        return new, did

    def run():
        if "question" in add(_read(q["note"])[1], q, lesson)[1]:
            _copy_images(q)
        old, new, did = _write(q, change)
        out = {"status": "saved" if did else "same", "path": q["note"], "where": f"{q['exam']}, Exercise {q['exercise']}", "did": did}
        if did:
            out["undo"] = {"before": _section(old, q), "after": _section(new, q), "new_exam": f"## {q['exam']}" not in old.split("\n"),
                           "tail": old[len(old.rstrip()):]}
        return out
    return _safe(run)


def undo(key: str, saved: dict, only_lesson: bool = False) -> dict:
    """Put the exercise back as it was before `saved`. With `only_lesson`, take back just the line about the mistake.
    A section the student has changed since is left alone."""
    q, record = find(key), saved.get("undo")
    if not q or not record:
        return {**saved, "status": "error", "message": "There is nothing to undo."}
    after, before = record["after"], record["before"]
    if only_lesson:
        line = next((l for l in after.split("\n") if l.startswith(LESSON) and l not in (before or "").split("\n")), None)
        before = after.replace(f"{line}\n", "", 1) if line else after

    def change(text):
        now = _section(text, q)
        if now is None or now.rstrip() != after.rstrip():
            raise Refused("You changed this exercise in your note since then, so I left it as it is.")
        i = text.index(now) if text.count(now) == 1 else -1
        if i < 0:
            raise Refused("This exercise is in your note twice, so I left it as it is.")
        if before is not None:
            put = before if now == after else before.rstrip() + now[len(now.rstrip()):]
            return text[:i] + put + text[i + len(now):], None
        start, rest = text[:i], text[i + len(now):].removeprefix("\n")
        last = not rest.strip() or rest.lstrip().startswith("## ")  # no other question follows in this paper
        if record.get("new_exam") and last and start.endswith(f"## {q['exam']}\n"):
            start = start[:-len(f"## {q['exam']}\n")]
        if not rest.strip() and "tail" in record:  # it was the end of the note, which had these line breaks
            return start.rstrip() + record["tail"], None
        return start + rest, None

    def run():
        _, new, _ = _write(q, change)
        if not only_lesson:
            return {k: v for k, v in saved.items() if k not in ("undo", "message")} | {"status": "undone"}
        did = [d for d in saved["did"] if d != "lesson"]
        out = {k: v for k, v in saved.items() if k not in ("undo", "message")} | {"status": "saved" if did else "undone", "did": did}
        return {**out, "undo": {**record, "after": _section(new, q)}} if did else out
    result = _safe(run)
    return {**saved, **result, "status": saved["status"]} if result["status"] == "error" else result
