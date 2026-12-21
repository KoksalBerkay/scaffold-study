"""Which chats are about a code project (a lab, an exam project) and which folder that project is.

Such a chat gets its own new assistant conversation inside the project (codexchat.py) and no automatic notes (chat.py)."""
from __future__ import annotations

import urllib.parse
from pathlib import Path

from .config import load_settings, materials_dir, notes_dir

MARKERS = ("pom.xml", "build.gradle", "build.gradle.kts", "package.json", "Cargo.toml", "go.mod", "pyproject.toml",
           "CMakeLists.txt", "Makefile")
DOCUMENTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".docx", ".pptx"}


def link_path(link) -> Path | None:
    """The file a file:// link (or an absolute path) names, or None."""
    text = str(link or "")
    if text.startswith("file://"):
        text = urllib.parse.unquote(urllib.parse.urlparse(text).path)
    return Path(text) if text.startswith("/") else None


def project_root(link) -> Path | None:
    """The project a file or folder belongs to: the nearest parent with a git repository, otherwise the nearest one with a
    build file. Never the home folder, the whole materials folder, the notes folder, or anything above them."""
    p = link_path(link)
    if not p or not p.exists() or p.suffix.lower() in DOCUMENTS:
        return None
    p = p.resolve()
    notes = notes_dir()
    if p == notes or notes in p.parents:
        return None
    stops = {Path.home().resolve(), notes, *([materials_dir()] if materials_dir() else [])}
    built = None
    for d in ([p] if p.is_dir() else []) + list(p.parents):
        if any(d == s or d in s.parents for s in stops):
            break
        if (d / ".git").exists():
            return d
        if built is None and any((d / m).is_file() for m in MARKERS):
            built = d
    return built


def chat_project(meta: dict) -> Path | None:
    """The code project this chat works in, or None for an ordinary study chat."""
    cwd = (meta.get("codex") or meta.get("project") or {}).get("cwd")
    for link in [cwd, *(meta.get("pinned_files") or [])]:
        root = project_root(link) if link else None
        if root:
            return root
    return None


def new_thread(links: list) -> dict | None:
    """Settings for a new conversation in the project the first link points into. None when the links name no project, or
    when the Tutor's provider cannot work in a folder (an API key)."""
    from . import agents, codexlink
    tutor = load_settings()["roles"]["tutor"]
    if tutor.get("provider") not in agents.CHAT_PROVIDERS or (tutor["provider"] == "codex" and not codexlink.available()):
        return None
    root = next((r for r in map(project_root, links or []) if r), None)
    return {"cwd": str(root), "provider": tutor["provider"], "model": tutor.get("model"), "effort": tutor.get("effort")} if root else None
