"""Tutor chat: Tutor ⇄ Reviewer loop, attachments, tools, and background agents
(Note-taker, Memory updater, Chat summary)."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
import uuid
import weakref
from pathlib import Path

from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from . import fastpath, llm, materials
from .config import (WORKSPACE, course_memory_path, get_course_memory, get_memory, load_settings, materials_dir,
                     memory_path, notes_dir, read_json, render_prompt, write_atomic)
from .files import normalize_math, notes_tree, note_target
from .planner import plan_dir, plan_file, today_str, with_heartbeat

router = APIRouter()

CHATS = WORKSPACE / "chats"
UPLOADS = WORKSPACE / "uploads"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
TEXT_EXT = {".md", ".txt", ".csv", ".tex", ".py", ".java", ".c", ".h", ".cpp", ".hpp", ".js", ".ts", ".sql", ".json",
            ".yaml", ".yml", ".html", ".css", ".sh", ".m", ".r", ".go", ".rs", ".kt", ".swift", ".v", ".vhd", ".asm", ".s"}
COMPACT_CHARS = 40_000
KEEP_TURNS = 6

# ---------------- event bus (background toasts) ----------------
_subscribers: set[asyncio.Queue] = set()


def broadcast(ev: dict):
    for q in list(_subscribers):
        q.put_nowait(ev)


@router.get("/api/events")
async def events():
    q: asyncio.Queue = asyncio.Queue()
    _subscribers.add(q)

    async def gen():
        try:
            yield "data: {\"type\": \"hello\"}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20)
                    yield f"data: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            _subscribers.discard(q)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ---------------- storage ----------------

def chat_dir(cid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]{6,32}", cid):
        raise HTTPException(400, "Bad chat id")
    return CHATS / cid


def load_meta(cid: str) -> dict:
    p = chat_dir(cid) / "meta.json"
    if not p.exists():
        raise HTTPException(404, "Chat not found")
    data = read_json(p)
    if data is None:
        raise HTTPException(503, "This chat is being saved. Try again in a moment.")
    return data


def save_meta(meta: dict, create: bool = False):
    d = chat_dir(meta["id"])
    if not create and not d.exists():
        raise ChatGone()
    d.mkdir(parents=True, exist_ok=True)
    meta["updated"] = time.time()
    write_atomic(d / "meta.json", json.dumps(meta, indent=2))


def load_messages(cid: str) -> list[dict]:
    p = chat_dir(cid) / "transcript.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except Exception:
                pass  # a partially written last line: ignore it
    return out


class ChatGone(Exception):
    pass


def append_message(cid: str, msg: dict):
    d = chat_dir(cid)
    if not d.exists():
        raise ChatGone()  # the chat was deleted while the tutor was answering
    with open(d / "transcript.jsonl", "a") as f:
        f.write(json.dumps(msg) + "\n")


def read_summary(cid: str) -> str:
    p = chat_dir(cid) / "summary.md"
    return p.read_text() if p.exists() else ""


FOLDERS_FILE = CHATS / "folders.json"
TEST_FOLDER = "Reviewer tests"


def load_folders() -> list[dict]:
    data = read_json(FOLDERS_FILE, [])
    return data if isinstance(data, list) else []


def save_folders(folders: list[dict]):
    CHATS.mkdir(parents=True, exist_ok=True)
    write_atomic(FOLDERS_FILE, json.dumps(folders, indent=2))


def ensure_folder(name: str) -> str:
    folders = load_folders()
    for f in folders:
        if f["name"] == name:
            return f["id"]
    f = {"id": uuid.uuid4().hex[:10], "name": name, "created": time.time()}
    save_folders(folders + [f])
    return f["id"]


def chat_course(meta: dict) -> str | None:
    """A chat's course is the name of the folder it is in (folders are courses)."""
    fid = meta.get("folder")
    if not fid:
        return None
    for f in load_folders():
        if f["id"] == fid and not f["name"].startswith(TEST_FOLDER):
            return f["name"]
    return None


def _folder_of(meta: dict) -> dict | None:
    return next((f for f in load_folders() if f["id"] == meta.get("folder")), None)


def course_materials_dir(meta: dict) -> str | None:
    """The materials folder for this chat's course: set in the folder's course settings, or matched by name."""
    f = _folder_of(meta)
    if f and f.get("materials_folder"):
        return f["materials_folder"]
    return materials.match_course(materials_dir(), chat_course(meta))


def _harness_title(meta: dict) -> str:
    m = re.match(r"\[harness\] (\S+) review=(True|False)", meta.get("title") or "")
    if not m:
        return meta.get("title") or "Test"
    nice = {"eigenvalues": "Eigenvalues", "sql-grouping": "SQL grouping", "gauss-sphere": "Gauss's law"}.get(m[1], m[1])
    return f"{nice} · Reviewer {'on' if m[2] == 'True' else 'off'}"


@router.get("/api/chats")
def list_chats():
    out, linked = [], []
    if CHATS.exists():
        for d in CHATS.iterdir():
            m = d / "meta.json"
            if not m.exists():
                continue
            meta = read_json(m)
            if not isinstance(meta, dict) or meta.get("kind") == "planner":
                continue  # half-written/damaged, or the study-plan chat (shown under Study plan)
            if meta.get("exercise") and not (d / "transcript.jsonl").exists():
                continue  # opened beside an exercise, and nothing was asked
            if meta.get("harness") and not meta.get("folder"):
                # show test conversations in their own folder, with readable titles
                meta["folder"] = ensure_folder(TEST_FOLDER)
                meta["title"] = _harness_title(meta)
                write_atomic(d / "meta.json", json.dumps(meta, indent=2))
            item = {k: meta.get(k) for k in ("id", "title", "updated", "created", "task", "folder", "harness", "badge")}
            item["last"] = last_activity(d, meta)
            if meta.get("codex"):
                item["codex"] = True
                linked.append(item)
            out.append(item)
    if linked:
        from . import codexlink
        threads = {}
        for c in linked:
            threads[c["id"]] = (read_json(CHATS / c["id"] / "meta.json") or {}).get("codex", {}).get("thread")
        times = codexlink.updated_times([t for t in threads.values() if t])
        for c in linked:
            tr = CHATS / c["id"] / "transcript.jsonl"
            own = tr.stat().st_mtime if tr.exists() else 0  # a turn sent from Scaffold (linking itself is not activity)
            c["last"] = max(own, times.get(threads[c["id"]]) or 0) or c["last"]  # also counts turns made in the Codex app
    return sorted(out, key=lambda x: -(x["last"] or 0))


def last_activity(d: Path, meta: dict) -> float:
    """When the chat last got a message (not when a background job touched its metadata)."""
    t = meta.get("created") or 0
    tr = d / "transcript.jsonl"
    if tr.exists():
        t = max(t, tr.stat().st_mtime)
    return t


@router.get("/api/chat-folders")
def get_folders():
    return load_folders()


@router.post("/api/chat-folders")
def create_folder(body: dict = Body(...)):
    name = (body.get("name") or "").strip() or "New folder"
    f = {"id": uuid.uuid4().hex[:10], "name": name[:60], "created": time.time()}
    save_folders(load_folders() + [f])
    return f


@router.patch("/api/chat-folders/{fid}")
def rename_folder(fid: str, body: dict = Body(...)):
    folders = load_folders()
    for f in folders:
        if f["id"] == fid:
            if "name" in body:
                f["name"] = (body["name"] or "").strip()[:60] or f["name"]
            if "collapsed" in body:
                f["collapsed"] = bool(body["collapsed"])
    save_folders(folders)
    return folders


@router.get("/api/course-folders")
def course_folders():
    """Folders a course can be connected to: notes folders and materials folders (two levels deep)."""
    def dirs(root: Path | None) -> list[str]:
        if not root or not root.is_dir():
            return []
        out = []
        for d in sorted(root.iterdir()):
            if d.is_dir() and not d.name.startswith("."):
                out.append(d.name)
                out += [f"{d.name}/{x.name}" for x in sorted(d.iterdir()) if x.is_dir() and not x.name.startswith(".")]
        return out
    from .planner import plan_dir
    return {"notes": [d for d in dirs(notes_dir()) if not d.startswith(plan_dir())], "materials": dirs(materials_dir())}


@router.patch("/api/chat-folders/{fid}/course")
def set_course_folders(fid: str, body: dict = Body(...)):
    """Connect a course folder in the sidebar to its notes folder and its materials folder."""
    folders = load_folders()
    for f in folders:
        if f["id"] == fid:
            for k in ("notes_folder", "materials_folder"):
                if k in body:
                    f[k] = (body.get(k) or "").strip().strip("/")
    save_folders(folders)
    return folders


@router.delete("/api/chat-folders/{fid}")
def delete_folder(fid: str):
    """Delete a folder; its chats move back to the top level (never deleted)."""
    save_folders([f for f in load_folders() if f["id"] != fid])
    if CHATS.exists():
        for d in CHATS.iterdir():
            m = d / "meta.json"
            if m.exists():
                meta = read_json(m)
                if isinstance(meta, dict) and meta.get("folder") == fid:
                    meta["folder"] = None
                    write_atomic(m, json.dumps(meta, indent=2))
    return {"ok": True}


