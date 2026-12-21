"""Claude Code and Antigravity as full assistants inside a chat, next to Codex (codexlink.py).

Each runs unmodified, through its own command-line tool and sign-in, and keeps its own conversation: a later message resumes
that conversation, so what the provider cached is used again. codexchat.py decides which assistant answers and tells it
what was said while another one was answering."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import time
from pathlib import Path

from .config import WORKSPACE, read_json, write_atomic

CHAT_PROVIDERS = ("codex", "claude_code", "antigravity")  # can work in the student's project folder
NAMES = {"codex": "Codex", "claude_code": "Claude", "antigravity": "Antigravity", "openai": "OpenAI", "anthropic": "Anthropic"}
TURN_TIMEOUT = 45 * 60
OUTPUT = 4000  # characters of a command's output kept for the Reviewer
# what Claude may run in a project without asking (there is nobody to ask); everything else is refused, not waited for
CLAUDE_COMMANDS = ["ls", "cat", "head", "tail", "grep", "rg", "find", "wc", "diff", "git status", "git diff", "git log", "git show",
                   "mvn", "./mvnw", "gradle", "./gradlew", "javac", "java", "make", "gcc", "python3", "node", "npm test"]
AGY_READ_ONLY = ["command(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]
CLAUDE_LIMITS = WORKSPACE / "cache" / "claude-limits.json"


def _env() -> dict:
    """Without the marks of an outer Claude Code session (Scaffold may have been started from one)."""
    return {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}


def _stop(proc):
    """End the tool and every command it started."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            if sig == signal.SIGKILL:
                asyncio.get_running_loop().call_later(4, lambda: proc.returncode is None and os.killpg(proc.pid, signal.SIGKILL))
            else:
                os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, RuntimeError):
            return


async def stream(args: list[str], text: str, cwd: str, timeout: float = TURN_TIMEOUT):
    """Run a tool that prints one JSON object per line. Yields ("tick", seconds) every second, ("line", object), and at the
    end ("exit", (code, stderr)). Closing the generator or a timeout stops the tool."""
    proc = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=_env(), stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                limit=64 * 1024 * 1024, start_new_session=True)
    errors = asyncio.create_task(proc.stderr.read())
    pending = None
    start = time.monotonic()
    try:
        try:
            proc.stdin.write(text.encode())
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass  # it ended at once: the exit code and stderr say why
        while True:
            pending = pending or asyncio.ensure_future(proc.stdout.readline())
            done, _ = await asyncio.wait({pending}, timeout=1.0)
            seconds = time.monotonic() - start
            if seconds > timeout:
                raise asyncio.TimeoutError
            if not done:
                yield ("tick", round(seconds))
                continue
            line, pending = pending.result(), None
            if not line:
                break
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                yield ("line", ev)
        code = await proc.wait()
        yield ("exit", (code, (await errors).decode(errors="replace")))
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
        if proc.returncode is None:
            _stop(proc)
        if not errors.done():
            errors.cancel()


# ---------------- Antigravity ----------------

def agy_model(model: str, effort: str | None) -> str:
    """Antigravity names a model together with its reasoning level: gemini-helium + high → gemini-helium-high."""
    return f"{model}-{effort}" if effort and not model.endswith(f"-{effort}") else model


def agy_args(model: str, effort: str | None, conversation: str | None = None, folders=(), settings: dict | None = None, auto: bool = False):
    args = ["agy", "--input-format", "stream-json", "--output-format", "stream-json", "--sandbox", "--no-server"]
    if model:
        args += ["--model", agy_model(model, effort)]
    if conversation:
        args += ["--conversation", conversation]
    if auto:
        args += ["--mode", "auto"]
    for f in folders:
        args += ["--add-dir", str(f)]
    if settings:
        args += ["--settings", json.dumps(settings)]
    return args


def agy_message(text: str) -> str:
    return json.dumps({"event": "user", "message": {"content": text}}) + "\n"


def with_image_paths(text: str, images: list[str]) -> str:
    """Antigravity takes text only and opens image files itself."""
    if not images:
        return text
    return text + "\n\nImages that belong to this message. Open each of these files and look at it before you answer:\n" + "\n".join(images)


