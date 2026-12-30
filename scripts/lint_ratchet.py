#!/usr/bin/env python3
"""Lint the code and fail only when a file has more problems of one kind than the baseline allows.

    scripts/lint_ratchet.py            check
    scripts/lint_ratchet.py --update   lower the baseline after problems were fixed (it never goes up)
"""
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scripts" / "lint-baseline.json"
RUFF = "0.17.8"


def output(command, cwd):
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if done.returncode not in (0, 1):  # 1 means problems were found; anything else means the linter broke
        sys.exit(f"{command[0]} could not run:\n{done.stderr or done.stdout}")
    return json.loads(done.stdout or "[]")


def python_problems():
    ruff = [shutil.which("ruff")] if shutil.which("ruff") else ["uvx", f"ruff@{RUFF}"]
    if not shutil.which(ruff[0]):
        sys.exit(f"Ruff is missing. Install it with: uv tool install ruff=={RUFF}")
    for item in output([*ruff, "check", "--no-cache", "--output-format", "json", "."], ROOT / "backend"):
        yield item["filename"], item["code"] or "syntax", item["location"]["row"], item["message"]


def frontend_problems():
    eslint = ROOT / "frontend" / "node_modules" / ".bin" / "eslint"
    if not eslint.exists():
        sys.exit("ESLint is missing. Install it with: cd frontend && npm install")
    for file in output([str(eslint), "--format", "json", "src"], ROOT / "frontend"):
        for item in file["messages"]:
            yield file["filePath"], item["ruleId"] or "syntax", item["line"], item["message"].splitlines()[0]


def silenced():
    """Comments that switch a linter off count too, so a new problem can't be hidden with one."""
    for folder, ending, mark in (("backend", ".py", "# noqa"), ("frontend/src", ".js*", "eslint-disable")):
        for file in sorted((ROOT / folder).rglob("*" + ending)):
            if ".venv" in file.parts:
                continue
            for number, line in enumerate(file.read_text().splitlines(), 1):
                if mark in line:
                    yield str(file), "silenced", number, line.strip()[:100]


def main():
    found = {}
    for file, rule, line, message in [*python_problems(), *frontend_problems(), *silenced()]:
        found.setdefault(f"{os.path.relpath(file, ROOT)} {rule}", []).append((line, message))
    counts = Counter({key: len(items) for key, items in found.items()})
    first = not BASELINE.exists()
    allowed = {} if first else json.loads(BASELINE.read_text())

    if "--update" in sys.argv:
        kept = counts if first else {key: min(n, allowed[key]) for key, n in counts.items() if key in allowed}
        BASELINE.write_text(json.dumps(dict(sorted(kept.items())), indent=1) + "\n")
        print(f"baseline: {sum(kept.values())} known problems")
        allowed = kept

    worse = [key for key in sorted(counts) if counts[key] > allowed.get(key, 0)]
    for key in worse:
        file, rule = key.rsplit(" ", 1)
        print(f"{file}: {counts[key]} x {rule}, allowed {allowed.get(key, 0)}. Fix the cause of the new one:")
        for line, message in found[key]:
            print(f"    line {line}: {message}")
    if worse:
        return 1
    print(f"lint: no new problems ({sum(counts.values())} known)")
    if sum(counts.values()) < sum(allowed.values()):
        print("Some were fixed. Lower the baseline with: scripts/lint_ratchet.py --update")
    return 0


if __name__ == "__main__":
    sys.exit(main())
