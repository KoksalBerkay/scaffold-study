"""Study planner: setup wizard → Context / Time Estimates / Study Plan / Quick Plan."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
from pathlib import Path

from . import llm, materials
from .config import WORKSPACE, load_settings, notes_dir, render_prompt, write_atomic
from .files import parse_file_blocks, write_note

DEFAULT_PLAN_DIR = "Study Plan"
PLAN_FILES = ["Quick Plan", "Study Plan", "Time Estimates", "Context"]

# Added in code to every planner prompt, also the linked Codex one, so a customized prompt keeps them. No braces: the
# Codex header is a format string.
PLANNING_RULES = """

## Realistic planning (added by the app)
These rules win over "fill each day". The student's own explicit wishes win over these rules.
- Day sizes: plan every day for the daily time budget (hours_per_day in the Quick Plan). The app also lets the student choose a day that is one or two hours longer. For those hours add up to two more tasks of about 60 minutes at the end of the day, with the word "extra" in the time bracket: (~60 min, extra). Extra tasks are never owed: do not carry them over and do not mention them when they are not done.
- Order: the app shows the day's tasks in the order you write them. Put the most valuable one first, so that a day that falls apart after one task was still useful.
- Actionable starts: every task names the exact file, the question or pages, and after the minutes what to do first.
- Priorities: tasks with explicit due dates first, upcoming exam preparation second, and assignments without deadlines third. Use actual dates, honor the student's stated priorities, and do not assume a task belongs to a particular course.
- Priority levels: when the plan files give exams a level (for example must pass, good chance, extra chance), a lower level never takes time from a higher one, not even when its exam comes first. If time is short, cut the lowest level first.
- Decisions that belong to the student: which exams they sit, the priority levels, exam dates, the daily hours, and dropping a course. Never change these, or anything under a "Decisions" heading in the plan files, on your own. If a change looks wise, ask one short question, say what you would change and why, and leave the files as they are until they answer.
- Check-ins are small: update the Quick Plan, and add one line for the day to the done log (the "Done" section of the Study Plan, or of the Quick Plan if there is none). Do not rewrite the other files at a check-in. Change them only for new facts (a new date, a decision, a new week), and then only the lines concerned.
- The student marks tasks in the app, and the app then ticks them, adds them to the Done list and records the minutes. Do not add them twice. What is left for you: plan the rest of a partly done task, put a "not today" task back in its queue, and take finished work out of the queues.
- Partial work counts. Write where it stopped and the minutes, and plan only what is left.
- Missed tasks go back into their course's queue, in their old place, and are planned again when it is that course's turn. Never stack them on the next day, never keep a list of missed or overdue tasks, and do not comment on the delay.
- Estimate by stage, and say which one you used: first encounter (learning it: 3-5 times the exam time), guided (solving it with help: 2-3 times), independent (solving it alone: 1-1.5 times), retry of a mistake (short: up to 1 time). One question can need several stages on different days. Reading a solution completes none of them.
- Use recorded minutes for calibration, compared only with the same stage. Chat time is measured from message times: it is real study time even when the student reported nothing. Never invent a duration: a task without recorded, measured or reported minutes has an unknown duration.
- Enjoyment ratings are optional. Use them only to choose between equally useful tasks or to vary a day.
- Keep the Quick Plan format exactly as it is: the same headings, one checklist line per task, "~N min". Add no sections for day sizes or stages. Multiple-choice quiz tasks may link to the app's quiz with #/practice/quiz/ followed by the first question number. If the recorded data lists quiz topics, plan that course by topic instead of by question number: #/practice/topics/ followed by the topic id for one topic (lesson, its questions, and the older ones that are due), #/practice/topics/review for what is due or still weak, #/practice/exam/quiz for a timed round. Retries of questions from a graded exam may link to #/practice/mistakes/ followed by the paper's date, with %20 for spaces. A timed exam of a past paper that the recorded data lists as kept unseen links to #/practice/exam/ followed by the paper's name, never to its PDF, which can show the solutions. A task may start with a short self-checking warm-up: #/drills/sql, #/drills/algebra, #/drills/architecture (Computer Architecture), #/drills/analysis (Analysis II), #/drills/networks (Computer Networks calculations) or #/drills/processes (Operating Systems). It never replaces past-exam work. The app opens a task at its own first step, so name the parts exactly: the question numbers of the linked paper in the task's name ("Q4, Q6 and Q9"), a question from another paper as "First do Q4 of [paper](#/practice/mistakes/...)", drill exercises in bold by their exact name or linked as #/drills/sql/ followed by the exercise id, and the note to read first as a [[wikilink]].
"""


def session_data() -> str:
    from . import practice  # practice uses chat, which uses this module
    return practice.planner_summary()


def plan_dir() -> str:
    """The plan's folder inside the notes folder (Settings → Folders → Study plan folder)."""
    name = (load_settings().get("plan_folder") or "").strip().strip("/")
    return name or DEFAULT_PLAN_DIR