def agy_usage(u: dict | None) -> dict:
    u = u or {}
    cached = u.get("cache_read_tokens", 0)
    return {"input_tokens": u.get("input_tokens", 0) + cached, "cached_input_tokens": cached, "output_tokens": u.get("output_tokens", 0)}


class AgyReader:
    """Turns Antigravity's events into Scaffold's. `answer` is the last thing it wrote after its last tool call."""

    def __init__(self, cwd: str | None = None):
        self.cwd, self.texts, self.answer, self.error, self.usage, self.last, self.id = cwd, {}, "", "", None, {}, None

    def read(self, ev: dict) -> list[dict]:
        kind = ev.get("event")
        self.id = ev.get("conversation_id") or self.id
        if kind == "result":
            r = ev.get("result") or {}
            self.usage = r.get("usage")
            if r.get("status") != "SUCCESS":
                self.error = str(r.get("error") or r.get("status") or "")
            self.answer = (self.texts[max(self.texts)] if self.texts else "").strip() or (r.get("response") or "").strip()
            return []
        s = ev.get("step_update") or {}
        n, info = s.get("step_index", 0), s.get("tool_info") or {}
        if s.get("step_type") == "agent_response":
            if s.get("text_delta"):
                self.texts[n] = self.texts.get(n, "") + s["text_delta"]
            if s.get("usage"):
                self.last = agy_usage(s["usage"])
            return []
        if s.get("step_type") != "tool" or s.get("state") not in ("DONE", "ERROR"):
            return []
        out = [{"kind": "commentary", "text": t.strip()} for t in self.texts.values() if t.strip()]
        self.texts = {}  # what it wrote before a tool call was not the answer
        p = info.get("parameters") or {}
        ok = s.get("state") == "DONE"
        failed = str((info.get("error") or {}).get("message") or "")[:300]
        return out + _tool(s.get("tool_name") or info.get("name") or "", p, str(info.get("output") or failed), ok, self.cwd)


def _tool(name: str, p: dict, output: str, ok: bool, cwd: str | None) -> list[dict]:
    """One finished tool call as the events codexlink.py also gives: a command with its output, a file edit, or a line of text."""
    low = name.lower()
    path = next((str(p[k]) for k in ("Path", "file_path", "TargetFile", "AbsolutePath", "path", "notebook_path") if p.get(k)), "")
    cmd = str(p.get("CommandLine") or p.get("command") or "")
    if cmd:
        short = cmd if len(cmd) < 90 else cmd[:87] + "…"
        return [{"kind": "tool", "text": f"Ran `{short}`"},
                {"kind": "output", "text": f"$ {short}", "command": cmd, "output": output[:OUTPUT]}]
    if path and any(w in low for w in ("write", "edit", "replace", "create", "delete")):
        full = str(Path(cwd or ".") / path)
        return [{"kind": "edit", "text": ("Edited " if ok else "Tried to edit ") + Path(path).name, "applied": ok,
                 "edits": [{"path": full, "kind": "delete" if "delete" in low else "update", "diff": ""}]}]
    if path:
        full = Path(cwd or ".") / path
        seen = output
        if not seen and ok and full.is_file() and full.stat().st_size < 200_000:  # the Reviewer must see what the Tutor read
            raw = full.read_bytes()
            seen = "(an image or another binary file)" if b"\0" in raw[:4096] else raw.decode(errors="replace")
        return [{"kind": "tool", "text": f"Read {Path(path).name}"},
                {"kind": "output", "text": f"$ read {path}", "command": f"cat {path}", "output": seen[:OUTPUT]}]
    what = next((str(v) for v in p.values() if isinstance(v, (str, int))), "")[:80]
    return [{"kind": "tool", "text": f"Used {name.replace('_', ' ')}" + (f": {what}" if what else "")}]


# ---------------- Claude ----------------

def claude_message(text: str, images: list[str]) -> str:
    from .llm import _b64
    content = [{"type": "text", "text": text}]
    for p in images:
        mime, data = _b64(p)
        content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def claude_usage(u: dict | None) -> dict:
    u = u or {}
    cached = u.get("cache_read_input_tokens", 0)
    return {"input_tokens": u.get("input_tokens", 0) + cached + u.get("cache_creation_input_tokens", 0),
            "cached_input_tokens": cached, "output_tokens": u.get("output_tokens", 0)}


