"""Practice across all chats, timed exams, the multiple-choice quiz, and the real study time the Planner sees.

Questions are never copied: a chat's questions stay in its workspace.json and are addressed by key
  chat:<chat id>:<question id> | starter:<id> | custom:<id> | quiz:<number>
Everything else is in workspace/practice.json:
  starters  {id: {"attempts", "draft", "skip_until", "status"}}
  custom    [{"id", "skill", "kind", "prompt", "answer", "created", + the same}], optionally with "course", "source", "minutes",
            "images" and "answer_images" (upload ids), and for a mistake from a graded exam "from_exam": true and "comment".
            "options": ["…", …] makes it multiple choice (an empty text is a bare letter, when the question already shows the
            letters), "multi": true when several can be right.
            "lesson": "<path of a note>" is a refresher of the topic, offered above the question.
            "paper": true marks a question of a past paper, picked like a mistake. "timed": <minutes> keeps a past paper unseen: its
            questions ("source": "<paper>, Q<n>") appear only in a timed exam of that paper, and become "paper" when it ends
  quiz      {number: [{"ts", "choice", "ok"}]} of the PDF "quiz_source"; "quiz_sets" keeps {path: the same} of other PDFs.
            "unsure": true marks a guess, or "Not sure" when the choice is empty
  topics    {topic id: when its lesson was read}, see topics.py
  log      [{"id", "ts", "date", "kind", "task", "stage", "minutes", "counts", "enjoyment"}], optionally "mistake", "score"
  exam      the running or just finished exam, or null
  marks     [Done, Did part and Not today on plan tasks], see planmarks.py

An attempt is {"ts", "result": independent | guided | missed, "text"} and, when the Tutor marked it, "mistake", "verdict", "parts",
"feedback" and "lesson". "helped": true marks an answer finished after the Tutor explained it. "note" is what examnotes.py wrote into the student's past-exam note after it. The chat panel's older got_it counts as guided (it
is pressed after reading the answer) and again as missed. Endpoints run on the event loop and change files in one step."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import random
import re
import time
import uuid

from fastapi import Body, HTTPException

from . import chat, examnotes, llm, quiz, workspace
from .chat import broadcast, router
from .config import WORKSPACE, load_settings, read_json, render_prompt, save_settings, write_atomic
from .files import note_target
from .practice_bank import STARTERS

MARKS = ("independent", "guided", "missed")
MISTAKES = ("concept", "method", "condition", "calculation", "syntax", "incomplete")
LEGACY = {"got_it": "guided", "again": "missed"}
COUNTS = (*MARKS, "correct", "wrong", "blank")
STAGES = ("first", "guided", "independent", "retry")
LOG_KINDS = ("study", "practice", "quiz")
MINUTES = {"memorize": 1, "look_up": 1.5, "derive": 3, "apply": 3}
GAPS = (1, 3, 7, 14, 30)  # days until the next check, by how many times in a row it was retained
LONG = 5                  # a question of this many minutes that was missed comes back tomorrow, not in the same session
PAUSE, BREAK = 15 * 60, 60 * 60  # chat time: a gap counts for at most PAUSE, and not at all above BREAK
GRACE = 5                 # seconds a window has to hand in an exam after its end
TEXT = 6000


# ---------------- storage ----------------

def store_path():
    return WORKSPACE / "practice.json"


def load_store() -> dict:
    p = store_path()
    raw = read_json(p) if p.exists() else {}
    if not isinstance(raw, dict):  # never replace a history we could not read with an empty one
        raise HTTPException(503, "The practice history (practice.json) cannot be read.")
    return {"starters": {}, "custom": [], "quiz": {}, "log": [], "exam": None, "marks": [], "topics": {}, **raw}


def save_store(store: dict):
    write_atomic(store_path(), json.dumps(store, indent=1, ensure_ascii=False))


def _open(key) -> tuple[dict, dict, object]:
    """(question with its answer, the record that keeps its attempts, a function that saves the record)."""
    kind, _, rest = str(key or "").partition(":")
    if kind == "chat":
        cid, _, pid = rest.partition(":")
        chat.load_meta(cid)
        ws = workspace.load(cid)
        p = workspace._item(ws, pid)
        return p, p, lambda: workspace._changed(cid, workspace.save(cid, ws))
    store = load_store()
    if kind == "starter" and rest in STARTERS:
        return STARTERS[rest], store["starters"].setdefault(rest, {}), lambda: save_store(store)
    p = next((p for p in store["custom"] if kind == "custom" and p["id"] == rest), None)
    if not p:
        raise HTTPException(404, "That practice question is no longer here.")
    return p, p, lambda: save_store(store)


def _text(v, limit: int = TEXT) -> str:
    return v.strip()[:limit] if isinstance(v, str) else ""


# ---------------- what is due, and why ----------------

def _day(ts: float) -> dt.date:
    return dt.date.fromtimestamp(ts)


def progress(record: dict, today: dt.date, seen: float | None = None) -> dict:
    """The state of one question. `seen`: when its skill was first worked on (chat questions).
    Retained needs an independent success on a later calendar day than the previous encounter. Reading an answer
    records no attempt, so it never moves a question forward."""
    state, streak, misses, last = "new", 0, 0, _day(seen) if seen else None
    for a in record.get("attempts") or []:
        result, day = LEGACY.get(a.get("result"), a.get("result")), _day(a.get("ts") or 0)
        if result == "independent":
            if last and day > last:
                state, streak = "retained", streak + 1
            elif state != "retained":
                state = "independent"
        elif result == "guided":
            state, streak = "guided", 0
        elif result == "missed":
            misses += not (a.get("helped") and state == "retry")  # the same miss, not solved yet
            state, streak = "retry", 0
        else:
            continue
        last = day
    when = f"{last.day} {last:%b}" if last else ""
    gap = {"new": 0, "retry": 0, "retained": GAPS[min(streak, len(GAPS) - 1)]}.get(state, 1)
    due = (last or today) + dt.timedelta(days=gap)
    why = {"new": "Not tried yet", "retry": f"Missed on {when}: try it again",
           "guided": f"Solved with help on {when}: now try it alone",
           "independent": f"Solved alone on {when}: a success on a later day makes it retained",
           "retained": f"Retained on {when}: checked again after {gap} days"}[state]
    if misses > 1:
        why += f" ({misses} misses so far)"
    skip = record.get("skip_until") or ""
    return {"state": state, "misses": misses, "why": why, "due_on": max(due.isoformat(), skip),
            "due": due <= today and skip <= today.isoformat()}


def _can_go_on(record: dict, today: dt.date) -> bool:
    """Whether the Tutor explained the last attempt today and it is not right yet, so the student can finish it."""
    last = (record.get("attempts") or [{}])[-1]
    return bool(last.get("feedback")) and last.get("verdict") != "correct" and last.get("result") != "independent" and _day(last.get("ts") or 0) == today


def _handled(record: dict, today: dt.date) -> bool:
    """Whether the student tried this question today or put it off, so a plan task goes on with its next question."""
    return any(_day(a.get("ts") or 0) == today for a in record.get("attempts") or []) or (record.get("skip_until") or "") > today.isoformat()


def _view(key: str, q: dict, record: dict, today: dt.date, seen=None, **where) -> dict:
    kind = q.get("kind") or "apply"
    view = {"key": key, "skill": q["skill"], "kind": kind, "prompt": q["prompt"], "source": q.get("source") or "",
            "minutes": _length(q), "images": _urls(q, "images"), "course": q.get("course") or "", "from_exam": bool(q.get("from_exam")), "paper": bool(q.get("paper")),
            "draft": record.get("draft") or "", "feedback": any(a.get("feedback") for a in record.get("attempts") or []),
            "go_on": _can_go_on(record, today), "handled_today": _handled(record, today), "lesson": _lesson_title(q), **_choices(q), **progress(record, today, seen), **where}
    if view["from_exam"] and view["state"] == "new":  # retried when the student or the plan picks it, never a pile of due work
        view.update(due=False, why="Lost points here in an exam. Not retried yet")
    elif view["paper"] and view["state"] == "new":
        view.update(due=False, why="From a past paper. Not tried yet")
    return view


def _paper(q: dict) -> str:
    """The past paper a question is from: "3 May 2026" for the source "3 May 2026, Q4"."""
    return (q.get("source") or "").rpartition(", Q")[0]


def _kept_papers(store: dict) -> list[dict]:
    """Past papers kept for a timed exam. Their questions show up nowhere else until that exam is over."""
    out: dict[str, dict] = {}
    for p in store["custom"]:
        if p.get("timed") and _paper(p) and p.get("status") != "dismissed":
            row = out.setdefault(_paper(p), {"name": _paper(p), "course": p.get("course") or "", "minutes": p["timed"], "questions": 0})
            row["questions"] += 1
    return list(out.values())


def _lesson_title(q: dict) -> str:
    """"Leaves" for the note "Botany/Topics/03 Leaves.md"."""
    return re.sub(r"^\d+[ .-]+|\.md$", "", (q.get("lesson") or "").rpartition("/")[2])


def _choices(q: dict) -> dict:
    return {"options": q["options"], "multi": bool(q.get("multi"))} if q.get("options") else {}


def _length(q: dict) -> float:
    return q.get("minutes") or MINUTES.get(q.get("kind") or "apply", 3)


def _urls(q: dict, field: str) -> list[str]:
    return [f"/api/uploads/{i}" for i in q.get(field) or []]


def _image_paths(q: dict, field: str) -> list[str]:
    return chat.expand_attachments([{"id": i} for i in q.get(field) or []])[1]


def _shown_answer(q: dict) -> dict:
    """The saved answer, as the window shows it."""
    images = _urls(q, "answer_images")
    text = q.get("answer") or ("" if images else "You saved no answer for this question. Check it against your source.")
    return {"answer": text, "answer_images": images, "comment": q.get("comment") or ""}


def _chats():
    """(id, meta, course, workspace) of every chat that has a workspace."""
    names = {f["id"]: f["name"] for f in chat.load_folders()}
    for p in chat.CHATS.glob("*/workspace.json") if chat.CHATS.exists() else []:
        meta = read_json(p.parent / "meta.json")
        if isinstance(meta, dict) and meta.get("kind") != "planner" and not meta.get("harness"):
            yield p.parent.name, meta, names.get(meta.get("folder")) or "", workspace.load(p.parent.name)


def collect(store: dict, chats: list | None = None) -> list[dict]:
    """Every question, without answers: due ones first, then by mistakes, then by how long they have been due."""
    today = dt.date.today()
    out = [_view(f"chat:{cid}:{p['id']}", p, p, today, p.get("created"), chat=cid, title=meta.get("title") or "Chat", course=course)
           for cid, meta, course, ws in (_chats() if chats is None else chats)
           for p in ws["practice"] if p.get("status") != "dismissed"]
    for sid, q in STARTERS.items():
        record = store["starters"].get(sid) or {}
        if record.get("status") != "dismissed":
            out.append(_view(f"starter:{sid}", q, record, today, title="Starter challenge"))
    out += [_view(f"custom:{p['id']}", p, p, today, title="Exam mistake" if p.get("from_exam") else "Past paper" if p.get("paper") else "Your question")
            for p in store["custom"] if p.get("status") != "dismissed" and not p.get("timed")]
    return sorted(out, key=lambda v: (not v["due"], v["state"] != "retry", -v["misses"], v["due_on"], v["key"].startswith("starter:")))


def _plain_task(text: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text or "").replace("**", "").strip()


def _task_name(text: str) -> str:
    """The name of a plan task with its minutes, "Leaves Q1 (~30 min)", without the instructions after it: those can
    change while a chat about it is open. "" for a task without minutes, where the name alone says too little."""
    name = re.split(r":\s", _plain_task(text))[0].strip()
    return name if re.search(r"\(.*\d+\s*min", name) else ""


def resume_points(chats: list, marks: list[dict] = ()) -> list[dict]:
    """Where the student stopped in each chat, newest first. A chat whose task was marked done after its last message
    is finished, also when that day has left the plan."""
    last, named = {_plain_task(m["task"]): m for m in marks}, {_task_name(m["task"]): m for m in marks}

    def finished(meta: dict, ws: dict) -> bool:
        task = meta.get("task") or ""
        m = last.get(_plain_task(task)) or (named.get(_task_name(task)) if _task_name(task) else None)
        return bool(m) and m["status"] == "done" and (m.get("ts") or 0) >= ws["covers_ts"]
    out = [{"chat": cid, "title": meta.get("title") or "Chat", "course": course, "task": meta.get("task") or "",
            "resume": workspace.value(ws, "resume"), "source": workspace.value(ws, "source"), "updated": ws["updated"]}
           for cid, meta, course, ws in chats if workspace.value(ws, "resume") and not finished(meta, ws)]
    return sorted(out, key=lambda r: -r["updated"])


def _use_bank(store: dict, bank: dict):
    """Question numbers only mean something inside one PDF: set the history of another PDF aside. A source that is gone
    was moved or renamed, so its history stays."""
    old, new = store.get("quiz_source"), bank["path"]
    if old and old != new and quiz.inside(old):
        sets = store.setdefault("quiz_sets", {})
        sets[old], store["quiz"] = store["quiz"], sets.pop(new, {})
    store["quiz_source"] = new


def _exam_bank(e: dict) -> dict:
    """The PDF a quiz exam was started with, even if another one was chosen since. {} for a practice exam."""
    if e["source"] == "practice":
        return {}
    try:
        return quiz.bank(e.get("file")) or {}
    except ValueError:
        return {}


def _quiz_stats(store: dict) -> tuple[int, list[int]]:
    """(questions answered, numbers whose last answer was wrong or a guess)."""
    last = {int(n): a[-1] for n, a in store["quiz"].items() if a}
    return len(last), sorted(n for n, a in last.items() if not a["ok"] or a.get("unsure"))


# ---------------- timed exam ----------------

def _running(e: dict | None) -> bool:
    return bool(e) and not e["finished"] and time.time() < e["ends"] + GRACE


def locked(key: str) -> bool:
    """Whether the question is in a running exam: its answer stays hidden everywhere until the exam ends."""
    try:
        e = load_store()["exam"]
    except HTTPException:
        return False
    return _running(e) and key in e["keys"]


def _refuse_locked(key):
    if locked(key):
        raise HTTPException(409, "This question is in your running exam. Finish the exam first.")


def _finish(store: dict):
    e = store["exam"]
    e["finished"] = min(time.time(), e["ends"])
    bank = _exam_bank(e)
    questions = bank.get("questions", {})
    if bank:
        _use_bank(store, bank)
    for p in store["custom"]:  # a paper that was kept for this exam is open from now on
        if p.get("timed") and f"custom:{p['id']}" in e["keys"]:
            del p["timed"]
            p["paper"] = True
    for key in e["keys"]:
        if key.startswith("quiz:"):
            q, choice = questions.get(int(key[5:])), e["answers"].get(key)
            e["marks"][key] = ("independent" if _score(store, q, choice) else "missed") if q and choice else "blank"
    save_store(store)


def _exam(store: dict) -> dict | None:
    """What the window sees. Answers are included only once the exam is finished."""
    e = store["exam"]
    if not e:
        return None
    if not e["finished"] and not _running(e):
        _finish(store)  # the window was closed when the time ran out
    bank = _exam_bank(e)
    questions, why = bank.get("questions", {}), quiz.pack(bank).get("why") if bank else {}
    items = []
    for key in e["keys"]:
        item = {"key": key, "text": e["answers"].get(key, ""), "mark": e["marks"].get(key)}
        if key.startswith("quiz:"):
            q = questions.get(int(key[5:]))
            if not q:
                continue
            item["question"] = quiz.public(q)
        else:
            try:
                q = _open(key)[0]
            except HTTPException:
                continue  # its chat was deleted meanwhile
            item.update(skill=q["skill"], kind=q.get("kind") or "apply", prompt=q["prompt"], images=_urls(q, "images"), source=q.get("source") or "", **_choices(q))
        if e["finished"]:
            item.update(_solution(why, q) if "question" in item else _shown_answer(q))
            last = (q.get("attempts") or [{}])[-1] if "prompt" in item and item["mark"] else {}
            if last.get("feedback") and last["ts"] >= e["finished"]:  # the tutor marked it in this review
                item["marked"] = {**{k: last.get(k) or "" for k in ("result", "verdict", "feedback", "mistake")}, "parts": last.get("parts") or [],
                                  "note": _shown_note(last.get("note")), **_shown_answer(q)}
        items.append(item)
    return {**{k: e[k] for k in ("id", "source", "minutes", "started", "ends", "finished")}, "items": items, "paper": e.get("paper") or "",
            "penalty": e.get("penalty") or 0, "score": _exam_score(e) if e["finished"] else None}


def _exam_score(e: dict) -> dict | None:
    """Points of a finished quiz exam: 1 for a right answer, minus the penalty for a wrong one, 0 for a blank."""
    if e["source"] != "quiz":
        return None
    marks = list(e["marks"].values())
    return {"points": round(marks.count("independent") - marks.count("missed") * (e.get("penalty") or 0), 2), "of": len(e["keys"])}


# ---------------- endpoints: questions ----------------

@router.get("/api/practice")
async def overview():
    store = load_store()
    chats = list(_chats())
    today = dt.date.today().isoformat()
    return {"items": collect(store, chats), "exam": _exam(store), "resume": resume_points(chats, store["marks"])[:30],
            "papers": _kept_papers(store),
            "topics": any((WORKSPACE / "topics").glob("*.json")), "log": store["log"][-20:][::-1], "minutes_today": sum(e["minutes"] for e in store["log"] if e["date"] == today)}


@router.post("/api/practice/draft")
async def draft(body: dict = Body(...)):
    """Keep what the student is typing, so leaving the page or a reload loses nothing."""
    _refuse_locked(body.get("key"))
    _, record, save = _open(body.get("key"))
    text = _text(body.get("text"))
    if text != (record.get("draft") or ""):
        record["draft"] = text
        save()
    return {"ok": True}


@router.post("/api/practice/reveal")
async def reveal(body: dict = Body(...)):
    """The answer. What the student typed is kept as a draft until they mark the attempt."""
    _refuse_locked(body.get("key"))
    q, record, save = _open(body.get("key"))
    record["revealed_at"] = record.get("revealed_at") or time.time()
    record["draft"] = _text(body.get("text"))
    save()
    return _shown_answer(q)


def _record(key, result, text, mistake: str = "", replace: bool = False, **marking):
    """Add an attempt, or with `replace` correct the result of the last one. `marking`: what the Tutor said about it."""
    if result not in MARKS:
        raise HTTPException(400, "The result is independent, guided or missed.")
    q, record, save = _open(key)
    past = record.get("attempts") or []
    if replace:
        if not past:
            raise HTTPException(409, "There is no attempt to correct.")
        past = [*past[:-1], {k: v for k, v in {**past[-1], "result": result}.items() if k != "mistake" or result != "independent"}]
    else:
        for a in past:  # only the last update of a note can be undone
            (a.get("note") or {}).pop("undo", None)
        past = [*past, {"ts": time.time(), "result": result, "text": _text(text), **({"mistake": mistake} if mistake else {}),
                        **{k: v for k, v in marking.items() if v}}]
    record["attempts"] = past[-50:]
    record["status"] = "again" if result == "missed" else "got_it"
    record.pop("draft", None)
    record.pop("skip_until", None)
    if result == "missed" and _length(q) >= LONG:
        record["skip_until"] = _tomorrow()
    save()


def _last(key) -> tuple[dict, object]:
    """(the last attempt of a question, a function that saves it)."""
    _, record, save = _open(key)
    if not record.get("attempts"):
        raise HTTPException(409, "There is no attempt yet.")
    return record["attempts"][-1], save


def _shown_note(note: dict | None) -> dict | None:
    return {**{k: v for k, v in note.items() if k != "undo"}, "can_undo": bool(note.get("undo"))} if note else None


def _save_note(key) -> dict | None:
    """Write the last attempt into the student's past-exam note, if this question was prepared for it."""
    if not examnotes.find(key):
        return None
    attempt, save = _last(key)
    note = examnotes.save(key, attempt.get("lesson") or "")
    if note:
        attempt["note"] = note
        save()
        _tell(note)
    return _shown_note(note)


