"""Marking a plan task Done, Did part or Not today, and undoing it. Everything is saved at once and no model runs.

A mark is {"id", "ts", "date", "status": done | part | skip, "task": the task's text in the Quick Plan, "head", "minutes",
"stop", "log": id of the time it recorded, "line": what it wrote in the plan's Done list,
"sessions": ids of the measured sessions it covers} in "marks" of practice.json.
The Planner reads the marks with the recorded time (practice.planner_summary)."""
from __future__ import annotations

import datetime as dt
import re
import time
import uuid
from urllib.parse import unquote

from fastapi import Body, HTTPException

from . import planner, practice
from .chat import load_meta, router
from .config import write_atomic

STATUSES = ("done", "part", "skip")
KEEP_DAYS = 60
DONE_HEADING = re.compile(r"^(#{1,4})\s+Done\b", re.I)


def _day_name(d: dt.date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def _section(lines: list[str]) -> tuple[int, int] | None:
    """(first line after the "Done" heading, first line after the section)."""
    for i, line in enumerate(lines):
        if m := DONE_HEADING.match(line):
            end = next((j for j in range(i + 1, len(lines)) if re.match(rf"#{{1,{len(m[1])}}}\s", lines[j])), len(lines))
            return i + 1, end
    return None


def add_done(text: str, day: str, item: str) -> str | None:
    """The file with `item` in its Done list, on the line of that day. None when the file has no Done list."""
    lines = text.split("\n")
    if not (found := _section(lines)):
        return None
    start, end = found
    for i in range(start, end):
        if lines[i].startswith(f"- {day}: "):
            lines[i] = f"{lines[i].rstrip()}; {item}"
            return "\n".join(lines)
    while end > start and not lines[end - 1].strip():
        end -= 1
    gap = [] if end > start and lines[end - 1].startswith("- ") else [""]
    tail = lines[end:] or [""]
    return "\n".join(lines[:end] + gap + [f"- {day}: {item}"] + tail)


def remove_done(text: str, day: str, item: str) -> str:
    """The file without `item` on the line of that day. Unchanged when the line was rewritten since."""
    lines = text.split("\n")
    start, end = _section(lines) or (0, 0)
    head = f"- {day}: "
    for i in range(start, end):
        if not lines[i].startswith(head):
            continue
        rest = lines[i][len(head):].rstrip()
        if rest == item:
            del lines[i]
            if i < len(lines) and not lines[i].strip() and not lines[i - 1].strip():
                del lines[i - 1]  # the empty line that came with the first entry
        elif rest.startswith(f"{item}; "):
            lines[i] = head + rest[len(item) + 2:]
        elif f"; {item}; " in rest:
            lines[i] = head + rest.replace(f"; {item}; ", "; ", 1)
        elif rest.endswith(f"; {item}"):
            lines[i] = head + rest[:-len(item) - 2]
        else:
            continue
        return "\n".join(lines)
    return text


def _write_done(change) -> bool:
    """Apply `change` to the Done list: the Study Plan's, or the Quick Plan's if there is none."""
    for name in ("Study Plan", "Quick Plan"):
        path = planner.plan_file(name)
        if path.exists() and (new := change(path.read_text())) is not None:
            write_atomic(path, new)
            return True
    return False


def _planner_free():
    from . import jobs
    if jobs.running("planner") or any(k.startswith("chat:") and load_meta(k[5:]).get("kind") == "planner" for k in jobs.any_running()):
        raise HTTPException(409, "The planner is changing your plan right now. Try again when it has finished.")


def _toggle(line, checked: bool, text: str):
    try:
        planner.toggle(int(line), checked, "Quick Plan", text)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


def recent(store: dict | None = None, days: int = 14) -> list[dict]:
    try:
        store = store or practice.load_store()
    except HTTPException:  # the plan can be read without its marks
        return []
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    return [m for m in store["marks"] if m["date"] >= since]


def questions(head: str) -> set[int]:
    """The question numbers a task names: {4, 5, 6, 9} for "Paper 1 Q4–6 and Q9". Empty: the whole paper."""
    found = set()
    for part in re.findall(r"\bQ ?\d+(?:\s*(?:, and|,|and|&|[–-])\s*Q? ?\d+\b(?! ?min))*", head):
        for a, b in re.findall(r"(\d+)(?:\s*[–-]\s*Q? ?(\d+))?", part):
            found |= set(range(int(a), int(b or a) + 1)) if int(b or a) - int(a) < 100 else {int(a)}
    return found


def _belongs(e: dict, head: str, links: set[str], text: str = "") -> bool:
    """Whether a recorded session was work on this task: typed for it, a past-paper question it names, or opened from its link."""
    if e["kind"] == "study":
        return e["task"] == head
    paper, _, n = e["task"].rpartition(", Q")
    if n.isdigit() and f"#/practice/mistakes/{paper}" in links:
        named = questions(head)
        return int(n) in (named | questions(text) if named else {int(n)})  # a warm-up is named in the instructions
    # an exercise of a drill page, "#/drills/leaf/3", belongs to a task that links to the page or to another exercise of it
    page = lambda link: re.sub(r"^(#/drills/[^/]+)/.*", r"\1", link)  # noqa: E731
    return page(unquote(e.get("link") or "")) in {page(x) for x in links}


def _sessions(store: dict, head: str, today: str, text: str) -> list[dict]:
    """Today's recorded sessions of this task. One that another task was already marked with is not offered twice."""
    links = {unquote(x) for x in re.findall(r"\]\((#/[^)]+)\)", text)}
    task = planner.task_text(text)
    taken = {i for m in store["marks"] if m["date"] == today and m["task"] != task for i in m.get("sessions") or []}
    return [e for e in [*store["log"], *practice.finished_exam(store)] if e["date"] == today and e["id"] not in taken and _belongs(e, head, links, text)]


@router.post("/api/planner/recorded")
async def recorded(body: dict = Body(...)):
    """What the app measured today for a task, to fill in the minutes when it is marked."""
    head = practice._text(body.get("head"), 300)
    found = _sessions(practice.load_store(), head, dt.date.today().isoformat(), str(body.get("text") or ""))
    return {"minutes": round(sum(e["minutes"] for e in found), 1),
            "sessions": [{"task": "" if e["kind"] == "study" else e["task"], "minutes": e["minutes"]} for e in found]}


@router.post("/api/planner/mark")
async def mark(body: dict = Body(...)):
    """`minutes` is the task's total for today, and optional. `head` is the task's short name."""
    status, text = body.get("status"), str(body.get("text") or "")
    task, head = planner.task_text(text), practice._text(body.get("head"), 300)
    if status not in STATUSES or not task or not head:
        raise HTTPException(400, "Unknown task or status.")
    minutes = None if status == "skip" or body.get("minutes") in (None, "") else practice._minutes(body["minutes"])
    stop = practice._text(body.get("stop"), 300) if status == "part" else ""
    _planner_free()
    store = practice.load_store()
    today = dt.date.today()
    m = {"id": uuid.uuid4().hex[:10], "ts": time.time(), "date": today.isoformat(), "status": status, "task": task, "head": head,
         "minutes": minutes, "stop": stop, "log": None, "line": None}
    if status == "done":
        _toggle(body.get("line") or 0, True, text)
        item = head + (f" ({minutes:g} min)" if minutes else "")
        m["line"] = item if _write_done(lambda t: add_done(t, _day_name(today), item)) else None
    found = _sessions(store, head, m["date"], text)
    m["sessions"] = [e["id"] for e in found] if status != "skip" else []
    more = round((minutes or 0) - sum(e["minutes"] for e in found), 1)
    if minutes and (abs(more) >= 1 or not found):  # less is rounding. The student's number wins, also when it is lower
        entry = {**practice._entry("study", 1, head), "minutes": more}
        store["log"].append(entry)
        m["log"] = entry["id"]
    oldest = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    store["marks"] = [x for x in store["marks"] if x["date"] >= oldest] + [m]
    practice.save_store(store)
    return m


@router.post("/api/planner/unmark")
async def unmark(body: dict = Body(...)):
    """Take back the last mark of a task: its tick, its line in the Done list and the minutes it recorded."""
    text = str(body.get("text") or "")
    task = planner.task_text(text)
    _planner_free()
    store = practice.load_store()
    m = next((m for m in reversed(store["marks"]) if m["task"] == task), None)
    if not m or m["status"] == "done":  # without a mark it was ticked in the list or by the planner
        _toggle(body.get("line") or 0, False, text)
    if m:
        if m["line"]:
            _write_done(lambda t: remove_done(t, _day_name(dt.date.fromisoformat(m["date"])), m["line"]) if _section(t.split("\n")) else None)
        store["log"] = [e for e in store["log"] if e["id"] != m["log"]]
        store["marks"].remove(m)
        practice.save_store(store)
    return {"ok": True}


def summary(store: dict, days: int = 14) -> str:
    """For the Planner's prompts."""
    said = {"done": "done", "part": "partly done, still open", "skip": "not that day, back to its queue"}
    lines = []
    for m in recent(store, days)[-30:]:
        bits = [m["date"], said[m["status"]], practice._one_line(m["head"]), f"{m['minutes']:g} min that day" if m["minutes"] else ""]
        bits += [f"stopped at: {practice._one_line(m['stop'])}"] if m["stop"] else []
        lines.append("- " + " · ".join(b for b in bits if b))
    return ("Tasks the student marked in the plan. The app already ticked the done ones, added them to the Done list and recorded the "
            "minutes (they are in the sessions above): do not add them again.\n" + "\n".join(lines)) if lines else ""