def claude_limits(ev: dict):
    """Claude reports how much of the plan is used with its answers: kept for the usage display."""
    windows = (ev.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    if windows:
        try:
            write_atomic(CLAUDE_LIMITS, json.dumps({"at": time.time(), "windows": windows}))
        except OSError:
            pass


class ClaudeReader:
    def __init__(self, cwd: str | None = None):
        self.cwd, self.answer, self.error, self.usage, self.last, self.id, self.calls, self.window = cwd, "", "", None, {}, None, {}, None

    def read(self, ev: dict) -> list[dict]:
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            self.id = ev.get("session_id")
        elif kind == "system" and ev.get("subtype") == "compact_boundary":
            return [{"kind": "compaction", "text": "Context compacted: Claude summarized the older part of this chat to make room"}]
        elif kind == "rate_limit_event":
            claude_limits(ev)
        elif kind == "result":
            self.usage = ev.get("usage")
            self.window = next((m.get("contextWindow") for m in (ev.get("modelUsage") or {}).values() if isinstance(m, dict)), None)
            if ev.get("is_error"):
                self.error = str(ev.get("result") or "; ".join(map(str, ev.get("errors") or [])) or ev.get("subtype"))
            else:
                self.answer = (ev.get("result") or "").strip()
        elif kind == "assistant":
            m = ev.get("message") or {}
            if m.get("usage"):
                self.last = claude_usage(m["usage"])
            parts = m.get("content") or []
            for c in parts:
                if c.get("type") == "tool_use":
                    self.calls[c.get("id")] = (c.get("name") or "", c.get("input") or {})
            if any(c.get("type") == "tool_use" for c in parts):
                return [{"kind": "commentary", "text": c["text"]} for c in parts if c.get("type") == "text" and c.get("text")]
        elif kind == "user":
            out = []
            for c in (ev.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") in self.calls:
                    name, p = self.calls.pop(c["tool_use_id"])
                    body = c.get("content")
                    text = body if isinstance(body, str) else "\n".join(x.get("text", "") for x in body or [] if isinstance(x, dict))
                    out += _tool(name, p, text, not c.get("is_error"), self.cwd)
            return out
        return []


def claude_args(model: str, effort: str | None, conversation: str | None, folders=()) -> list[str]:
    args = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--setting-sources", "project", "--strict-mcp-config", "--permission-mode", "acceptEdits",
            "--tools", "Read,Glob,Grep,Edit,Write,Bash", "--allowedTools", ",".join(f"Bash({c}:*)" for c in CLAUDE_COMMANDS)]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    if conversation:
        args += ["--resume", conversation]
    for f in folders:
        args += ["--add-dir", str(f)]
    return args


# ---------------- one turn ----------------

async def run_turn(provider: str, info: dict, prompt: str, images: list[str], model: str, effort: str | None, folders=()):
    """Send one message into the assistant's conversation info["id"] (None starts one) in the folder info["cwd"]. Yields what
    codexlink.run_turn yields: ("tick", s), ("thread", id) for a new conversation, ("event", …), and finally ("final", text)."""
    from .llm import LLMError, _record_usage, provider_error
    tool = {"antigravity": "agy", "claude_code": "claude"}[provider]
    if not shutil.which(tool):
        raise LLMError(f"{NAMES[provider]} is not installed on this computer (`{tool}` was not found).")
    cwd = info["cwd"] if Path(info.get("cwd") or "").is_dir() else str(Path.home())
    images = [p for p in images or [] if Path(p).exists()]
    if provider == "antigravity":
        folders = list(dict.fromkeys([*map(str, folders), *(str(Path(p).parent) for p in images)]))
        args, text = agy_args(model, effort, info.get("id"), folders, auto=True), agy_message(with_image_paths(prompt, images))
        reader = AgyReader(cwd)
    else:
        args, text = claude_args(model, effort, info.get("id"), folders), claude_message(prompt, images)
        reader = ClaudeReader(cwd)
    code, err = 0, ""
    turn = stream(args, text, cwd)
    try:
        async for kind, val in turn:
            if kind == "tick":
                yield ("tick", val)
            elif kind == "exit":
                code, err = val
            else:
                for ev in reader.read(val):
                    yield ("event", ev)
                if reader.id and not info.get("id"):
                    info["id"] = reader.id
                    yield ("thread", reader.id)
    except asyncio.TimeoutError:
        raise LLMError(f"{NAMES[provider]} took longer than 45 minutes and was stopped.")
    finally:
        await turn.aclose()
    if reader.usage:
        _record_usage(f"{provider}-chat", agy_model(model, effort) if provider == "antigravity" else model,
                      (agy_usage if provider == "antigravity" else claude_usage)(reader.usage))
    window = reader.window if provider == "claude_code" else 1_000_000 if model.startswith("gemini") else None
    if reader.last and window:
        info["context"] = {"used": reader.last["input_tokens"] + reader.last["output_tokens"], "window": window}
    if reader.error or not reader.answer:
        raise provider_error(provider, "\n".join(x for x in (reader.error, err[-2000:]) if x)
                             or f"{NAMES[provider]} stopped without an answer (exit {code}).", model)
    yield ("final", reader.answer)


def gone(error: Exception) -> bool:
    """The assistant no longer has the conversation (it was cleaned up): a new one can take over with the same context."""
    return bool(re.search(r"conversation .*not found|no conversation found", str(error), re.I))


# ---------------- what is left of each plan ----------------

_limits: dict[str, tuple[float, list[dict]]] = {}
LIMITS_FRESH = 120


def _codex_limits() -> list[dict]:
    from .codexlink import _AppServer
    with _AppServer() as srv:
        r = srv.call("account/rateLimits/read", {}, timeout=10).get("rateLimits") or {}
    names = {300: "5 hours", 10080: "week"}
    return [{"label": names.get(w.get("windowDurationMins"), f"{round((w.get('windowDurationMins') or 0) / 60)} h"),
             "left": max(0, 100 - round(w.get("usedPercent") or 0)), "resets": w.get("resetsAt")}
            for w in (r.get("primary"), r.get("secondary")) if w]


def parse_agy_usage(text: str) -> list[dict]:
    """`agy usage`: "Gemini Models<tab>Weekly Limit Remaining<tab>1%<tab>2026-12-22T23:08:58Z"."""
    import datetime as dt
    out = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("\t")]
        m = re.fullmatch(r"(\d+)%", cells[2]) if len(cells) >= 3 else None
        if not m:
            continue
        resets = None
        if len(cells) > 3 and cells[3]:
            try:
                resets = dt.datetime.fromisoformat(cells[3].replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        out.append({"label": "week" if "week" in cells[1].lower() else "5 hours", "left": int(m[1]), "resets": resets,
                    "models": "gemini" if "gemini" in cells[0].lower() else "other"})
    return out


async def _agy_limits() -> list[dict]:
    from .llm import _run
    code, out, _ = await asyncio.wait_for(_run(["agy", "usage"], ""), 15)
    return parse_agy_usage(out) if code == 0 else []


def _claude_limits(now: float | None = None) -> list[dict]:
    d = read_json(CLAUDE_LIMITS, {}) or {}
    now = now or time.time()
    names = {"five_hour": "5 hours", "seven_day": "week"}
    return [{"label": names[k], "left": 100 if (w.get("resetsAt") or now + 1) < now else max(0, 100 - round((w.get("utilization") or 0) * 100)),
             "resets": w.get("resetsAt"), "seen": d.get("at")}
            for k, w in (d.get("windows") or {}).items() if k in names]


async def limits(fresh: bool = False) -> dict[str, list[dict]]:
    """What is left of each subscription, read from the tools themselves. A provider that cannot say is an empty list."""
    async def one(provider: str, read):
        hit = _limits.get(provider)
        if hit and not fresh and time.time() - hit[0] < LIMITS_FRESH:
            return hit[1]
        try:
            value = await read()
        except Exception:
            value = []
        _limits[provider] = (time.time(), value)
        return value
    jobs = {}
    if shutil.which("codex"):
        jobs["codex"] = one("codex", lambda: asyncio.wait_for(asyncio.to_thread(_codex_limits), 15))
    if shutil.which("agy"):
        jobs["antigravity"] = one("antigravity", _agy_limits)
    values = await asyncio.gather(*jobs.values())
    return {**dict(zip(jobs, values)), "claude_code": _claude_limits()}