@router.post("/api/chats")
def create_chat(body: dict = Body(default={})):
    cid = uuid.uuid4().hex[:12]
    meta = {"id": cid, "title": body.get("title") or "", "created": time.time(), "task": body.get("task"),
            "pinned_files": body.get("pinned_files") or [], "notes_touched": [], "harness": bool(body.get("harness")),
            "badge": body.get("badge"),
            "folder": body.get("folder") if body.get("folder") in {f["id"] for f in load_folders()} else None}
    if body.get("exercise"):
        meta["exercise"] = body["exercise"]  # {"kind", "id"}: this chat is shown beside that exercise (exercise.py)
    if body.get("solo"):
        meta["solo"] = str(body["solo"])[:40]  # the id of the log entry of the attempt this chat marks (practice.py)
    if meta["task"] and not meta["harness"]:
        from . import projects
        # a lab or an exam project: its own new Codex thread in the project folder, started by the first message
        thread = projects.new_thread(meta["pinned_files"])
        if thread:
            meta["project"] = {k: thread[k] for k in ("cwd", "model", "effort")}
            if thread["provider"] != "codex":
                meta["engine"] = {k: thread[k] for k in ("provider", "model", "effort")}
                meta["project"].update(model=None, effort=None)  # Codex has its own default if it is chosen later
        meta["folder"] = meta["folder"] or task_folder(meta)
    save_meta(meta, create=True)
    return meta


def task_folder(meta: dict) -> str | None:
    """The course folder for a chat started from a plan task: the one of earlier chats in the same project, otherwise the
    one connected to the materials folder the task's file is in."""
    from . import projects
    root = projects.chat_project(meta)
    folders = load_folders()
    if root:
        for m in CHATS.glob("*/meta.json"):
            other = read_json(m)
            if isinstance(other, dict) and other.get("folder") and (other.get("codex") or {}).get("cwd") == str(root):
                return other["folder"]
    base = materials_dir()
    path = next((p for p in map(projects.link_path, meta.get("pinned_files") or []) if p), None)
    if not base or not path or base not in path.resolve().parents:
        return None
    rel = str(path.resolve().relative_to(base))
    for f in folders:
        connected = course_materials_dir({"folder": f["id"]})
        if connected and rel.startswith(connected.rstrip("/") + "/"):
            return f["id"]
    return None


@router.get("/api/chats/{cid}")
def get_chat(cid: str):
    from . import codexchat, jobs
    running = jobs.running(f"chat:{cid}")  # read first: once it is false, the answer is already in the messages below
    meta = load_meta(cid)
    msgs = codexchat.display_messages(cid, meta) if meta.get("codex") else load_messages(cid)
    from . import workspace
    from .notesagent import load_cards
    return {"meta": meta, "messages": msgs, "summary": read_summary(cid), "queue": load_queue(cid),
            "running": running, "context": codexchat.context_of(meta), "notes": load_cards(cid),
            "workspace": None if meta.get("kind") == "planner" else workspace.public(cid),
            "auto_notes_here": auto_notes_here(cid, load_settings())}


@router.patch("/api/chats/{cid}")
def rename_chat(cid: str, body: dict = Body(...)):
    meta = load_meta(cid)
    if "title" in body:
        meta["title"] = (body.get("title") or "").strip()[:120] or meta["title"]
    if "folder" in body:
        fid = body.get("folder")
        meta["folder"] = fid if fid in {f["id"] for f in load_folders()} else None
    p = chat_dir(cid) / "meta.json"
    write_atomic(p, json.dumps(meta, indent=2))  # moving/renaming must not reorder by "updated"
    return meta


@router.put("/api/chats/{cid}/model")
def choose_model(cid: str, body: dict = Body(...)):
    """Who answers next in this chat: {"provider", "model", "effort"}, or {} for the Tutor's model from Settings. The
    conversation goes along (handoff.py). An answer that is being written is finished by the assistant that started it."""
    from . import handoff
    meta = load_meta(cid)
    cfg = {k: body.get(k) or "" for k in ("provider", "model", "effort")} if body.get("provider") else None
    if cfg and (cfg["provider"] not in llm.PROVIDERS or not cfg["model"]):
        raise HTTPException(400, "Pick a model first.")
    try:
        handoff.choose(meta, cfg)
    except ValueError as e:
        raise HTTPException(400, str(e))
    write_atomic(chat_dir(cid) / "meta.json", json.dumps(meta, indent=2))  # not an activity: keeps the place in the list
    return meta


@router.delete("/api/chats/{cid}")
async def delete_chat(cid: str):  # async: cancelling the job must happen on the event loop
    from . import jobs
    jobs.cancel(f"chat:{cid}")  # do not let the model keep answering a chat that is gone
    d = chat_dir(cid)
    if d.exists():
        shutil.rmtree(d)
    return {"ok": True}


# ---------------- uploads ----------------

def _upload_record(uid: str, name: str, path: Path) -> dict:
    ext = path.suffix.lower()
    kind = "image" if ext in IMAGE_EXT else ("pdf" if ext == ".pdf" else ("text" if ext in TEXT_EXT else "file"))
    return {"id": uid, "name": name, "kind": kind, "url": f"/api/uploads/{uid}"}


@router.post("/api/uploads")
async def upload(file: UploadFile = File(...)):
    UPLOADS.mkdir(parents=True, exist_ok=True)
    name = file.filename or "pasted.png"
    ext = Path(name).suffix.lower() or ".png"
    uid = uuid.uuid4().hex[:16]
    p = UPLOADS / f"{uid}{ext}"
    p.write_bytes(await file.read())
    write_atomic(UPLOADS / f"{uid}.json", json.dumps({"name": name, "file": p.name}))
    return _upload_record(uid, name, p)


def upload_path(uid: str) -> tuple[Path, str]:
    if not re.fullmatch(r"[a-f0-9]{16}", uid):
        raise HTTPException(400)
    meta = UPLOADS / f"{uid}.json"
    if not meta.exists():
        raise HTTPException(404)
    m = read_json(meta)
    if not isinstance(m, dict):
        raise HTTPException(404)
    return UPLOADS / m["file"], m["name"]


@router.get("/api/uploads/{uid}")
def get_upload(uid: str):
    p, _ = upload_path(uid)
    return FileResponse(p)


@router.post("/api/materials/page")
def attach_material_page(body: dict = Body(...)):
    """Render a page of a material file as an image attachment."""
    root = materials_dir()
    if not root:
        raise HTTPException(400, "No materials folder")
    src = materials.safe_path(root, body["file"])
    page = int(body.get("page", 1))
    img = materials.render_page(src, page)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:16]
    dst = UPLOADS / f"{uid}.png"
    shutil.copy(img, dst)
    name = f"{src.name} · p.{page}"
    write_atomic(UPLOADS / f"{uid}.json", json.dumps({"name": name, "file": dst.name}))
    return _upload_record(uid, name, dst)


@router.get("/api/materials/list")
def materials_list():
    root = materials_dir()
    if not root:
        return {"root": None, "files": []}
    return {"root": str(root), "files": [
        {"rel": str(p.relative_to(root)), "pages": materials.page_count(p)} for p in materials.iter_files(root)]}


def expand_attachments(atts: list[dict]) -> tuple[str, list[str]]:
    """Returns extra text for the model and a list of image paths."""
    text_parts, images = [], []
    for a in atts or []:
        try:
            p, name = upload_path(a["id"])
        except HTTPException:
            continue
        ext = p.suffix.lower()
        if ext in IMAGE_EXT:
            images.append(str(p))
        elif ext == ".pdf":
            body = materials.read_pages(p, None, max_chars=15000)
            text_parts.append(f"[Attached PDF: {name}]\n{body}")
            for i in (1, 2):
                try:
                    images.append(str(materials.render_page(p, i)))
                except Exception:
                    break
        elif ext in TEXT_EXT:
            text_parts.append(f"[Attached file: {name}]\n{p.read_text(errors='replace')[:15000]}")
        else:
            text_parts.append(f"[Attached file: {name}. This file type cannot be read here. "
                              "Tell the student to export it as PDF or paste a screenshot.]")
    return "\n\n".join(text_parts), images


# ---------------- context for the tutor ----------------

TOOL_RE = re.compile(r"<<TOOL\s+(\w+)\s*(\{.*?\})?\s*>>", re.S)

TOOL_PROTOCOL = """
## Tool calls
The context attached to the student's latest message (materials, plan, notes, other chats) is already loaded. If you need something that is not there, reply with ONLY tool lines, nothing else, for example:
<<TOOL read_material {"file": "Course/Exams/paper.pdf", "pages": "2-3"}>>
<<TOOL view_page {"file": "Course/Exams/paper.pdf", "page": 2}>>
Available tools:
- search_materials {"query": "..."}: find pages in the student's materials.
- read_material {"file": "<path relative to the materials folder>", "pages": "1-3"}: page text.
- view_page {"file": "...", "page": n}: the page as an image (formulas, diagrams, tables, handwriting).
- read_note {"path": "<path in the notes folder>"}: an existing note.
- read_chat_summary {"id": "<chat id>"}: what happened in another chat.
You then get the results and write your reply. At most 2 tool rounds. Never mix tool lines with a reply to the student.
"""


