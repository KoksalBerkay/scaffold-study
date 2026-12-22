"""Studying a multiple-choice bank by topic: repeat what is due, a one-page lesson, the topic's questions, the missed ones again.

The lessons are prepared in advance and no model is involved. They come from the student's own topic pack,
workspace/topics/<fingerprint of the bank>.json (quiz.fingerprint), which is private and never in the repository:
  {"course": "…",
   "topics": [{"id": "ip", "title": "…", "minutes": 30, "lesson": "Markdown", "questions": [7, 17]}],   in study order
   "why": {"7": "Markdown explanation of the answer, shown after answering"},
   "corrections": {"11": {"answer": "C", "options": [optional, repaired texts]}},      where the PDF's key is wrong
   "extra": [{"n": 201, "text": "…", "options": ["…"], "answer": "B", "source": "…"}],  questions from other papers
   "helped": [7]}                                                 read with help before, never answered alone

Answers are the normal quiz history in practice.json, so quiz rounds, exams and topics share one record. A question counts
once per day: missed or guessed it returns tomorrow, then after 3, 7 and 14 days. Right on two different days makes it safe,
and a topic is ready when all its questions are safe."""
from __future__ import annotations

import asyncio
import datetime as dt
import time

from fastapi import Body, HTTPException

from . import practice, quiz
from .chat import router

GAPS = (1, 3, 7, 14)  # days until a question returns, by on how many days in a row it was right
SAFE = 2
REVIEW = 8            # older questions at the start of a topic session, about 5 minutes
ROUND = 20            # questions of a session that only repeats


def state(attempts: list[dict]) -> dict:
    """{"streak": days in a row it was right without guessing, "due": date or None when never answered}."""
    streak, last = 0, None
    for a in attempts or []:
        day = dt.date.fromtimestamp(a["ts"])
        if not a["ok"] or a.get("unsure"):
            streak = 0
        elif last is None or day > last:  # right again on the day it was missed is not known yet
            streak += 1
        last = day
    return {"streak": streak, "due": last + dt.timedelta(days=GAPS[min(streak, len(GAPS) - 1)]) if last else None}


def load(bank: dict, store: dict) -> dict | None:
    """The pack with only the questions that exist, and the state of each: {"course", "topics", "states"}."""
    data = quiz.pack(bank)
    topics = [{**t, "questions": [n for n in t.get("questions") or [] if n in bank["questions"]]}
              for t in data.get("topics") or [] if t.get("id") and t.get("title")]
    topics = [t for t in topics if t["questions"]]
    if not topics:
        return None
    states = {n: state(store["quiz"].get(str(n))) for t in topics for n in t["questions"]}
    return {"course": data.get("course") or "Quiz", "topics": topics, "states": states, "helped": set(data.get("helped") or [])}


def _due(p: dict, today: dt.date) -> list[int]:
    """Answered questions whose day has come: the missed ones first, then the longest due."""
    due = [n for n, s in p["states"].items() if s["due"] and s["due"] <= today]
    return sorted(due, key=lambda n: (p["states"][n]["streak"] > 0, p["states"][n]["due"], n))


def _weak(p: dict, numbers) -> list[int]:
    """The missed ones, or when there are none, those that are not safe yet."""
    weak = sorted((n for n in numbers if p["states"][n]["due"] and p["states"][n]["streak"] < SAFE), key=lambda n: (p["states"][n]["streak"], p["states"][n]["due"], n))
    return [n for n in weak if not p["states"][n]["streak"]] or weak


def _mark(s: dict) -> str:
    return "new" if not s["due"] else "missed" if not s["streak"] else "safe" if s["streak"] >= SAFE else "once"


def _view(p: dict, t: dict) -> dict:
    states = [p["states"][n] for n in t["questions"]]
    marks = [_mark(s) for s in states]
    back = min((s["due"] for s in states if s["due"] and s["streak"] < SAFE), default=None)
    return {"id": t["id"], "title": t["title"], "minutes": t.get("minutes") or 30, "marks": marks, "ready": all(m == "safe" for m in marks),
            "new": marks.count("new"), "back": back.isoformat() if back else None,
            "helped": len([n for n in t["questions"] if n in p["helped"] and not p["states"][n]["due"]])}


