"""Changing the assistant inside a chat.

A chat that works in a project has one conversation per assistant: meta["codex"] for Codex, meta["agents"][provider] for the others.
meta["engine"] names the one that answers next (none = Codex). Scaffold's transcript is the whole chat; an assistant that
missed part of it gets exactly that part with the next message, and everything it already saw stays in its own conversation,
where the provider's cache covers it. In every other chat the full conversation is sent each time, so meta["engine"]
simply replaces the Tutor's model."""
from __future__ import annotations

from pathlib import Path

from . import agents, chat
from .config import load_settings, write_atomic

RECENT = 40_000   # characters of a chat's latest messages a new conversation starts with (about 10,000 tokens)
CATCH_UP = 60_000
START = ("\n\nThis chat was going on with another assistant and you take over now. Continue exactly where it stopped, as if you "
         "had written the TUTOR messages yourself: no greeting, no recap, and no remark about the change.")
BACK = ("\n\nSince your last message in this chat, the student continued with another assistant. These messages are already "
        "answered. Take them as part of this chat and continue from there, without a remark about the change:\n\n")


def works_in_project(meta: dict) -> bool:
    return bool(meta.get("codex") or meta.get("project"))


def provider_of(meta: dict) -> str:
    """Who answers next in a chat that works in a project."""
    return (meta.get("engine") or {}).get("provider") or "codex"


def link_of(meta: dict, provider: str) -> dict | None:
    """This assistant's own conversation in the chat, if it has one."""
    return meta.get("codex") if provider == "codex" else (meta.get("agents") or {}).get(provider)


def tutor_model(meta: dict) -> dict:
    """The model that teaches in a chat without a project."""
    return meta.get("engine") or load_settings()["roles"]["tutor"]


def _author(m: dict) -> str:
    return "codex" if m.get("source") == "codex" else m.get("via") or "codex"


def missed(messages: list[dict], provider: str, link: dict | None) -> list[dict]:
    """The messages this assistant has not seen, oldest first: all of them without a conversation of its own."""
    talk = [m for m in messages if m.get("role") in ("user", "assistant")]
    if not link or not (link.get("thread") or link.get("id")):
        return talk
    seen = max([link.get("seen") or 0] + [m.get("ts") or 0 for m in talk if m["role"] == "assistant" and _author(m) == provider])
    return [m for m in talk if (m.get("ts") or 0) > seen and _author(m) != provider]


def _lines(messages: list[dict]) -> list[str]:
    return [f"{'STUDENT' if m['role'] == 'user' else 'TUTOR'}: {(m.get('model_content') or m.get('content') or '').strip()}" for m in messages]


def _latest(lines: list[str], limit: int) -> list[str]:
    out, used = [], 0
    for line in reversed(lines):
        if out and used + len(line) > limit:
            break
        out.append(line if len(line) <= limit else line[:limit] + "\n… (shortened)")
        used += len(line)
    return out[::-1]


def block(cid: str, messages: list[dict], fresh: bool) -> tuple[str, list[str]]:
    """What to put before the student's message so the assistant knows the whole chat, and folders it needs to read for it."""
    if not messages:
        return "", []
    lines = _lines(messages)
    recent = _latest(lines, RECENT if fresh else CATCH_UP)
    omitted = len(lines) - len(recent)
    text, folders = START if fresh else BACK, []
    if omitted:
        folder = chat.chat_dir(cid) / "handoff"
        file = folder / "earlier-messages.md"
        write_atomic(file, "\n\n".join(lines[:omitted]))
        folders = [str(folder)]
        summary = chat.read_summary(cid).strip()
        text += (f"\n\nThe {omitted} older messages are in the file {file}. Look there when something refers to them."
                 + (f"\n\nSummary of the chat so far:\n{summary}" if summary else ""))
    if fresh:
        text += "\n\nThe latest messages:\n\n" if omitted else "\n\nThe chat so far:\n\n"
    return text + "\n\n".join(recent), folders


def images_of(messages: list[dict]) -> list[str]:
    """Screenshots of the last two student messages: what the chat is most likely still about."""
    users = [m for m in messages if m.get("role") == "user"][-2:]
    return [p for m in users for p in m.get("image_paths") or [] if Path(p).exists()][-4:]


def forget_after(meta: dict, removed: list[dict], ts: float):
    """After a rewind: an assistant other than Codex cannot unsee messages, so its conversation is dropped if it saw removed
    ones. The next message starts a new one from what is left of the chat."""
    others = meta.get("agents") or {}
    for p in list(others):
        if (others[p].get("seen") or 0) >= ts or any(_author(m) == p for m in removed):
            others.pop(p)


def choose(meta: dict, cfg: dict | None):
    """Set who answers next in this chat; None goes back to the Tutor's model from Settings."""
    if not works_in_project(meta):
        meta.pop("engine", None)
        if cfg:
            meta["engine"] = cfg
        return
    if not cfg or cfg["provider"] not in agents.CHAT_PROVIDERS:
        raise ValueError("This chat works in your project folder, so it needs ChatGPT, Claude or Antigravity.")
    if cfg["provider"] == "codex":
        meta.pop("engine", None)
        (meta.get("codex") or meta["project"]).update(model=cfg["model"], effort=cfg.get("effort"))
    else:
        meta["engine"] = cfg