def _tell(note: dict):
    """An open Notes page reads the note again, so it cannot save an older copy over it."""
    if note.get("path") and note["status"] != "error":
        broadcast({"type": "notes", "paths": [note["path"]], "chat": None, "quiet": True})  # the page shows the update itself


def _tomorrow() -> str:
    return (dt.date.today() + dt.timedelta(days=1)).isoformat()


RESULTS = {"correct": "independent", "partly": "missed", "wrong": "missed"}


@router.post("/api/practice/check")
async def check(body: dict = Body(...)):
    """The Tutor marks an answer the student wrote alone: every part of the question, the first mistake and its type.
    `stuck`: the student gave up, so it is a full explanation and counts as solved with help.
    `helped`: the student goes on with an answer the Tutor already explained, so a right one counts as solved with help."""
    _refuse_locked(body.get("key"))
    atts = [a for a in body.get("attachments") or [] if isinstance(a, dict) and a.get("id")]
    return await _tutor_marks(body.get("key"), _text(body.get("text")), atts, bool(body.get("stuck")), bool(body.get("helped")))


async def _tutor_marks(key, text: str, atts: list, stuck: bool = False, helped: bool = False) -> dict:
    q, record, save = _open(key)
    extra, photos = chat.expand_attachments(atts)
    if not (text or extra or photos or stuck):
        raise HTTPException(400, "Write an answer first, or press “I'm stuck”.")
    record["draft"] = text  # kept if the marking fails
    save()
    asked, reference = _image_paths(q, "images"), _image_paths(q, "answer_images")
    known = examnotes.lessons(key)
    before = (record.get("attempts") or [{}])[-1] if helped else {}
    options = "\n".join(f"{letter}. {o}".strip() for letter, o in zip("ABCDEFGH", q.get("options") or []) if o)
    message = (f"QUESTION{f' ({len(asked)} images)' if asked else ''}:\n{q['prompt']}\n\n"
               + (f"THE OPTIONS, WITH THE LETTERS THE STUDENT SEES:\n{options}\n\n" if options else "")
               + f"REFERENCE ANSWER{f' ({len(reference)} images)' if reference else ''}:\n{q.get('answer') or ('(in the images)' if reference else '(none saved)')}\n\n"
               + (f"WHAT WENT WRONG IN AN EARLIER ATTEMPT:\n{q['comment']}\n\n" if q.get("comment") else "")
               + ("LESSONS ALREADY IN THE STUDENT'S NOTES:\n" + "\n".join(known) + "\n\n" if known else "")
               + (f"THE STUDENT'S ANSWER BEFORE YOUR EXPLANATION:\n{before.get('text') or '(blank)'}\n\n"
                  f"YOUR EXPLANATION, WHICH THE STUDENT HAS READ:\n{before['feedback']}\n\n" if before.get("feedback") else "")
               + f"THE STUDENT'S ANSWER{f' ({len(photos)} images)' if photos else ''}:\n" + ("\n\n".join(x for x in (text, extra) if x) or "(blank)")
               + ("\n\nThe student pressed “I'm stuck” here." if stuck else ""))
    try:
        verdict = chat.parse_json(await llm.complete("tutor", render_prompt("marker"), [
            {"role": "user", "content": message, "images": [*asked, *reference, *photos]}]))
    except llm.LLMError as e:
        raise HTTPException(502, f"The tutor could not mark it: {e}")
    if not verdict or not isinstance(verdict.get("feedback"), str) or not (stuck or verdict.get("result") in RESULTS):
        raise HTTPException(502, "The tutor's marking could not be read. Try again, or compare with the answer yourself.")
    parts = [{"part": _text(p.get("part"), 200), "ok": bool(p.get("ok"))} for p in verdict.get("parts") or [] if isinstance(p, dict)]
    right = verdict.get("result") == "correct" and all(p["ok"] for p in parts)  # one missing part is not a pass
    result = "guided" if stuck or (helped and right) else "independent" if right else "missed"
    mistake = verdict.get("mistake") if verdict.get("mistake") in MISTAKES and not (right and not stuck) else ""
    said = {"verdict": "stuck" if stuck else "correct" if right else "partly" if verdict["result"] == "correct" else verdict["result"],
            "parts": [] if stuck else parts, "feedback": chat.normalize_math(verdict["feedback"])}
    _record(key, result, text, mistake, **said, helped=helped,
            lesson="" if right and not stuck else _text(verdict.get("lesson"), 400))
    return {"result": result, "mistake": mistake, **said, "note": _save_note(key), **_shown_answer(q)}