def setup_path() -> Path:
    return WORKSPACE / "planner_setup.json"


def load_setup() -> dict | None:
    p = setup_path()
    return json.loads(p.read_text()) if p.exists() else None


def plan_file(name: str) -> Path:
    if "/" in name or name.startswith("."):
        raise ValueError("Bad plan file name")
    return notes_dir() / plan_dir() / f"{name}.md"


def read_plan() -> dict[str, str]:
    return {n: plan_file(n).read_text() for n in PLAN_FILES if plan_file(n).exists()}


def read_plan_extras() -> dict[str, str]:
    """Other markdown files the student keeps in the plan folder (e.g. "Past Exam Coverage")."""
    d = notes_dir() / plan_dir()
    if not d.is_dir():
        return {}
    return {p.stem: p.read_text() for p in sorted(d.glob("*.md"))
            if p.stem not in PLAN_FILES and not p.name.startswith(".")}


def today_str() -> str:
    d = dt.date.today()
    return f"{d.isoformat()} ({d.strftime('%A')})"


async def with_heartbeat(coro, stage: str, detail: str = ""):
    """Run a coroutine, yielding progress events every second; the last item is ('result', value)."""
    task = asyncio.create_task(coro)
    start = asyncio.get_event_loop().time()
    try:
        while not task.done():
            yield {"type": "status", "stage": stage, "detail": detail, "heartbeat": True,
                   "elapsed": round(asyncio.get_event_loop().time() - start)}
            await asyncio.wait({task}, timeout=1.0)
        yield ("result", task.result())
    finally:
        if not task.done():
            task.cancel()


def _format_setup(setup: dict) -> str:
    lines = []
    lines.append(f"Plan period: {setup.get('start')} to {setup.get('end')}")
    lines.append(f"Hours per study day: {setup.get('hours_per_day')}")
    lines.append(f"Study days: {', '.join(setup.get('days') or []) or 'every day'}")
    lines.append(f"Typical session length: {setup.get('session_minutes')} min")
    lines.append("Courses:")
    for c in setup.get("courses", []):
        if not c.get("included", True):
            continue
        lines.append(
            f"- {c['name']}: exam date {c.get('exam_date') or 'unknown'}; credits {c.get('credits') or 'unknown'}; "
            f"confidence: {c.get('confidence') or 'unknown'}"
            + (f"; note: {c['note']}" if c.get("note") else ""))
    if setup.get("preferences"):
        lines.append(f"Student preferences, in their words: {setup['preferences']}")
    return "\n".join(lines)


async def _write_blocks(text: str) -> list[str]:
    written = []
    for path, content in parse_file_blocks(text):
        name = Path(path).stem
        if name not in PLAN_FILES:
            continue
        write_note(f"{plan_dir()}/{name}.md", content)
        written.append(name)
    return written


