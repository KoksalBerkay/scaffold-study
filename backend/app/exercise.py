"""One Tutor chat per exercise, opened beside it. The Tutor sees the exercise, what the student has written right now, what
the check says about it and the earlier tries, so nobody has to paste anything and a second question goes on where the first stopped.

An exercise is {"kind": "sql" | "algebra", "id": drill id} or {"kind": "practice", "id": question key}.
workspace/exercises.json: {"<kind>:<id>": {"chat", "work", "steps", "lesson": note path, "tries": [{"ts", "work", "said"}]}}."""
from __future__ import annotations

import datetime as dt
import re
import time

from fastapi import Body, HTTPException

import json

from . import chat, drills
from .chat import router
from .config import WORKSPACE, read_json, write_atomic
from .files import note_target

KINDS = ("sql", "algebra", "practice")
TRIES = 12  # kept per exercise
DRILL_COURSE = "Databases"


def _path():
    return WORKSPACE / "exercises.json"


def _load() -> dict:
    data = read_json(_path(), {})
    return data if isinstance(data, dict) else {}


def _save(data: dict):
    write_atomic(_path(), json.dumps(data, indent=1, ensure_ascii=False))


def _clean(e) -> dict:
    """The exercise, checked: an unknown one is a 404."""
    if not isinstance(e, dict) or e.get("kind") not in KINDS or not isinstance(e.get("id"), str):
        raise HTTPException(400, "Unknown exercise.")
    if e["kind"] == "practice":
        from . import practice
        practice._refuse_locked(e["id"])
        practice._open(e["id"])
    else:
        drills._task(e["id"])
    return {"kind": e["kind"], "id": e["id"]}


def _key(e: dict) -> str:
    return f"{e['kind']}:{e['id']}"


def _chat_of(record: dict) -> str | None:
    cid = record.get("chat")
    return cid if cid and (chat.CHATS / cid / "meta.json").exists() else None


def _asked_today(cid: str | None) -> bool:
    today = dt.date.today()
    return bool(cid) and any(m.get("role") == "user" and dt.date.fromtimestamp(m.get("ts") or 0) == today for m in chat.load_messages(cid))


def course_folder(name: str) -> str | None:
    """The chat folder of a course: the same name, or the one that shares its words ("Databases" ↔ "Intro to Databases")."""
    words = lambda t: {w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in ("to", "of", "the", "and")}  # noqa: E731
    want, best = words(name or ""), (0.0, None)
    for f in chat.load_folders():
        have = words(f["name"])
        if want and have and not f["name"].startswith(chat.TEST_FOLDER):
            best = max(best, (len(want & have) / len(want | have), f["id"]), key=lambda x: x[0])
    return best[1] if best[0] >= 0.5 else None


@router.get("/api/exercise/chat")
def find(kind: str, id: str):
    """Whether the student already asked the Tutor about this exercise today: then a right answer counts as solved with help."""
    cid = _chat_of(_load().get(_key({"kind": kind, "id": id})) or {})
    return {"chat": cid, "asked_today": _asked_today(cid)}


@router.post("/api/exercise/chat")
async def open_chat(body: dict = Body(...)):
    """The chat of an exercise: the one it already has, or a new one."""
    e = _clean(body.get("exercise"))
    data = _load()
    record = data.setdefault(_key(e), {})
    cid = _chat_of(record)
    if not cid:
        course = DRILL_COURSE if e["kind"] != "practice" else str(body.get("course") or "")
        cid = chat.create_chat({"title": str(body.get("title") or "")[:70], "folder": course_folder(course), "exercise": e})["id"]
        record["chat"] = cid
        _save(data)
    return {"chat": cid, "asked_today": _asked_today(cid)}


@router.put("/api/exercise/work")
async def save_work(body: dict = Body(...)):
    """What the student has written right now. Sent before every message, so the Tutor always answers to the current state."""
    e = _clean(body.get("exercise"))
    data = _load()
    record = data.setdefault(_key(e), {})
    record["work"] = str(body.get("work") or "")[:6000]
    record["steps"] = body.get("steps") if isinstance(body.get("steps"), list) else None
    record["photos"] = [a["id"] for a in body.get("photos") or [] if isinstance(a, dict) and isinstance(a.get("id"), str)][:8]
    if isinstance(body.get("lesson"), str):
        record["lesson"] = body["lesson"][:300]
    _save(data)
    return {"ok": True}


def note_try(kind: str, tid: str, work: str, result: dict):
    """Every Check is kept, so the Tutor sees how the answer developed."""
    data = _load()
    record = data.setdefault(f"{kind}:{tid}", {})
    said = " ".join([result.get("error") or result.get("message") or "", *result.get("warnings", [])]).strip()
    tries = record.get("tries") or []
    if tries and tries[-1]["work"] == work:
        tries = tries[:-1]
    record["tries"] = [*tries, {"ts": time.time(), "work": work[:3000], "said": said, "ok": bool(result.get("ok"))}][-TRIES:]
    _save(data)