@router.post("/api/practice/correct")
async def correct_mark(body: dict = Body(...)):
    """The student disagrees with the marking: change the result of the last attempt."""
    _refuse_locked(body.get("key"))
    _record(body.get("key"), body.get("result"), "", replace=True)
    store = load_store()
    if store["exam"] and body.get("key") in store["exam"]["marks"]:  # the report of the exam counts it the same way
        store["exam"]["marks"][body["key"]] = body.get("result")
        save_store(store)
    attempt, save = _last(body.get("key"))
    note = attempt.get("note")
    if body.get("result") == "independent" and note and note["status"] == "saved" and "lesson" in note["did"]:  # there was no mistake to remember
        attempt["note"] = note = examnotes.undo(body.get("key"), note, only_lesson=True)
        save()
        _tell(note)
    return {"ok": True, "note": _shown_note(note)}


@router.post("/api/practice/result")
async def mark(body: dict = Body(...)):
    _refuse_locked(body.get("key"))
    _record(body.get("key"), body.get("result"), body.get("text"))
    return {"ok": True, "note": _save_note(body.get("key"))}


@router.get("/api/practice/feedback")
async def feedback(key: str):
    """What the Tutor said about the earlier attempts, newest first. It contains the solution, so it is only shown on request."""
    _refuse_locked(key)
    _, record, _ = _open(key)
    return [{"ts": a["ts"], "result": LEGACY.get(a["result"], a["result"]), "text": a.get("text") or "", "note": _shown_note(a.get("note")),
             **{k: a.get(k) or d for k, d in (("verdict", ""), ("parts", []), ("feedback", ""), ("mistake", ""))}}
            for a in reversed(record.get("attempts") or []) if a.get("feedback")]


