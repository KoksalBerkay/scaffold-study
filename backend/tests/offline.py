"""Import this first in every test: it points Scaffold at an empty temporary workspace and an empty Codex home, so no
test reads the real ones, and no test calls a model."""
import atexit
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="scaffold-tests-")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ["SCAFFOLD_WORKSPACE"] = str(Path(_tmp) / "data")
os.environ["CODEX_HOME"] = str(Path(_tmp) / "codex")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import chat, config  # noqa: E402

assert str(config.WORKSPACE).startswith(str(Path(_tmp).resolve())), "tests must never use the real workspace"


def new_chat(messages=(), **meta) -> str:
    """A chat with these (role, text) messages. Returns its id."""
    cid = uuid.uuid4().hex[:12]
    chat.save_meta({"id": cid, "title": "Test", "created": time.time(), "pinned_files": [], **meta}, create=True)
    for i, (role, text) in enumerate(messages):
        chat.append_message(cid, {"role": role, "content": text, "ts": 1000.0 + i})
    return cid