# ---------------- what the Tutor gets with every message ----------------

def _table(name: str, columns: list[str], rows: list, limit: int = 40) -> str:
    more = f"\n(and {len(rows) - limit} more rows)" if len(rows) > limit else ""
    return f"{name} ({len(rows)} rows)\n" + "\n".join(" | ".join("NULL" if v is None else str(v) for v in r) for r in [columns, *rows[:limit]]) + more


def _drill(e: dict, record: dict) -> list[str]:
    t = drills._task(e["id"])
    sol = drills.solution(e["id"])
    algebra = e["kind"] == "algebra"
    parts = [f"### The exercise\n{t['text']}\nColumns to show: {t['columns']}",
             "### The tables on the student's screen\n" + "\n\n".join(_table(x["name"], x["columns"], x["rows"]) for x in drills._tables(t["schema"], drills.tables_of(t)))]
    if t.get("plan"):
        parts.append("### The steps to the solution\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(t["plan"], 1)))
    parts.append("### A reference solution, which the student has not seen here\n"
                 + (json.dumps(sol["steps"]) if algebra else f"```sql\n{sol['sql']}\n```") + f"\n{sol['why']}")
    tries = [x for x in record.get("tries") or [] if dt.date.fromtimestamp(x["ts"]) == dt.date.today()]
    work = record.get("work") or ""
    earlier = [x for x in tries if x["work"].strip() != work.strip()][-4:]
    if earlier:
        parts.append("### Earlier tries today, oldest first\n" + "\n\n".join(f"{x['work']}\n→ Check said: {x['said']}" for x in earlier))
    if not work.strip():
        return parts + ["### The student's answer right now\n(nothing written yet)"]
    parts.append(f"### The student's {'expression' if algebra else 'query'} right now\n{work}")
    r = drills.run_check({"id": e["id"], "steps": record["steps"]} if algebra and record.get("steps") else {"id": e["id"], "sql": work})
    said = [f"Check says: {r.get('error') or r['message']}", *r.get("warnings", [])]
    if r.get("rows") is not None:
        said.append(_table("It returns", r["columns"], r["rows"], 25))
    if r.get("missing") and not r.get("tables"):
        said.append(_table("Rows of the right answer that are missing", r["columns"], r["missing"], 12))
    if r.get("extra") and not r.get("tables") and not r.get("repeats"):
        said.append(_table("Rows that should not be there", r["columns"], r["extra"], 12))
    return parts + ["### What happens when it runs on these tables\n" + "\n".join(said)]


def _practice(e: dict, record: dict) -> tuple[list[str], list[str]]:
    from . import practice
    q, rec, _ = practice._open(e["id"])
    asked, reference = practice._image_paths(q, "images"), practice._image_paths(q, "answer_images")
    options = "\n".join(f"{letter}. {o}" for letter, o in zip("ABCDEFGH", q.get("options") or []) if o)
    parts = [f"### The exercise{' (' + q['source'] + ')' if q.get('source') else ''}\n{q['prompt']}" + (f"\nOptions:\n{options}" if options else "")
             + (f"\nIt is in the first {len(asked)} of the exercise images." if asked else ""),
             f"### The reference answer\n{q.get('answer') or '(in the images)'}" + (f"\nIt is in the {len(reference)} exercise images after those." if reference else "")]
    for a in (rec.get("attempts") or [])[-3:]:
        day = dt.datetime.fromtimestamp(a.get("ts") or 0).strftime("%d %b %H:%M")
        parts.append(f"### Attempt of {day}: {a.get('verdict') or a.get('result')}\n{a.get('text') or '(no text)'}"
                     + (f"\n\nWhat the student was told about it:\n{a['feedback']}" if a.get("feedback") else ""))
    photos = chat.expand_attachments([{"id": i} for i in record.get("photos") or []])[1]
    parts.append(f"### The student's answer right now\n{record.get('work') or ('(in the photos)' if photos else '(nothing written yet)')}"
                 + (f"\nThe last {len(photos)} images are photos of it." if photos else ""))
    return parts, [*asked, *reference, *photos]


def _lesson(path: str | None) -> str:
    if not path:
        return ""
    try:
        text = note_target(path).read_text(encoding="utf-8")
    except (OSError, HTTPException, ValueError):
        return ""
    return re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S).strip()[:14000]


def context(e: dict) -> tuple[str, list[str], list[str]]:
    """(everything about the exercise, its images, lines for the activity log)."""
    record = _load().get(_key(e)) or {}
    images: list[str] = []
    if e["kind"] == "practice":
        from . import practice
        parts, images = _practice(e, record)
        lesson = practice._open(e["id"])[0].get("lesson")
    else:
        parts, lesson = _drill(e, record), record.get("lesson")
    found = ["Read the exercise and your current answer"]
    if text := _lesson(lesson):
        parts.append(f"### The lesson the student has for this ({lesson})\n{text}")
        found.append("Read the lesson that belongs to it")
    return "## The exercise beside this chat, as it is at this moment\n" + "\n\n".join(parts), images, found