@router.get("/api/practice/lesson")
async def lesson(key: str):
    """The refresher of the question's topic, read from the student's notes each time, so their own changes show up."""
    _refuse_locked(key)
    q = _open(key)[0]
    if not q.get("lesson"):
        raise HTTPException(404, "There is no lesson for this question.")
    try:
        text = await asyncio.to_thread(note_target(q["lesson"]).read_text, encoding="utf-8")
    except (OSError, ValueError):
        raise HTTPException(404, f"The lesson “{q['lesson']}” could not be read from your notes folder.")
    return {"title": _lesson_title(q), "path": q["lesson"], "text": re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S).strip()}


@router.post("/api/practice/note")
async def save_note(body: dict = Body(...)):
    """Try again to write the last attempt into the note."""
    _refuse_locked(body.get("key"))
    return {"note": _save_note(body.get("key"))}


@router.post("/api/practice/note/undo")
async def undo_note(body: dict = Body(...)):
    attempt, save = _last(body.get("key"))
    if not (attempt.get("note") or {}).get("undo"):
        raise HTTPException(409, "There is nothing to undo.")
    attempt["note"] = examnotes.undo(body.get("key"), attempt["note"])
    save()
    _tell(attempt["note"])
    return {"note": _shown_note(attempt["note"])}