def _materials_listing(root: Path | None, limit: int = 160) -> str:
    if not root:
        return "(no materials folder selected)"
    files = [str(p.relative_to(root)) for p in materials.iter_files(root)]
    out = "\n".join(f"- {f}" for f in files[:limit])
    if len(files) > limit:
        out += f"\n- … {len(files) - limit} more"
    return out or "(empty)"


def _rel(root: Path | None, link: str) -> str | None:
    if not root:
        return None
    try:
        return str(materials.safe_path(root, link).relative_to(root))
    except Exception:
        return None


def _exam_rules(text: str) -> str:
    """The sections of the plan's Context page about the rules of the exams: what is allowed, given and scored."""
    found = re.findall(r"^#{2,4} [^\n]*\bexam (?:rules?|formats?)\b[^\n]*\n(.*?)(?=^#{1,4} |\Z)", text, re.I | re.M | re.S)
    return "\n\n".join(s.strip() for s in found)[:4000]


def build_context(meta: dict, user_text: str) -> tuple[str, str, list[str], list[str]]:
    """Returns (context for the tutor, material excerpt for the reviewer, what was found, for the activity log)."""
    root = materials_dir()
    parts = [f"Today is {today_str()}."]
    if meta.get("exercise"):
        from . import exercise
        text, images, found = exercise.context(meta["exercise"])  # what is on the screen, instead of whatever the course files match
        return f"{parts[0]}\n\n{text}", text, found, images
    material_used = []
    found: list[str] = []
    extra_images: list[str] = []

    if meta.get("task"):
        parts.append(f"## This chat was started from a study-plan task\n{meta['task']}")
    from . import workspace
    saved = workspace.for_tutor(meta["id"])
    if saved:
        parts.append(saved)
        found.append("Read your exercise workspace")
    for link in meta.get("pinned_files") or []:
        rel = _rel(root, link)
        if rel and (root / rel).is_file():  # a pinned file that was moved or deleted must not break every answer
            text = materials.read_pages(root / rel, None, max_chars=12000)
            if not materials.has_text(root / rel):
                # scanned PDF: give the tutor the first pages as images instead of empty text
                for pg in (1, 2, 3):
                    try:
                        extra_images.append(str(materials.render_page(root / rel, pg)))
                    except Exception:
                        break
                text = f"(Scanned PDF without a text layer: its first {len(extra_images)} pages are attached as images.)"
                found.append(f"{Path(rel).name} is a scan: reading its pages as images")
            block = f"## Pinned material: {rel}\n{text}"
            parts.append(block)
            material_used.append(block)
            found.append(f"Opened {Path(rel).name} from your plan task")

    if root and user_text.strip():
        course_dir = course_materials_dir(meta)
        hits = materials.search(root, user_text, k=4, prefer=course_dir)
        pinned_rel = {_rel(root, l) for l in meta.get("pinned_files") or []}
        if hits and hits[0]["file"] not in pinned_rel:
            # the student usually names one paper by its date or title: give the tutor that whole file, not only snippets
            best = hits[0]["file"]
            full = materials.read_pages(root / best, None, max_chars=9000)
            if full.strip():
                block = f"## Best-matching material (full text): {best}\n{full}"
                parts.append(block)
                material_used.append(block)
                found.append(f"Opened {Path(best).name} (best match for your message)")
        if hits:
            found.append("Found matching pages: " + ", ".join(f"{Path(h['file']).name} p.{h['page']}" for h in hits))
            block = "## Material pages that match the student's message\n" + "\n\n".join(
                f"[{h['file']} · page {h['page']}]\n{h['text'][:1200]}" for h in hits)
            parts.append(block)
            material_used.append(block)

    qp = plan_file("Quick Plan")
    if qp.exists():
        parts.append("## The student's Quick Plan (this week)\n" + qp.read_text()[:3500])
        found.append("Read your Quick Plan")

    ctx = plan_file("Context")
    if ctx.exists() and (rules := _exam_rules(ctx.read_text())):
        parts.append("## Exam rules, from the student's plan\n" + rules)

    parts.append("## Materials folder\n" + _materials_listing(root))

    tree = [n["path"] for n in notes_tree() if not n["path"].startswith(plan_dir() + "/")]
    parts.append("## Existing notes\n" + ("\n".join(f"- {t}" for t in tree[:120]) or "(none yet)"))
    if tree:
        found.append(f"Checked {len(tree)} existing notes")
    for t in (meta.get("notes_touched") or [])[-2:]:
        try:
            parts.append(f"## Note from this chat: {t}\n" + note_target(t).read_text()[:6000])
        except Exception:
            pass

    others = []
    for c in list_chats()[:12]:
        if c["id"] == meta["id"] or c.get("harness"):
            continue
        s = read_summary(c["id"])
        others.append(f"- {c['id']}: {c['title'] or 'untitled'}" + (f" (summary: {' '.join(s.split())[:200]}…)" if s else ""))
    if others:
        parts.append("## Other chats\n" + "\n".join(others))
        found.append(f"Looked at {len(others)} earlier chats")
    if not found:
        found.append("No materials folder yet: teaching from the conversation only")

    return "\n\n".join(parts), "\n\n".join(material_used), found, extra_images


async def run_tool(name: str, args: dict) -> tuple[str, list[str]]:
    root = materials_dir()
    try:
        if name == "search_materials":
            hits = materials.search(root, args.get("query", ""), k=5, prefer=args.get("_course_dir")) if root else []
            return "\n\n".join(f"[{h['file']} · page {h['page']}]\n{h['text'][:1200]}" for h in hits) or "No matches.", []
        if name == "read_material":
            p = materials.safe_path(root, args["file"])
            return materials.read_pages(p, args.get("pages")) or "(no text on those pages; try view_page)", []
        if name == "view_page":
            p = materials.safe_path(root, args["file"])
            img = materials.render_page(p, int(args.get("page", 1)))
            return f"(page {args.get('page', 1)} of {args['file']} attached as an image)", [str(img)]
        if name == "read_note":
            return note_target(args["path"]).read_text()[:12000], []
        if name == "read_chat_summary":
            return read_summary(args["id"]) or "(no summary yet)", []
    except Exception as e:
        return f"Tool error: {e}", []
    return f"Unknown tool {name}", []


def history_for_model(cid: str, messages: list[dict], info: dict | None = None) -> list[dict]:
    """Compaction: if the chat is long, the summary replaces older turns. `info` reports what happened."""
    messages = [m for m in messages if m.get("role") in ("user", "assistant")]
    total = sum(len(m.get("content") or "") for m in messages)
    summary = read_summary(cid)
    msgs = messages
    prefix = []
    try:
        forced = (load_meta(cid).get("compact_ts") or 0) if (CHATS / cid / "meta.json").exists() else 0
    except HTTPException:
        forced = 0
    if forced and summary and any((m.get("ts") or 0) < forced for m in messages):
        msgs = [m for m in messages if (m.get("ts") or 0) >= forced]  # /compact: only what came after it
        prefix = [{"role": "user", "content": f"(Summary of the earlier part of this chat)\n{summary}"},
                  {"role": "assistant", "content": "Understood. Continuing from there."}]
    elif total > COMPACT_CHARS and summary:
        msgs = messages[-KEEP_TURNS * 2:]
        prefix = [{"role": "user", "content": f"(Summary of the earlier part of this chat)\n{summary}"},
                  {"role": "assistant", "content": "Understood. Continuing from there."}]
    if info is not None:
        info.update({"chars": total, "limit": COMPACT_CHARS, "compacted": bool(prefix),
                     "summarized": len(messages) - len(msgs) if prefix else 0})
    out = []
    n_user = sum(1 for m in msgs if m["role"] == "user")
    seen_user = 0
    for m in msgs:
        item = {"role": m["role"], "content": m.get("model_content") or m.get("content") or ""}
        if m["role"] == "user":
            seen_user += 1
            if seen_user > n_user - 2:  # only the last two user turns keep their images
                item["images"] = m.get("image_paths") or []
        if out and out[-1]["role"] == item["role"]:
            # two user messages in a row (a steer, or an unanswered message): merge them
            out[-1] = {**out[-1], "content": out[-1]["content"] + "\n\n" + item["content"],
                       "images": (out[-1].get("images") or []) + (item.get("images") or [])}
        else:
            out.append(item)
    return prefix + out


# "\n" before letters is a line break ("\nNext step") unless a LaTeX command starts there ("\nabla", "\neq", "\nu")
_N_LATEX = (r"n(?:u|e|i|abla|eq|eg|ot|otin|mid|leq|geq|less|gtr|sim|cong|exists|parallel|subseteq|supseteq|vdash|vDash|atural"
            r"|earrow|warrow|rightarrow|leftarrow|Rightarrow|Leftarrow|triangleleft|triangleright|olimits|onumber|ewline"
            r"|ewcommand|ormalsize|oindent)(?![A-Za-z])")
_WORD = r"(?=[A-Za-z]{2,})(?!n(?!" + _N_LATEX[1:] + "))"
_ESC = re.compile(r"\\\\|\\" + _WORD + r"|\\(?![\"\\/bfnrtu])")
_LATEX_LIKE = re.compile(r"\\\\|\\(?=[bfrt][A-Za-z])|\\" + _WORD + r"|\\(?![\"\\/bfnrtu])")


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