def _next(views: list[dict], due: list[int]) -> str:
    """The id for the Continue button: the first topic with new questions, then what is due, then the weakest topic, then an exam."""
    if t := next((v for v in views if v["new"]), None):
        return t["id"]
    if due:
        return "review"
    weak = [v for v in views if not v["ready"]]
    return max(weak, key=lambda v: v["marks"].count("missed"))["id"] if weak else "exam"


async def _bank() -> dict:
    try:
        bank = await asyncio.to_thread(quiz.bank)
    except ValueError as e:
        raise HTTPException(404, str(e))
    if not bank:
        raise HTTPException(404, "No question bank is chosen. Choose one in the Quiz tab.")
    return bank


async def _open() -> tuple[dict, dict, dict]:
    bank = await _bank()
    store = practice.load_store()
    practice._use_bank(store, bank)
    p = load(bank, store)
    if not p:
        raise HTTPException(404, "There are no topics for this question bank.")
    return bank, store, p


@router.get("/api/topics")
async def overview():
    _, _, p = await _open()
    due = _due(p, dt.date.today())
    views = [_view(p, t) for t in p["topics"]]
    return {"course": p["course"], "topics": views, "due": len(due), "next": _next(views, due)}


@router.get("/api/topics/{tid}")
async def session(tid: str):
    """What one session asks. The answers come one by one from /api/quiz/answer."""
    bank, store, p = await _open()
    due = _due(p, dt.date.today())
    asked = {"course": p["course"], "file": bank["path"]}
    show = lambda numbers: [quiz.public(bank["questions"][n]) for n in numbers]  # noqa: E731
    if tid == "review":
        numbers = due or _weak(p, p["states"])
        return {**asked, "id": tid, "title": "Repeat what is due" if due else "Your weak questions", "lesson": "", "read": True,
                "review": [], "questions": show(numbers[:ROUND])}
    t = next((t for t in p["topics"] if t["id"] == tid), None)
    if not t:
        raise HTTPException(404, "That topic is not in your topics.")
    review = due[:REVIEW]
    new = [n for n in t["questions"] if not p["states"][n]["due"]]
    # all answered before: its weak ones, or all of them when it is opened although nothing is weak
    questions = new or [n for n in _weak(p, t["questions"]) if n not in review] or [n for n in t["questions"] if n not in review]
    out = {**asked, "id": tid, "title": t["title"], "lesson": t.get("lesson") or "", "read": tid in store["topics"],
           "review": show(review), "questions": show(questions)}
    if not new and not review:  # nothing to do today: say so before anything is asked again
        views = [_view(p, x) for x in p["topics"]]
        after = next((v for v in views if v["id"] == _next(views, due)), None)
        out["finished"] = {**_view(p, t), "next": after and after["id"] != tid and {"id": after["id"], "title": after["title"]} or None}
    return out


@router.post("/api/topics/{tid}/read")
async def read(tid: str, body: dict = Body(default={})):
    _, store, p = await _open()
    if tid not in {t["id"] for t in p["topics"]}:
        raise HTTPException(404, "That topic is not in your topics.")
    store["topics"].setdefault(tid, time.time())
    practice.save_store(store)
    return {"ok": True}


def summary(store: dict) -> str:
    """The state of every topic for the planner prompts, or "" without a topic pack."""
    try:
        bank = quiz.bank()
        p = load(bank, store) if bank and store.get("quiz_source") in (None, bank["path"]) else None
    except ValueError:
        return ""
    if not p:
        return ""
    rows = []
    for v in (_view(p, t) for t in p["topics"]):
        n = len(v["marks"])
        text = "ready" if v["ready"] else "not started" if v["new"] == n else f"{n - v['new']} of {n} answered, {v['marks'].count('missed')} missed or guessed, {v['marks'].count('safe')} safe"
        rows.append(f"- {v['title']} (#/practice/topics/{v['id']}): {text}")
    return (f"Quiz topics of {p['course']}, in study order. Ready means every question was right on two different days. "
            f"{len(_due(p, dt.date.today()))} older questions are due today:\n" + "\n".join(rows))