async def generate(setup: dict):
    root = Path(setup["materials_path"]).expanduser()
    setup_path().parent.mkdir(parents=True, exist_ok=True)
    setup_path().write_text(json.dumps(setup, indent=2))

    yield {"type": "status", "stage": "scan", "detail": "Reading every file in your materials folder"}
    courses = await asyncio.to_thread(materials.scan, root)
    include = {c["name"] for c in setup.get("courses", []) if c.get("included", True)}
    inventory = await asyncio.to_thread(materials.inventory_text, root, courses, include)
    n_files = sum(len(c["files"]) for c in courses if c["name"] in include)
    yield {"type": "status", "stage": "scan", "detail": f"Inventory ready: {n_files} files in {len(include)} courses"}

    system = render_prompt("planner", today=today_str()) + PLANNING_RULES
    existing = read_plan()
    user = "SETUP:\n" + _format_setup(setup) + "\n\nINVENTORY:\n" + inventory
    if existing:
        user += "\n\nEXISTING FILES:\n" + "\n\n".join(f"### {k}.md\n{v}" for k, v in existing.items())
    else:
        user += "\n\nEXISTING FILES: none (first plan)."
    user += "\n\n" + session_data()

    text = None
    async for ev in with_heartbeat(llm.complete("planner", system, [{"role": "user", "content": user}]),
                                   "thinking", "Estimating time per question and building your plan"):
        if isinstance(ev, tuple):
            text = ev[1]
        else:
            yield ev
    written = await _write_blocks(text)
    if "Quick Plan" not in written:
        raise llm.LLMError("The planner did not return a Quick Plan. Try again or switch the planner model.")
    yield {"type": "done", "written": written}


async def log_progress(text: str):
    existing = read_plan()
    if not existing:
        raise llm.LLMError("No plan yet. Create one first.")
    ticked = []
    qp = existing.get("Quick Plan", "")
    for line in qp.splitlines():
        if re.match(r"\s*- \[[xX]\]", line):
            ticked.append(line.strip())
    system = render_prompt("plan_updater", today=today_str()) + PLANNING_RULES
    user = ("PLAN FILES:\n" + "\n\n".join(f"<<<FILE notes/{plan_dir()}/{k}.md\n{v}\nFILE>>>" for k, v in existing.items())
            + "\n\nTICKED TASKS IN THE APP:\n" + ("\n".join(ticked) or "(none)")
            + "\n\n" + session_data() + "\n\nSTUDENT'S PROGRESS LOG:\n" + text)
    out = None
    async for ev in with_heartbeat(llm.complete("planner", system, [{"role": "user", "content": user}]),
                                   "thinking", "Recalibrating estimates and rescheduling"):
        if isinstance(ev, tuple):
            out = ev[1]
        else:
            yield ev
    written = await _write_blocks(out)
    yield {"type": "done", "written": written}


def task_text(line: str) -> str:
    """A checklist line without its box: how a task is recognised when lines have moved."""
    return re.sub(r"^\s*[-*] \[[ xX]\]\s*", "", line).strip()


def toggle(line: int, checked: bool, name: str = "Quick Plan", text: str | None = None) -> str:
    """Tick a checklist line. `text` (the task as the UI saw it) guards against stale line numbers."""
    p = plan_file(name)
    lines = p.read_text().split("\n")
    i = line - 1
    if text is not None and not (0 <= i < len(lines) and task_text(lines[i]) == task_text(text)):
        matches = [j for j, l in enumerate(lines) if re.match(r"\s*[-*] \[[ xX]\]", l) and task_text(l) == task_text(text)]
        if not matches:
            raise ValueError("This task changed since the page loaded. Reload the plan and try again.")
        i = matches[0]
    if not (0 <= i < len(lines)) or not re.match(r"\s*[-*] \[[ xX]\]", lines[i]):
        raise ValueError("That line is not a checklist item")
    lines[i] = re.sub(r"\[[ xX]\]", "[x]" if checked else "[ ]", lines[i], count=1)
    write_atomic(p, "\n".join(lines))
    return p.read_text()