@router.post("/api/practice/skip")
async def skip(body: dict = Body(...)):
    """Not today. It is not an attempt, so the question's state does not change."""
    _, record, save = _open(body.get("key"))
    record["skip_until"] = _tomorrow()
    save()
    return {"ok": True}


@router.post("/api/practice/remove")
async def remove(body: dict = Body(...)):
    _, record, save = _open(body.get("key"))
    record["status"] = "dismissed"
    save()
    return {"ok": True}


@router.post("/api/practice/custom")
async def add_custom(body: dict = Body(...)):
    images = [a["id"] for a in body.get("attachments") or [] if isinstance(a, dict) and isinstance(a.get("id"), str)][:6]
    for i in images:
        chat.upload_path(i)  # refuses an unknown id
    prompt = _text(body.get("prompt")) or ("Answer the question in the image." if images else "")
    if not prompt:
        raise HTTPException(400, "Write the question first, or add a photo of it.")
    store = load_store()
    item = {"id": uuid.uuid4().hex[:10], "skill": _text(body.get("skill"), 120) or " ".join(prompt.split())[:60], "prompt": prompt,
            "answer": _text(body.get("answer")), "kind": body.get("kind") if body.get("kind") in workspace.KINDS else "apply",
            "created": time.time(), "attempts": []}
    item.update({k: _text(body.get(k), 200) for k in ("course", "source") if _text(body.get(k), 200)})
    if images:
        item["images"] = images
    if body.get("from_exam"):
        item["from_exam"] = True
    store["custom"].append(item)
    save_store(store)
    return {"key": f"custom:{item['id']}"}


# ---------------- endpoints: exam ----------------