def parse_json(text: str) -> dict | None:
    """The first JSON object in a model reply. Models often put LaTeX in JSON strings without escaping the
    backslashes, e.g. \\lambda or \\frac): repair those instead of failing or silently corrupting them."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    raw = m.group(0)

    def load(src: str):
        try:
            data = json.loads(src)
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def double(rx, src):
        return rx.sub(lambda mm: mm.group(0) if mm.group(0) == "\\\\" else "\\\\", src)

    data = load(raw)
    # \f \b \t \r are valid JSON escapes, but "\frac", "\beta", "\theta", "\rho" are LaTeX: re-read if we see them
    if data is not None and any(re.search(r"[\x08\x0c\t\r][A-Za-z]", t) for t in _strings(data)):
        data = load(double(_LATEX_LIKE, raw)) or data
    if data is None:
        data = load(double(_ESC, raw))
    return data


# ---------------- the main loop ----------------

SOURCE_KEEP = 12_000  # characters of source material kept on an answer for the Notes reviewer
TOOL_LABEL = {"search_materials": "Searching your materials for", "read_material": "Reading", "view_page": "Looking at",
              "read_note": "Opening note", "read_chat_summary": "Checking an earlier chat"}
ISSUE_LABEL = {"correctness": "Correctness", "completeness": "Missing step", "gave_answer": "Gave the answer away",
               "feedback": "Feedback on your attempt", "memory": "Your preferences", "clarity": "Clarity"}
# only a wrong reply is sent back: helping too much, too little or in other words never blocks an answer
NOT_BLOCKING = {"gave_answer", "completeness", "clarity"}


def _model_name(role: str) -> str:
    r = load_settings()["roles"].get(role, {})
    return " · ".join(x for x in (r.get("model") or r.get("provider"), r.get("effort")) if x)


REVISE_PROMPT = ("REVIEWER FEEDBACK. Fix every point and return the full revised message for the student, nothing else. "
                 "Keep all correct teaching from your draft; change only what the points require:\n")


RECENT_MAX = 6000  # characters of each recent message the Reviewer sees in full


def review_input(user_msg: dict, prior: list[dict], material_used: str, draft: str, rounds: list[dict]) -> str:
    """What the Reviewer sees (also used by the agent audit, so tests check exactly what the app sends)."""
    msgs = [m for m in prior[-6:] if m.get("role") in ("user", "assistant")]

    def shown(m: dict) -> str:
        # recent messages are shown whole; a very long one keeps its start and its end (where a question's answer
        # usually is) and says what was left out, so a cut is never mistaken for an unfinished or unanswered question
        t = m.get("content") or ""
        if len(t) <= RECENT_MAX:
            return t
        half = RECENT_MAX // 2
        return (t[:half] + f"\n[… {len(t) - 2 * half} characters of this message left out here for length; "
                "the student saw all of it …]\n" + t[-half:])
    recent = "\n\n".join(f"{'STUDENT' if m['role'] == 'user' else 'TUTOR'}: {shown(m)}" for m in msgs)
    earlier = "\n".join(f"Round {i + 1}: " + "; ".join(f"[{x.get('type')}] {x.get('fix', '')}" for x in rd["issues"])
                        for i, rd in enumerate(rounds) if rd.get("issues"))
    return (f"STUDENT'S LATEST MESSAGE:\n{user_msg.get('model_content') or user_msg.get('content')}\n\nRECENT CONVERSATION:\n{recent or '(start of chat)'}"
            f"\n\nMATERIAL THE TUTOR USED:\n{material_used[:14000] or '(none)'}"
            + (f"\n\nYOUR EARLIER FEEDBACK (this draft is a revision):\n{earlier}" if earlier else "")
            + f"\n\nTUTOR'S DRAFT:\n{draft}")


async def review_loop(draft: str, user_msg: dict, prior: list[dict], material_used, images: list[str],
                      course: str | None, settings: dict, act, revise, review: dict, used_tools: bool = True, rules: str = ""):
    """Reviewer ⇄ author rounds. `revise(feedback, n)` yields events and finally ("result", new_draft).
    A routine continuation with nothing to check skips them (fastpath.py; never when the Tutor `used_tools`).
    `material_used` is a string, or a function that builds it, called again before every round (so a revision's
    tool results and file edits reach the Reviewer).
    Yields events, and ("draft", text) whenever the draft changes. Fills `review` in place."""
    if not settings.get("review"):
        yield act("approved", "Review is off: showing the draft")
        return
    if settings.get("fast_path", True) and fastpath.routine(user_msg, prior, draft, used_tools):
        yield act("approved", "Routine continuation with nothing new to check: review skipped")
        review["skipped"], review["final"] = "routine", "skipped"
        return
    rsys = render_prompt("reviewer", course=course) + (f"\n\n# The rules this answer had to follow. They come before the ones above\n{rules}" if rules else "")
    max_rounds = int(settings.get("max_review_rounds", 2))
    for r in range(max_rounds + 1):
        draft = normalize_math(draft)  # Scaffold fixes math delimiters itself: never spend a review round on them
        yield act("review", f"Reviewer is checking the draft ({_model_name('reviewer')})" if r == 0 else "Reviewer is checking the revision")
        material = await asyncio.to_thread(material_used) if callable(material_used) else material_used
        rin = review_input(user_msg, prior, material, draft, review["rounds"])
        verdict = None
        try:
            async for ev in with_heartbeat(llm.complete("reviewer", rsys, [{"role": "user", "content": rin, "images": images}]),
                                           "reviewing", "Is everything correct?"):
                if isinstance(ev, tuple):
                    verdict = parse_json(ev[1])
                else:
                    yield ev
            if verdict is None:
                yield act("review", "Reviewer's reply could not be read; asking again")
                again = await llm.complete("reviewer", rsys, [{"role": "user", "content": rin + "\n\nReply with valid JSON only. Escape every backslash in strings as \\\\.",
                                                               "images": images}])
                verdict = parse_json(again)
        except llm.LLMError as e:
            # the reviewer could not run (usage limit, signed out, network): a finished draft is worth more than an error
            yield act("issues", f"Reviewer could not run: showing the draft unreviewed ({e})")
            review["rounds"].append({"verdict": "unavailable", "issues": []})
            review["final"] = "best_effort"
            review["student_note"] = ("The reviewer could not run, so this answer is unreviewed." if r == 0 else
                                      "The reviewer could not check the revised answer, so this version is not fully reviewed.")
            return
        if verdict is None:
            yield act("issues", "Reviewer's reply could not be read twice: showing the draft unreviewed")
            review["rounds"].append({"verdict": "unreadable", "issues": []})
            review["final"] = "best_effort"
            review["student_note"] = "The reviewer's check could not be read, so this answer is unreviewed."
            return
        issues = [i for i in (verdict.get("issues") or []) if isinstance(i, dict) and i.get("type") not in NOT_BLOCKING]
        if not issues:
            verdict = {**verdict, "verdict": "approve", "student_note": ""}
        review["rounds"].append({"verdict": verdict.get("verdict"), "issues": issues})
        if verdict.get("student_note"):
            review["student_note"] = verdict["student_note"]
        yield {"type": "review", "round": r + 1, "verdict": verdict.get("verdict"), "issues": issues}
        if verdict.get("verdict") != "revise" or not issues:
            yield act("approved", "Reviewer approved ✓" if r == 0 else "Reviewer approved the revision ✓")
            break
        yield act("issues", f"Reviewer sent it back with {len(issues)} issue{'s' if len(issues) != 1 else ''}",
                  issues=[{"label": ISSUE_LABEL.get(i.get("type"), i.get("type") or "Issue"), "fix": i.get("fix", "")} for i in issues])
        if r == max_rounds:
            yield act("issues", "Review limit reached: showing the best version")
            break
        fb = "\n".join(f"- [{i.get('type')}] {i.get('where', '')}: {i.get('fix', '')}" for i in issues)
        yield act("revise", f"Tutor is fixing {len(issues)} issue{'s' if len(issues) != 1 else ''}")
        try:
            async for ev in revise(fb, len(issues)):
                if isinstance(ev, tuple):
                    draft = ev[1] or draft
                    yield ("draft", draft)
                else:
                    yield ev
        except llm.LLMError as e:
            yield act("issues", f"The revision could not run: showing the draft as it is ({e})")
            review["final"] = "best_effort"
            review["student_note"] = "The reviewer found issues, but the fix could not run, so they are not corrected in this answer."
            return
    last = review["rounds"][-1]["verdict"] if review["rounds"] else "approve"
    review["final"] = "approved" if last != "revise" else "best_effort"


_background_tasks: set = set()


async def tutor_turn(cid: str, body: dict, review: bool | None = None, background_jobs: bool = True, retry: bool = False):
    from . import handoff
    usage: list = []
    llm.usage_var.set(usage)
    meta = load_meta(cid)
    settings = load_settings()
    if review is not None:
        settings["review"] = review
    activity: list[dict] = []
    t0 = time.time()

    def act(kind: str, text: str, **extra) -> dict:
        item = {"kind": kind, "text": text, "t": round(time.time() - t0, 1), **extra}
        activity.append(item)
        return {"type": "activity", **item}

    if retry:
        msgs = load_messages(cid)
        if not msgs or msgs[-1]["role"] != "user":
            raise ValueError("Nothing to retry.")
        user_msg, prior = msgs[-1], msgs[:-1]
        images = user_msg.get("image_paths") or []
        text = user_msg.get("content", "")
    else:
        text = (body.get("text") or "").strip()
        atts = body.get("attachments") or []
        extra_text, images = expand_attachments(atts)
        user_msg = {"role": "user", "content": text, "attachments": atts, "ts": time.time(), "image_paths": images,
                    "model_content": (text + ("\n\n" + extra_text if extra_text else "")) or "(see the attached images)"}
        if body.get("steer"):
            user_msg["steer"] = True
            user_msg["model_content"] = "(I'm adding this while you were answering my previous message.)\n" + user_msg["model_content"]
        prior = load_messages(cid)
        append_message(cid, user_msg)
        if not meta.get("title"):
            meta["title"] = (text or (atts[0]["name"] if atts else "New chat"))[:70]
            save_meta(meta)
        broadcast({"type": "chats"})  # this chat moves to the top of its folder
    yield {"type": "user_saved"}
    if meta.get("last_error"):
        meta.pop("last_error", None)
        save_meta(meta)

    yield {"type": "status", "stage": "context", "detail": "Reading your materials, notes and plan"}
    if images:
        yield act("context", f"Received {len(images)} image{'s' if len(images) > 1 else ''}; the tutor will read {'them' if len(images) > 1 else 'it'}")
    context, material_used, found, extra_images = await asyncio.to_thread(build_context, meta, text)
    for f in found:
        yield act("context", f)
    if extra_images:
        user_msg = {**user_msg, "image_paths": (user_msg.get("image_paths") or []) + extra_images}
        images = (images or []) + extra_images
    course = chat_course(meta)
    # stable parts first (instructions, then the conversation), this message's context last: the provider can reuse
    # the cached prefix on every turn instead of paying for the whole prompt again
    system = render_prompt("tutor", course=course) + "\n" + TOOL_PROTOCOL + ("\n\n" + render_prompt("exercise") if meta.get("exercise") else "")
    cinfo: dict = {}
    convo = history_for_model(cid, prior + [user_msg], cinfo)
    convo[-1] = {**convo[-1], "content": convo[-1]["content"] + "\n\n=== CONTEXT FOR THIS MESSAGE (loaded by the app) ===\n" + context}
    if cinfo.get("compacted"):
        yield act("compact", f"Context compacted: {cinfo['summarized']} older messages are replaced by the chat summary")

    # ---- draft, with up to 2 tool rounds
    draft = ""
    tool_log = []
    tutor = handoff.tutor_model(meta)
    label = " · ".join(x for x in (tutor.get("model") or tutor.get("provider"), tutor.get("effort")) if x)
    yield act("draft", f"Tutor is writing a first draft ({label})")
    for round_ in range(3):
        out = None
        async for ev in with_heartbeat(llm.complete("tutor", system, convo, tutor), "drafting",
                                       "Writing the first draft" if round_ == 0 else "Continuing with what it looked up"):
            if isinstance(ev, tuple):
                out = ev[1]
            else:
                yield ev
        calls = TOOL_RE.findall(out or "")
        if not calls or round_ == 2:
            draft = TOOL_RE.sub("", out or "").strip()
            break
        results, imgs = [], []
        for name, raw in calls[:4]:
            try:
                args = json.loads(raw) if raw else {}
            except Exception:
                args = {}
            target = args.get("query") or args.get("path") or args.get("id") or ""
            if args.get("file"):
                target = Path(args["file"]).name + (f" p.{args.get('page') or args.get('pages')}" if (args.get("page") or args.get("pages")) else "")
            yield {"type": "status", "stage": "tool", "detail": f"{TOOL_LABEL.get(name, name)} {target}"}
            yield act("tool", f"{TOOL_LABEL.get(name, name)} {target}".strip())
            res, im = await run_tool(name, args)
            results.append(f"### {name} {json.dumps(args)}\n{res}")
            imgs += im
            tool_log.append({"tool": name, "args": args})
        material_used += "\n\n" + "\n\n".join(results)
        convo = convo + [{"role": "assistant", "content": out},
                         {"role": "user", "content": "TOOL RESULTS:\n" + "\n\n".join(results), "images": imgs}]
    if not draft:  # the model only asked for tools, or returned nothing
        yield act("draft", "Asking the tutor to answer directly")
        out = await llm.complete("tutor", system, convo + [{"role": "user", "content": "Write your reply to the student now. Do not call tools."}], tutor)
        draft = TOOL_RE.sub("", out or "").strip()
    if not draft:
        raise llm.LLMError("The tutor returned an empty answer. Try again, or pick another model.")
    yield act("draft", f"Draft ready ({len(draft.split())} words)")

    # ---- review loop
    async def revise(fb: str, n: int):
        convo2 = convo + [{"role": "assistant", "content": draft},
                          {"role": "user", "content": REVISE_PROMPT + fb}]
        async for ev in with_heartbeat(llm.complete("tutor", system, convo2, tutor), "revising",
                                       f"Fixing {n} issue{'s' if n != 1 else ''} the reviewer found"):
            if isinstance(ev, tuple):
                yield ("result", TOOL_RE.sub("", ev[1]).strip())
            else:
                yield ev

    review = {"enabled": bool(settings.get("review")), "rounds": [], "student_note": ""}
    # the Reviewer must see every image the Tutor saw (a screenshot sent earlier in the chat, pages it looked up)
    seen_images = list(dict.fromkeys(p for m in convo for p in (m.get("images") or [])))
    async for ev in review_loop(draft, user_msg, prior, material_used, seen_images, course, settings, act, revise, review,
                                used_tools=bool(tool_log), rules=render_prompt("exercise") if meta.get("exercise") else ""):
        if isinstance(ev, tuple):
            draft = ev[1]
        else:
            yield ev

    final = normalize_math(draft)
    asst = {"role": "assistant", "content": final, "ts": time.time(), "review": review, "tools": tool_log,
            "activity": activity, "seconds": round(time.time() - t0), "model": label, "compacted": bool(cinfo.get("compacted")),
            "usage": llm.usage_summary(usage)}
    if material_used.strip():
        asst["source"] = material_used[:SOURCE_KEEP]  # the Notes reviewer checks notes against what the Tutor really read
    append_message(cid, asst)
    meta = load_meta(cid)
    meta["context"] = {"used": cinfo.get("chars", 0) + len(final), "window": COMPACT_CHARS, "unit": "chars",
                       "compacted": bool(cinfo.get("compacted"))}
    save_meta(meta)
    yield {"type": "message", "message": asst}

    if background_jobs:
        task = asyncio.create_task(background(cid, user_msg, asst))
        _background_tasks.add(task)  # the event loop keeps only a weak reference to a task
        task.add_done_callback(_background_tasks.discard)


# ---------------- background agents ----------------


FEEDBACK_CUES = re.compile(
    r"\b(don'?t|do not|never|always|stop|instead|from now on|in general|prefer|i (like|love|hate|want|need)|"
    r"you (skipped|forgot|didn'?t|did not|should|need to|keep|are|were)|why (didn'?t|did|do) you|too (long|short|fast|slow|much|many|detailed|vague)|"
    r"confus|boring|lost (my )?attention|explain (it )?(better|more|again)|not (clear|linear|helpful)|terrible|worse|hate|annoying|"
    # explicit requests to remember something
    r"remember|keep (that|this|it|in) in mind|(note|notice) (that|this)|take note|next time|in (the )?future|going forward|"
    r"btw|by the way|i'?d (rather|prefer|like)|please (do|don'?t|stop|always|use|give|explain|tell)|"
    r"you (can|could|may) (tell|give|do|combine|merge|group|skip|show|put|write|use)|"
    # step size and pacing
    r"tiny|(small|smaller|bigger|larger|big|fewer|more|whole|one) steps?|as one|together|at once|in one go|"
    r"too (slow|easy|simple|small|big|hard)|so (slow|tiny|small)|slow(er)? down|faster|speed up)\b", re.I)


def worth_notes(asst: dict) -> bool:
    """Skip the Notes agent only for clearly trivial answers ("Good, next step: …"); /notes always works."""
    text = asst.get("content") or ""
    return len(text) >= 450 or "$$" in text or "```" in text or "|---" in text


def worth_memory(reply: str) -> bool:
    """The memory updater only matters when the student gives feedback or states a preference. It is a cheap background
    call, so the gate errs toward running: it only skips plain replies like "Okay done" or "Okay now what"."""
    return bool(FEEDBACK_CUES.search(reply or "")) or len(reply or "") > 220


def auto_notes_here(cid: str, settings: dict) -> bool:
    """Chats about a code project (labs, exam projects) get no automatic notes unless the student wants them. A chat beside a drill gets none:
    the lesson is already in the notes, and every small step of a try would add to it."""
    from . import projects
    if (load_meta(cid).get("exercise") or {}).get("kind") in ("sql", "algebra"):
        return False
    return bool(settings.get("notes_for_projects")) or not projects.chat_project(load_meta(cid))


MISTAKE_LINE = re.compile(r"mistake type\W{1,6}(\w+)", re.I)


def _log_mistake(cid: str, asst: dict):
    """A chat that marks a solo attempt names the mistake type: keep it with the logged attempt."""
    from . import practice
    entry, m = load_meta(cid).get("solo"), MISTAKE_LINE.search(asst.get("content") or "")
    if entry and m and m[1].lower() in (*practice.MISTAKES, "none"):
        practice.set_log_mistake(entry, m[1].lower())


async def background(cid: str, user_msg: dict, asst: dict):
    from . import notesagent
    llm.usage_var.set(None)  # background work is logged, not added to the answer's count
    settings = load_settings()
    jobs = [summary_job(cid)]
    if worth_memory(user_msg.get("content", "")):
        jobs.append(memory_job(cid, user_msg, asst, prev_tutor(cid)))
    if settings.get("auto_notes") and worth_notes(asst) and auto_notes_here(cid, settings):
        jobs.append(notesagent.after_answer(cid, user_msg, asst))
    _log_mistake(cid, asst)
    catch_up_later(cid)
    await asyncio.gather(*jobs, return_exceptions=True)


def prev_tutor(cid: str) -> str:
    from .codexchat import display_messages
    meta = load_meta(cid)
    msgs = display_messages(cid, meta) if meta.get("codex") else load_messages(cid)
    tutors = [m for m in msgs if m["role"] == "assistant"]
    return tutors[-2]["content"] if len(tutors) >= 2 else ""


def memory_input(course: str | None, prev: str, reply: str) -> str:
    return (f"GENERAL MEMORY FILE:\n{get_memory()}\n\n"
            + (f"COURSE: {course}\nCOURSE MEMORY FILE:\n{get_course_memory(course)}\n\n" if course
               else "COURSE: (this chat is not in a course folder; there is no course file, so leave \"course\" null)\n\n")
            + f"LATEST EXCHANGE:\nTUTOR (previous message): {prev[:5000]}"
            f"\n\nSTUDENT'S REPLY: {reply[:3000]}")


def memory_updates(data: dict, course: str | None) -> dict[str, str]:
    """The files the memory updater rewrote, as {"general"|"course": full new text}. New shape: a "general" and/or a
    "course" key with the full file (null or missing = unchanged). Old shape: one "memory" plus "scope"."""
    updates: dict[str, str] = {}
    for key in ("general", "course"):
        if isinstance(data.get(key), str) and data[key].strip():
            updates[key] = data[key]
    if not updates and isinstance(data.get("memory"), str) and data["memory"].strip():
        updates["course" if course and data.get("scope") == "course" else "general"] = data["memory"]
    if not course:
        updates.pop("course", None)  # not a course chat: there is no course file to write
    return updates


def write_memory_files(course: str | None, updates: dict[str, str]) -> list[str]:
    """Write each rewritten memory file with the per-file protections. Returns the keys actually changed on disk."""
    from .rules import drop_repeated_bullets
    written = []
    for key, mem in updates.items():
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", mem):
            continue  # backslash trap: refuse corrupted text (only this file; the other one may still be fine)
        target = course_memory_path(course) if key == "course" else memory_path()
        old = target.read_text() if target.exists() else ""
        # the model rewrites the whole file: drop new bullets that only reword one already there
        mem, _dropped = drop_repeated_bullets(old, mem)
        text = re.sub(r"\n{3,}", "\n\n", mem).strip() + "\n"
        if text == old:
            continue
        write_atomic(target, text)
        written.append(key)
    return written


EXPLICIT_MEMORY = ("THE STUDENT EXPLICITLY ASKED TO SAVE THIS TO MEMORY (with /remember or the \"Save to memory\" option). "
                   "It is a lasting rule: answer \"changed\": true and save it, worded as a rule, unless a rule that says "
                   "the same is already in one of the files. A rule that says the opposite is replaced. If the message "
                   "complains about something that went wrong, save the rule that prevents it next time.")


def _last_tutor(cid: str) -> str:
    from .codexchat import display_messages
    meta = load_meta(cid)
    msgs = display_messages(cid, meta) if meta.get("codex") else load_messages(cid)
    tutors = [m for m in msgs if m["role"] == "assistant"]
    return tutors[-1]["content"] if tutors else ""


async def remember(cid: str, text: str, context: str = "") -> dict:
    """Save what the student explicitly asked to remember (the /remember command, the notes card's "Save to memory").
    Returns {"changed": bool, "message": what to show}."""
    course = chat_course(load_meta(cid))
    prev = context or _last_tutor(cid) or "(no earlier message)"
    user = memory_input(course, prev, text) + "\n\n" + EXPLICIT_MEMORY
    try:
        out = await llm.complete("background", render_prompt("memory_updater"), [{"role": "user", "content": user}])
    except Exception as e:
        return {"changed": False, "message": f"Memory was not saved: {str(e)[:200]}"}
    data = parse_json(out)
    if data is None:
        return {"changed": False, "message": "Memory was not saved: the memory updater gave no usable answer. Try again."}
    written = write_memory_files(course, memory_updates(data, course)) if data.get("changed") else []
    if not written:
        return {"changed": False, "message": "Already in memory: nothing new to save."}
    summary = data.get("change_summary") or "Memory updated"
    where = {("course",): course, ("general",): "All courses"}.get(tuple(written), f"All courses + {course}")
    message = f"{where}: {summary}"
    broadcast({"type": "memory", "summary": message, "chat": cid})
    return {"changed": True, "message": message}


async def memory_job(cid: str, user_msg: dict, asst: dict, prev: str):
    try:
        if not prev:
            return  # criticism refers to an earlier tutor message
        course = chat_course(load_meta(cid))
        user = memory_input(course, prev, user_msg["content"])
        out = await llm.complete("background", render_prompt("memory_updater"), [{"role": "user", "content": user}])
        data = parse_json(out)
        if not (data and data.get("changed")):
            return
        written = write_memory_files(course, memory_updates(data, course))
        if written:
            summary = data.get("change_summary") or "Memory updated"
            if written == ["course"]:
                summary = f"{course}: {summary}"
            elif len(written) == 2:
                summary = f"General + {course}: {summary}"
            broadcast({"type": "memory", "summary": summary, "chat": cid})
    except ChatGone:
        pass
    except Exception as e:
        broadcast({"type": "bg_error", "title": "Memory update failed", "message": str(e)[:200]})


async def _codex_side(cid: str, meta: dict, after: float) -> list[dict]:
    """The last messages a linked chat got in the Codex app itself, which Scaffold's own transcript does not have."""
    if not meta.get("codex"):
        return []
    from .codexchat import display_messages
    shown = await asyncio.to_thread(display_messages, cid, meta)  # may ask Codex: keep the event loop free
    return [m for m in shown if m.get("source") == "codex" and m.get("role") in ("user", "assistant")
            and (m.get("ts") or 0) > after][-8:]


_summary_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


CATCH_UP = 120  # seconds without a new answer before the last messages are added to the summary and the workspace
_resting: dict[str, asyncio.Task] = {}


def catch_up_later(cid: str):
    """The summary is refreshed every few messages, so the end of a chat ("done, it works") would be missing until the
    next visit. When the chat rests, one pass covers what is left."""
    async def rest():
        await asyncio.sleep(CATCH_UP)
        try:
            meta = load_meta(cid)
            n = sum(m.get("role") in ("user", "assistant") for m in load_messages(cid))
            if read_summary(cid) and n > (meta.get("summary_upto") or 0):
                await summary_job(cid, force=True)
        except Exception:
            pass  # the next answer makes up for it
        finally:
            if _resting.get(cid) is asyncio.current_task():
                _resting.pop(cid, None)
    if old := _resting.pop(cid, None):
        old.cancel()
    _resting[cid] = asyncio.create_task(rest())


def catch_up_recent():
    """At startup: chats of the last two days that ended just before the app was closed."""
    for d in CHATS.iterdir() if CHATS.exists() else []:
        meta = read_json(d / "meta.json", {})
        if (isinstance(meta, dict) and meta.get("kind") != "planner" and (d / "summary.md").exists() and (d / "transcript.jsonl").exists()
                and time.time() - (d / "transcript.jsonl").stat().st_mtime < 2 * 86400):
            catch_up_later(d.name)


async def summary_job(cid: str, force: bool = False) -> bool:
    """One background call that refreshes the chat summary and the exercise workspace (workspace.py). Returns whether
    the workspace was updated. One pass per chat at a time: a routine pass steps aside for a running one (the next
    answer catches up), a forced one waits for it."""
    lock = _summary_locks.setdefault(cid, asyncio.Lock())
    waited = lock.locked()
    if waited and not force:
        return False
    try:
        async with lock:
            return await _summarize(cid, force, waited)
    except Exception:
        if force:
            raise
        return False


async def _summarize(cid: str, force: bool, waited: bool) -> bool:
    """The pass itself. The chat counts as summarized ("summary_upto") only once the result is written, so a failed call
    is made up for at the next answer. A result that arrives after the chat was deleted or rewound is dropped."""
    from . import workspace
    msgs = [m for m in load_messages(cid) if m.get("role") in ("user", "assistant")]
    if not force and sum(len(m.get("content") or "") for m in msgs) < workspace.MIN_CHARS:
        return False
    meta = load_meta(cid)
    with_ws = meta.get("kind") != "planner"
    upto = meta.get("summary_upto") or 0
    prev = read_summary(cid)
    newest = (msgs[-1].get("ts") or 0) if msgs else 0
    # refreshed every 4 messages, not after every one. A chat whose summary is older than the workspace feature
    # ("ws_tried" missing) is done at its next answer.
    if not force and prev and meta.get("ws_tried") and len(msgs) - upto < 4:
        return False
    if waited and with_ws and prev and upto == len(msgs) and not meta.get("codex") and workspace.load(cid)["covers_ts"] >= newest > 0:
        return True  # the pass this one waited for covered everything already
    # every message the previous summary does not cover yet (all of them for the first summary), at least the last 8
    since = msgs[min(upto, max(0, len(msgs) - 8)):] if prev else msgs
    if with_ws:
        since = sorted(since + await _codex_side(cid, meta, workspace.load(cid)["covers_ts"]), key=lambda m: m.get("ts") or 0)
    if not since:
        raise llm.LLMError("Nothing to work from yet. Send a message first.")
    covers = max(m.get("ts") or 0 for m in since)
    recent = "\n\n".join(f"{'STUDENT' if m['role'] == 'user' else 'TUTOR'}: {m.get('content') or ''}" for m in since)
    user = f"PREVIOUS SUMMARY:\n{prev or '(empty)'}\n\nMESSAGES SINCE THEN:\n{recent[-30000:]}"
    system = render_prompt("summary")
    if with_ws:
        system += workspace.PROTOCOL  # added here, so a customized summary prompt keeps working
        user += workspace.for_model(workspace.load(cid), workspace.source_labels(meta, since))
    out = await llm.complete("background", system, [{"role": "user", "content": user}])
    # no await from here on: what is checked now still holds when it is written
    summary, data = workspace.split_output(out)
    meta = load_meta(cid)
    if (newest and not any(m.get("ts") == newest for m in load_messages(cid))) or (meta.get("summary_ts") or 0) > covers:
        return False
    if not summary:
        raise llm.LLMError("The summary came back empty. Try again.")
    write_atomic(chat_dir(cid) / "summary.md", normalize_math(summary))
    meta["summary_ts"], meta["summary_upto"] = covers, len(msgs)
    if with_ws:
        meta["ws_tried"] = True
    save_meta(meta)
    if not with_ws or not data or not workspace.apply(cid, data, covers):
        return False
    broadcast({"type": "workspace", "chat": cid})
    return True


def _remember_error(cid: str, message: str):
    try:
        meta = load_meta(cid)
        meta["last_error"] = message
        save_meta(meta)
    except Exception:
        pass


def queue_path(cid: str) -> Path:
    return chat_dir(cid) / "queue.json"


def load_queue(cid: str) -> list[dict]:
    q = read_json(queue_path(cid), [])
    return q if isinstance(q, list) else []


def save_queue(cid: str, q: list[dict]):
    if chat_dir(cid).exists():
        write_atomic(queue_path(cid), json.dumps(q, indent=2))


def _clean_body(body: dict) -> dict:
    return {"text": (body.get("text") or "").strip(), "attachments": body.get("attachments") or []}


def _turn_for(cid: str, body: dict, retry: bool):
    from . import codexchat, handoff, planchat
    meta = load_meta(cid)
    if handoff.works_in_project(meta):
        return lambda: codexchat.codex_turn(cid, body, retry=retry)  # noqa: E731
    if meta.get("kind") == "planner":
        return lambda: planchat.planchat_turn(cid, body, retry=retry)  # noqa: E731
    return lambda: tutor_turn(cid, body, retry=retry)  # noqa: E731


def _start_next(cid: str, ok: bool):
    """After a job in this chat ends: a steering message first, otherwise the next queued message (only after success)."""
    try:
        steer = chat_dir(cid) / "steer.json"
        if steer.exists():
            nxt = read_json(steer, {}) or {}
            steer.unlink(missing_ok=True)
            _start_turn(cid, {**nxt, "steer": True})
            return
        if ok:
            q = load_queue(cid)
            if q:
                nxt, rest = q[0], q[1:]
                _start_turn(cid, {"text": nxt["text"], "attachments": nxt.get("attachments") or []})
                save_queue(cid, rest)  # only once it started: a refused start keeps the message queued
    except Exception:
        import traceback
        traceback.print_exc()


def _start_turn(cid: str, body: dict, retry: bool = False):
    from . import jobs
    key = f"chat:{cid}"
    if jobs.running(key):
        raise HTTPException(409, "Still working on the last message in this chat.")
    meta = load_meta(cid)
    if meta.get("kind") == "planner" and not meta.get("codex") and jobs.running("planner"):
        raise HTTPException(409, "The planner is still updating your plan. One moment.")

    def on_error(m: str):
        if (chat_dir(cid) / "steer.json").exists():
            return  # stopped on purpose to take a steering message
        _remember_error(cid, "You stopped this answer." if m == "Stopped." else m)

    jobs.start(key, _turn_for(cid, body, retry), on_error=on_error, on_done=lambda ok: _start_next(cid, ok))
    broadcast({"type": "turn", "chat": cid})  # every open window follows the answer live
    return {"ok": True}


@router.post("/api/chats/{cid}/messages")
async def send_message(cid: str, body: dict = Body(...)):
    """Send a message. While an answer is being written: mode "queue" (default) sends it next,
    mode "steer" stops the current answer and continues with this message added."""
    from . import jobs
    load_meta(cid)
    clean = _clean_body(body)
    if not clean["text"] and not clean["attachments"]:
        raise HTTPException(400, "Write a message or attach something first.")
    key = f"chat:{cid}"
    if not jobs.running(key):
        return _start_turn(cid, clean)
    if body.get("mode") == "steer":
        write_atomic(chat_dir(cid) / "steer.json", json.dumps(clean))
        jobs.cancel(key)
        await jobs.push(key, {"type": "steering", "text": clean["text"]})
        return {"ok": True, "steered": True}
    item = {"id": uuid.uuid4().hex[:10], **clean, "ts": time.time()}
    q = load_queue(cid) + [item]
    save_queue(cid, q)
    await jobs.push(key, {"type": "queue", "queue": q})
    return {"ok": True, "queued": item, "queue": q}


def _rewrite_transcript(cid: str, msgs: list[dict]):
    write_atomic(chat_dir(cid) / "transcript.jsonl", "".join(json.dumps(m) + "\n" for m in msgs))


def _forget_removed(cid: str, meta: dict, kept: list[dict], ts: float):
    """After a rewind: a summary or workspace that covers removed messages must not bring them back. Both are rebuilt
    at a later answer."""
    from . import workspace
    talk = [m for m in kept if m.get("role") in ("user", "assistant")]
    if ((meta.get("summary_upto") or 0) > len(talk) or (meta.get("compact_ts") or 0) > (ts or 0)
            or (meta.get("summary_ts") or 0) >= (ts or 0) > 0):
        (chat_dir(cid) / "summary.md").unlink(missing_ok=True)
        for k in ("summary_upto", "summary_ts", "compact_ts", "context", "ws_tried"):
            meta.pop(k, None)
        save_meta(meta)
    workspace.rewind(cid, ts or 0)


@router.post("/api/chats/{cid}/rewind")
async def rewind(cid: str, body: dict = Body(...)):
    """Edit a message you sent, or send it again: the chat goes back to just before it (that message and every
    later one are removed) and the message is sent again, edited if "text" is given. Notes, plan and file changes
    made by the removed answers stay. In a chat linked to Codex the Codex thread is rewound too (thread/revert)."""
    from . import codexlink, handoff, jobs
    meta = load_meta(cid)
    key = f"chat:{cid}"
    if jobs.running(key):
        raise HTTPException(409, "Wait for the current answer to finish (or stop it) first.")
    ts = body.get("ts")
    if (chat_dir(cid) / "steer.json").exists() or load_queue(cid):
        raise HTTPException(409, "Send or remove the queued messages first.")
    if meta.get("codex"):
        from .codexchat import display_messages
        shown = display_messages(cid, meta)
    else:
        shown = load_messages(cid)
    target = next((m for m in shown if m.get("role") == "user" and m.get("ts") == ts), None)
    if not target:
        raise HTTPException(404, "That message is no longer in this chat.")
    text = body.get("text")
    edited = {"text": (text if text is not None else target.get("content") or "").strip(),
              "attachments": body.get("attachments") if body.get("attachments") is not None else target.get("attachments") or []}
    if not edited["text"] and not edited["attachments"]:
        raise HTTPException(400, "Write a message or attach something first.")
    if meta.get("codex"):
        tid = meta["codex"]["thread"]
        info = codexlink.thread_info(tid)
        if not info:
            raise HTTPException(400, "This Codex chat no longer exists in Codex.")
        if codexlink.busy(tid):
            raise HTTPException(409, "This chat is busy in Codex right now. Wait until it finishes there.")
        turn = target.get("turn_id")
        if not turn:
            # a message Scaffold sent: its first Codex turn is the first one that started after it was saved
            # (the Reviewer's revision turns that followed are removed with it)
            later = [m for m in codexlink.history(tid) if m["role"] == "user" and m.get("turn_id")
                     and m["content"].lstrip().startswith(codexlink.SCAFFOLD_MARK) and m["ts"] >= int(ts or 0)]
            turn = later[0]["turn_id"] if later else None
        try:
            if turn:
                await asyncio.to_thread(codexlink.revert_before, tid, turn)
        except codexlink.WriterBusy:
            raise HTTPException(409, "This chat is open in the Codex app (or VS Code), which is holding it. "
                                     "Close it there, or edit the message there.")
        except llm.LLMError as e:
            raise HTTPException(400, str(e))
        meta = load_meta(cid)
        meta["codex"].pop("seen", None)
        meta["codex"].pop("memory_hash", None)  # the turn that carried the memory may be gone: send it again
        meta["codex"].pop("workspace_hash", None)
        save_meta(meta)
        kept = [m for m in load_messages(cid) if (m.get("ts") or 0) < ts]
        _rewrite_transcript(cid, kept)
        _forget_removed(cid, meta, kept, ts)
    else:
        msgs = load_messages(cid)
        idx = next(i for i, m in enumerate(msgs) if m.get("role") == "user" and m.get("ts") == ts)
        kept = msgs[:idx]
        _rewrite_transcript(cid, kept)
        _forget_removed(cid, meta, kept, ts)
    _detach_cards(cid, ts)
    meta = load_meta(cid)
    handoff.forget_after(meta, [m for m in shown if (m.get("ts") or 0) >= ts], ts)
    save_meta(meta)
    if meta.get("last_error"):
        meta.pop("last_error", None)
        save_meta(meta)
    broadcast({"type": "chats"})
    return _start_turn(cid, edited)


def _detach_cards(cid: str, ts: float):
    """Notes cards of the removed answers: one that changed the notes stays (marked, so its Undo is still there);
    the others go."""
    from .notesagent import load_cards
    cards = load_cards(cid)
    out = []
    for c in cards:
        if (c.get("msg_ts") or 0) < ts:
            out.append(c)
        elif c.get("undo") and c.get("status") == "done":
            out.append({**c, "from_removed": True})
    if out != cards:
        write_atomic(chat_dir(cid) / "notes_log.json", json.dumps(out, indent=2))


@router.delete("/api/chats/{cid}/notes/{card_id}")
def dismiss_card(cid: str, card_id: str):
    """Hide a notes card of a removed answer (the notes themselves are not changed)."""
    from .notesagent import load_cards
    cards = load_cards(cid)
    card = next((c for c in cards if c["id"] == card_id), None)
    if not card or not card.get("from_removed"):
        raise HTTPException(400, "Only a card of a removed answer can be dismissed.")
    write_atomic(chat_dir(cid) / "notes_log.json", json.dumps([c for c in cards if c["id"] != card_id], indent=2))
    return {"ok": True}


@router.delete("/api/chats/{cid}/queue/{qid}")
async def unqueue(cid: str, qid: str):
    from . import jobs
    q = [x for x in load_queue(cid) if x["id"] != qid]
    save_queue(cid, q)
    await jobs.push(f"chat:{cid}", {"type": "queue", "queue": q})
    return {"queue": q}


@router.post("/api/chats/{cid}/queue/{qid}/send")
async def send_queued_now(cid: str, qid: str):
    """Send a queued message right away: steer the running answer with it, or start it if nothing runs."""
    from . import jobs
    q = load_queue(cid)
    item = next((x for x in q if x["id"] == qid), None)
    if not item:
        raise HTTPException(404, "That message is no longer queued.")
    rest = [x for x in q if x["id"] != qid]
    save_queue(cid, rest)
    body = {"text": item["text"], "attachments": item.get("attachments") or []}
    key = f"chat:{cid}"
    if jobs.running(key):
        write_atomic(chat_dir(cid) / "steer.json", json.dumps(body))
        jobs.cancel(key)
        await jobs.push(key, {"type": "queue", "queue": rest})
        await jobs.push(key, {"type": "steering", "text": body["text"]})
        return {"ok": True, "steered": True, "queue": rest}
    _start_turn(cid, body)
    return {"ok": True, "queue": rest}


@router.post("/api/chats/{cid}/stop")
async def stop_answer(cid: str):
    from . import jobs
    (chat_dir(cid) / "steer.json").unlink(missing_ok=True)
    return {"stopped": jobs.cancel(f"chat:{cid}")}


async def compact_turn(cid: str):
    """/compact: summarize the conversation now; later answers see the summary instead of the old messages."""
    from . import codexlink
    meta = load_meta(cid)
    t0 = time.time()
    from . import handoff
    other = handoff.provider_of(meta) if handoff.works_in_project(meta) else "codex"
    if meta.get("codex") and other == "codex":
        yield {"type": "status", "stage": "compacting", "detail": "Codex is compacting this chat"}
        async for _, sec in codexlink.compact(meta["codex"]["thread"]):
            yield {"type": "status", "stage": "compacting", "detail": "Codex is compacting this chat", "elapsed": sec, "heartbeat": True}
        meta = load_meta(cid)
        if meta.get("codex"):
            meta["codex"].pop("memory_hash", None)  # the preferences and teaching style may be summarized away: send them again
            meta["codex"].pop("workspace_hash", None)
            save_meta(meta)
        yield {"type": "compacted"}
        return
    msgs = [m for m in load_messages(cid) if m.get("role") in ("user", "assistant")]
    if len(msgs) < 2:
        raise llm.LLMError("Nothing to compact yet.")
    yield {"type": "status", "stage": "compacting", "detail": "Summarizing the conversation"}
    async for ev in with_heartbeat(summary_job(cid, force=True), "compacting", "Summarizing the conversation"):
        if not isinstance(ev, tuple):
            yield ev
    meta = load_meta(cid)
    if other != "codex":  # its next message starts a new, short conversation from the summary and the latest messages
        (meta.get("agents") or {}).pop(other, None)
        save_meta(meta)
        yield {"type": "compacted"}
        return
    meta["compact_ts"] = time.time()
    meta["context"] = {**(meta.get("context") or {}), "used": 0, "window": COMPACT_CHARS, "unit": "chars", "compacted": True}
    save_meta(meta)
    append_message(cid, {"role": "event", "kind": "compaction", "ts": time.time(),
                         "content": f"Context compacted with /compact: {len(msgs)} messages summarized ({round(time.time() - t0)}s)"})
    yield {"type": "compacted"}


@router.post("/api/chats/{cid}/command")
async def run_command(cid: str, body: dict = Body(...)):
    """Slash commands typed in the composer: /compact, /notes <request>, /remember <rule>, /review on|off, /stop."""
    from . import jobs
    load_meta(cid)
    name = (body.get("name") or "").strip().lstrip("/").lower()
    args = (body.get("args") or "").strip()
    key = f"chat:{cid}"
    if name == "stop":
        (chat_dir(cid) / "steer.json").unlink(missing_ok=True)
        return {"ok": jobs.cancel(key), "message": "Stopped." if jobs.running(key) else "Nothing was running."}
    if name == "compact":
        if jobs.running(key):
            raise HTTPException(409, "Wait for the current answer to finish, then compact.")
        # messages sent while compacting are queued or steer: send them when it ends, like after an answer
        jobs.start(key, lambda: compact_turn(cid), on_error=lambda m: None, on_done=lambda ok: _start_next(cid, ok))
        broadcast({"type": "turn", "chat": cid})
        return {"ok": True, "started": True}
    if name == "review":
        from .config import save_settings
        from .main import get_settings  # masks the API keys
        s = load_settings()
        s["review"] = args.lower() not in ("off", "0", "false", "no") if args else not s.get("review")
        save_settings(s)
        return {"ok": True, "message": f"Reviewer is {'on' if s['review'] else 'off'}.", "settings": get_settings()}
    if name == "notes":
        if not args:
            raise HTTPException(400, "Say what to put in the notes, e.g. /notes add a summary of today's proofs")
        from . import notesagent
        card = await notesagent.direct_request(cid, args)
        return {"ok": True, "card": card}
    if name == "remember":
        if not args:
            raise HTTPException(400, "Say what to remember, e.g. /remember never remove existing notes unless I ask")
        res = await remember(cid, args)
        return {"ok": res["changed"], "message": res["message"]}
    raise HTTPException(400, f"Unknown command /{name}. Try /compact, /notes, /remember, /review or /stop.")


@router.post("/api/chats/{cid}/retry")
async def retry_message(cid: str):
    msgs = load_messages(cid)
    if not msgs or msgs[-1]["role"] != "user":
        raise HTTPException(400, "Nothing to retry.")
    return _start_turn(cid, {}, retry=True)


@router.get("/api/chats/{cid}/events")
async def chat_events(cid: str, after: int = 0, job: str = ""):
    from . import jobs
    return StreamingResponse(jobs.follow(f"chat:{cid}", after, job), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/api/jobs")
def active_jobs():
    from . import jobs
    return {"running": jobs.any_running()}