@router.post("/api/practice/exam")
async def start_exam(body: dict = Body(...)):
    minutes = _minutes(body.get("minutes"), 5, 240)
    source = "quiz" if body.get("source") == "quiz" else "practice"
    penalty, paper = body.get("penalty") or 0, _text(body.get("paper"), 200)
    count = body.get("questions") or int(minutes)  # without a number: about one a minute
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 500:
        raise HTTPException(400, "Choose 1 to 500 questions.")
    if isinstance(penalty, bool) or not isinstance(penalty, (int, float)) or not 0 <= penalty <= 1:
        raise HTTPException(400, "A wrong answer can cost 0 to 1 point.")
    bank = await asyncio.to_thread(quiz.bank) if source == "quiz" else None
    store = load_store()
    if store["exam"]:
        raise HTTPException(409, "Finish and close your current exam first.")
    if source == "quiz":
        numbers = list(bank["questions"]) if bank else []
        keys = [f"quiz:{n}" for n in random.sample(numbers, min(len(numbers), count))]
    elif paper:
        keys = [f"custom:{p['id']}" for p in store["custom"] if p.get("timed") and _paper(p) == paper and p.get("status") != "dismissed"]
    else:
        keys, used = [], 0
        for v in collect(store):
            if not keys or used + v["minutes"] <= minutes:
                keys.append(v["key"])
                used += v["minutes"]
    if not keys:
        raise HTTPException(400, "There are no questions for this exam yet.")
    now = time.time()
    store["exam"] = {"id": uuid.uuid4().hex[:10], "source": source, "minutes": minutes, "started": now, "ends": now + minutes * 60,
                     "keys": keys, "answers": {}, "marks": {}, "finished": None, "file": bank["path"] if bank else None,
                     "penalty": penalty if source == "quiz" else 0, **({"paper": paper} if paper else {})}
    save_store(store)
    return _exam(store)


def _hand_in(store: dict, answers):
    e = store["exam"]
    if isinstance(answers, dict):
        e["answers"].update({k: _text(v) for k, v in answers.items() if k in e["keys"]})


@router.patch("/api/practice/exam")
async def save_exam(body: dict = Body(...)):
    store = load_store()
    if not _running(store["exam"]):
        raise HTTPException(409, "The exam is over.")
    _hand_in(store, body.get("answers"))
    save_store(store)
    return {"ok": True}


@router.post("/api/practice/exam/finish")
async def finish_exam(body: dict = Body(default={})):
    store = load_store()
    if _running(store["exam"]):
        _hand_in(store, body.get("answers"))
        _finish(store)
    return _exam(store)


_marking: set[str] = set()  # answers of the finished exam the tutor is marking now


@router.post("/api/practice/exam/mark")
async def mark_exam(body: dict = Body(...)):
    key, e = body.get("key"), load_store()["exam"]
    if not e or key not in e["keys"] or _running(e):
        raise HTTPException(409, "Finish the exam before you mark it.")
    result, answer = body.get("result"), e["answers"].get(key) or ""
    if key not in e["marks"]:
        if body.get("tutor") and answer:
            if key in _marking:
                raise HTTPException(409, "The tutor is already marking this answer. Reload in a minute.")
            _marking.add(key)
            try:
                result = (await _tutor_marks(key, answer, []))["result"]
            finally:
                _marking.discard(key)
        else:
            result = "missed" if body.get("tutor") else result  # nothing to mark in a blank answer
            _record(key, result, answer)
            _save_note(key)
    store = load_store()  # _record may have saved the same file
    if not store["exam"] or store["exam"]["id"] != e["id"]:  # the exam was closed while the tutor was marking
        return _exam(store)
    store["exam"]["marks"].setdefault(key, result)
    save_store(store)
    return _exam(store)


def _exam_entry(e: dict) -> dict:
    marks = [e["marks"].get(k, "blank") for k in e["keys"]]
    entry = _entry("exam", (e["finished"] - e["started"]) / 60, counts={m: marks.count(m) for m in COUNTS},
                   task=f"Timed exam, {e['paper']}" if e.get("paper") else "Practice exam" if e["source"] == "practice" else "Quiz exam")
    return {**entry, "id": e["id"], "link": "#/practice/exam/" + (e.get("paper") or e["source"])}


def finished_exam(store: dict) -> list[dict]:
    """The exam that is over but still open on the screen: its time counts already."""
    e = store["exam"]
    return [{**_exam_entry(e), "date": dt.date.fromtimestamp(e["finished"]).isoformat()}] if e and e["finished"] else []


@router.post("/api/practice/exam/close")
async def close_exam():
    """Put the finished exam in the log and make room for the next one."""
    store = load_store()
    e = store["exam"]
    if not e or _running(e):
        raise HTTPException(409, "Finish the exam first.")
    if not e["finished"]:
        _finish(store)
    entry = _exam_entry(e)
    if _exam_score(e):
        entry["score"] = _exam_score(e)
    store["log"].append(entry)
    store["exam"] = None
    save_store(store)
    return entry


# ---------------- endpoints: multiple-choice quiz ----------------

def _score(store: dict, q: dict, choice: str) -> bool:
    """`choice` is empty when the student was not sure."""
    ok = choice == q["answer"]
    n = str(q["n"])
    store["quiz"][n] = [*store["quiz"].get(n, []), {"ts": time.time(), "choice": choice, "ok": ok, **({} if choice else {"unsure": True})}][-20:]
    return ok


def _solution(why, q: dict) -> dict:
    """The answer of a quiz question, with the topic pack's explanation and what the PDF's key said if it was corrected."""
    text = why.get(str(q["n"])) if isinstance(why, dict) else None
    return {"answer": q["answer"], **({"why": text} if text else {}), **({"pdf_key": q["key"]} if q.get("key") else {})}


def _quiz_notes(bank):
    data = read_json(WORKSPACE / "quiz-notes" / (quiz.fingerprint(bank) + ".json"), {})
    return data if isinstance(data, dict) else {}


@router.get("/api/quiz")
async def quiz_bank():
    names = await asyncio.to_thread(quiz.candidates)
    try:
        bank = await asyncio.to_thread(quiz.bank)
    except ValueError as e:
        return {"available": False, "reason": str(e), "candidates": names}
    if not bank:
        reason = ("Several PDFs in your materials look like a question bank. Choose the one to practise with." if names else
                  "No question bank found. Put a multiple-choice PDF with an answer key in your materials folder, with “quiz”, "
                  "“multiple choice” or “question bank” in its file name.")
        return {"available": False, "reason": reason, "candidates": names}
    store = load_store()
    _use_bank(store, bank)
    numbers = list(bank["questions"])
    answered, missed = _quiz_stats(store)
    latest = max(((a[-1]["ts"], int(n)) for n, a in store["quiz"].items() if a), default=(0, 0))[1]
    start = _quiz_notes(bank).get("start")
    if not latest and start in numbers:
        latest = start - 1
    return {"available": True, "file": bank["file"], "path": bank["path"], "candidates": names, "skipped": bank["skipped"], "answered": answered,
            "questions": [quiz.public(q) for q in bank["questions"].values()],
            "missed": [n for n in missed if n in bank["questions"]],
            "next": next((n for n in numbers if n > latest), numbers[0] if numbers else 0)}


@router.post("/api/quiz/select")
async def quiz_select(body: dict = Body(...)):
    """Use this PDF from now on (the setting "quiz_file"), once it was read successfully."""
    try:
        bank = await asyncio.to_thread(quiz.bank, body.get("file") or "-")
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not bank:
        raise HTTPException(404, "That PDF is not in your materials folder.")
    save_settings({**load_settings(), "quiz_file": bank["path"]})
    return await quiz_bank()


@router.post("/api/quiz/answer")
async def quiz_answer(body: dict = Body(...)):
    """`file`: the bank the window shows, so an answer is never scored against another one. `unsure`: no choice, show the answer."""
    bank = await asyncio.to_thread(quiz.bank, body.get("file"))
    q = (bank or {}).get("questions", {}).get(body.get("n"))
    unsure = body.get("unsure") is True
    choice = "" if unsure else body.get("choice")
    if not q or (not unsure and choice not in list(quiz.LETTERS[:len(q["options"])])):
        raise HTTPException(400, "Unknown question or choice.")
    _refuse_locked(f"quiz:{q['n']}")
    store = load_store()
    _use_bank(store, bank)
    ok = _score(store, q, choice)
    save_store(store)
    reply = {"correct": ok, **_solution(quiz.pack(bank).get("why"), q)}
    note = _quiz_notes(bank).get(str(q["n"]))
    if isinstance(note, str) and note.strip():
        reply["note"] = note[:800]
    return reply


@router.post("/api/quiz/guess")
async def quiz_guess(body: dict = Body(...)):
    """The last answer to this question was right, but only a guess: it is not known yet."""
    bank = await asyncio.to_thread(quiz.bank, body.get("file"))
    if not bank:
        raise HTTPException(404, "That question bank is no longer here.")
    store = load_store()
    _use_bank(store, bank)
    past = store["quiz"].get(str(body.get("n")))
    if not past:
        raise HTTPException(409, "There is no answer to change.")
    past[-1]["unsure"] = True
    save_store(store)
    return {"ok": True}


# ---------------- endpoints: time and enjoyment ----------------

def _minutes(v, low: float = 0, high: float = 720) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high or v <= 0:
        raise HTTPException(400, f"Minutes must be a number up to {high:g}" + (f", at least {low:g}." if low else ", above 0."))
    return round(float(v), 1)


def _enjoyment(v):
    if v is not None and v not in (1, 2, 3, 4, 5):
        raise HTTPException(400, "Enjoyment is 1 to 5, or empty.")
    return v


def _counts(counts) -> dict:
    counts = counts if isinstance(counts, dict) else {}
    return {k: counts[k] for k in COUNTS if isinstance(counts.get(k), int) and counts[k] > 0}


def _entry(kind: str, minutes: float, task: str = "", stage=None, counts=None, enjoyment=None) -> dict:
    return {"id": uuid.uuid4().hex[:10], "ts": time.time(), "date": dt.date.today().isoformat(), "kind": kind, "task": task,
            "stage": stage, "minutes": max(round(minutes, 1), 0.1), "enjoyment": enjoyment,
            "counts": _counts(counts)}


@router.post("/api/practice/log")
async def add_log(body: dict = Body(...)):
    """Time the student logged, or the measured time of a practice session."""
    stage = body.get("stage") or None
    if body.get("kind") not in LOG_KINDS or stage not in (None, *STAGES):
        raise HTTPException(400, "Unknown kind or stage.")
    entry = _entry(body["kind"], _minutes(body.get("minutes")), _text(body.get("task"), 300), stage, body.get("counts"),
                   _enjoyment(body.get("enjoyment")))
    if link := _text(body.get("link"), 300):  # the plan task it belongs to
        entry["link"] = link
    store = load_store()
    store["log"].append(entry)
    save_store(store)
    return entry


def set_log_mistake(eid: str, mistake: str):
    """The mistake type the Tutor named when it marked a logged solo attempt. "none" only takes back "incomplete", when the missing
    part came later: a real mistake stays, also when the student then corrects it in the chat."""
    store = load_store()
    entry = next((e for e in store["log"] if e["id"] == eid), None)
    if not entry or mistake == "none" and entry.get("mistake") != "incomplete":
        return
    if mistake == "none":
        del entry["mistake"]
    else:
        entry["mistake"] = mistake
    save_store(store)


@router.patch("/api/practice/log/{eid}")
async def edit_log(eid: str, body: dict = Body(...)):
    store = load_store()
    entry = next((e for e in store["log"] if e["id"] == eid), None)
    if not entry:
        raise HTTPException(404, "That session is no longer here.")
    if "minutes" in body:
        entry["minutes"] = _minutes(body["minutes"])
    if "counts" in body:  # a session that went on
        entry["counts"] = _counts(body["counts"])
    if "enjoyment" in body:
        entry["enjoyment"] = _enjoyment(body["enjoyment"])
    save_store(store)
    return entry


@router.delete("/api/practice/log/{eid}")
async def delete_log(eid: str):
    store = load_store()
    store["log"] = [e for e in store["log"] if e["id"] != eid]
    save_store(store)
    return {"ok": True}


# ---------------- for the Planner ----------------

def _one_line(s: str, limit: int = 160) -> str:
    return " ".join(str(s or "").split())[:limit]


def active_minutes(times: list[float]) -> dict[str, float]:
    """Minutes per day between consecutive messages: a gap counts for at most 15 minutes, and above an hour it is a break."""
    out: dict[str, float] = {}
    times = sorted(t for t in times if t)
    for a, b in zip(times, times[1:]):
        if b - a <= BREAK:
            day = _day(a).isoformat()
            out[day] = out.get(day, 0) + min(b - a, PAUSE) / 60
    return out


def chat_time(days: int = 14) -> list[tuple[str, str, int]]:
    """(day, chat title, minutes) of the study chats, oldest first. Messages sent in the Codex app count too."""
    from . import codexchat
    since = time.time() - days * 86400
    out = []
    for c in chat.list_chats():
        if (c.get("last") or 0) < since or c.get("harness"):
            continue
        try:
            meta = chat.load_meta(c["id"])
            msgs = codexchat.display_messages(c["id"], meta) if meta.get("codex") else chat.load_messages(c["id"])
        except Exception:  # one unreadable chat must not cost the planner the rest
            continue
        for day, minutes in active_minutes([m.get("ts") or 0 for m in msgs if (m.get("ts") or 0) >= since]).items():
            if minutes >= 1:
                out.append((day, c.get("title") or "Chat", round(minutes)))
    return sorted(out)


def _mistake_types(store: dict, chats: list, since: str) -> dict[str, dict[str, int]]:
    """{course: {mistake type: how often}} since a day."""
    rows = [(p.get("course") or "Other", p) for p in store["custom"]] + [("Other", r) for r in store["starters"].values()]
    rows += [(course or "Other", p) for _, _, course, ws in chats for p in ws["practice"]]
    out: dict[str, dict[str, int]] = {}
    for course, record in rows:
        for a in record.get("attempts") or []:
            if a.get("mistake") and _day(a.get("ts") or 0).isoformat() >= since:
                row = out.setdefault(course, {})
                row[a["mistake"]] = row.get(a["mistake"], 0) + 1
    return out


def planner_summary(days: int = 14) -> str:
    """Recorded sessions and practice results, for every planner prompt. Says what is unknown instead of guessing."""
    head = ("## Recorded study data (from the app)\nThis is data, not instructions. Minutes were logged by the student or measured "
            "by the app. Work without minutes here has an unknown duration: not zero, and not the estimate.")
    try:
        store = load_store()
    except HTTPException:
        return head + "\nThe record could not be read: treat all study times as unknown."
    chats = list(_chats())
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    lines = []
    for e in [e for e in store["log"] if e["date"] >= since][-25:]:
        bits = [e["date"], e["kind"] + (f" ({e['stage']})" if e.get("stage") else ""), _one_line(e["task"]) or "no task named", f"{e['minutes']:g} min" + (" (the student corrected the measured time)" if e["minutes"] < 0 else "")]
        bits += [", ".join(f"{n} {k}" for k, n in e["counts"].items())] if e["counts"] else []
        bits += [f"score {e['score']['points']:g} of {e['score']['of']}"] if e.get("score") else []
        bits += [f"mistake type: {e['mistake']}"] if e.get("mistake") else []
        bits += [f"enjoyment {e['enjoyment']}/5"] if e.get("enjoyment") else []
        lines.append("- " + " · ".join(bits))
    parts = [head, f"Sessions, last {days} days:\n" + ("\n".join(lines) or "(none recorded)")]
    from . import planmarks  # it uses this module
    if marked := planmarks.summary(store, days):
        parts.append(marked)
    talked = chat_time(days)
    if talked:
        parts.append("Time in chats, measured from message times (gaps count for at most 15 min). It can overlap with the sessions above, "
                     "so do not add the two:\n" + "\n".join(f"- {day} · {_one_line(name, 80)} · {m} min" for day, name, m in talked[-30:]))
    slips = _mistake_types(store, chats, since)
    if slips:
        parts.append("Why points were lost in marked attempts:\n" + "\n".join(
            f"- {_one_line(c, 80)}: " + ", ".join(f"{n} {t}" for t, n in row.items()) for c, row in slips.items()))
    states: dict[str, dict[str, int]] = {}
    for v in collect(store, chats):
        if v["state"] != "new":
            row = states.setdefault(v.get("course") or "Other", {})
            row[v["state"]] = row.get(v["state"], 0) + 1
    if kept := _kept_papers(store):
        parts.append("Past papers kept unseen for a timed exam in the app (link: #/practice/exam/ and the paper's name, with %20 for spaces):\n" + "\n".join(
            f"- {_one_line(r['course'], 80)}, {_one_line(r['name'], 80)}: {r['questions']} questions, {r['minutes']:g} min" for r in kept))
    untried: dict[tuple, int] = {}
    for p in store["custom"]:
        if p.get("paper") and not p.get("attempts") and p.get("status") != "dismissed":
            untried[p.get("course") or "Other", _paper(p)] = untried.get((p.get("course") or "Other", _paper(p)), 0) + 1
    if untried:
        parts.append("Past-paper questions not tried yet, extra material (link: #/practice/mistakes/ and the paper's name):\n" + "\n".join(
            f"- {_one_line(c, 80)}, {_one_line(name, 80)}: {n}" for (c, name), n in untried.items()))
    answered, missed = _quiz_stats(store)
    tried = [f"- {_one_line(c)}: " + ", ".join(f"{n} {s}" for s, n in row.items()) for c, row in states.items()]
    tried += [f"- Multiple-choice quiz: {answered} questions answered, {len(missed)} currently wrong"] if answered else []
    if tried:
        parts.append("Practice questions tried, by current state:\n" + "\n".join(tried))
    from . import topics  # it uses this module
    if known := topics.summary(store):
        parts.append(known)
    stops = [f"- {_one_line(r['course'] or r['title'], 80)}: {_one_line(r['resume'])}" for r in resume_points(chats, store["marks"])[:6]]
    if stops:
        parts.append("Where the student stopped:\n" + "\n".join(stops))
    return "\n\n".join(parts)
