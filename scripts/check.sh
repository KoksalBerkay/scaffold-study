#!/usr/bin/env bash
# Run every offline test and the linters. Touches no real workspace, no running app and no model.
set -uo pipefail
cd "$(dirname "$0")/.."
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
export OUT PYTHONDONTWRITEBYTECODE=1
[ -x backend/.venv/bin/python ] || { echo "No backend/.venv yet: start the app once with ./run.sh"; exit 1; }

node --test frontend/tests/*.mjs > "$OUT/frontend.log" 2>&1 & FRONT=$!
python3 scripts/lint_ratchet.py > "$OUT/lint.log" 2>&1 & LINT=$!

# One process per file, four at a time. A file that runs no tests counts as a failure.
one() {
  name="$(basename "$1" .py)"
  (cd backend/tests && ../.venv/bin/python -m unittest "$name") > "$OUT/$name.log" 2>&1 \
    && grep -qE '^Ran [1-9]' "$OUT/$name.log" || echo "$name" >> "$OUT/failed"
}
export -f one
printf '%s\n' backend/tests/test_*.py | xargs -P 4 -I{} bash -c 'one "$1"' _ {}

FAIL=0
if [ -f "$OUT/failed" ]; then
  FAIL=1
  while read -r name; do echo "FAILED backend/tests/$name.py"; tail -25 "$OUT/$name.log"; done < "$OUT/failed"
else
  echo "backend: $(cat "$OUT"/test_*.log | awk '/^Ran /{n+=$2} END{print n}') tests passed"
fi
if wait $FRONT; then echo "frontend: $(awk '/^(#|ℹ) pass/{print $3}' "$OUT/frontend.log") tests passed"
else FAIL=1; echo "FAILED frontend tests"; tail -40 "$OUT/frontend.log"; fi
wait $LINT || FAIL=1
cat "$OUT/lint.log"
exit $FAIL
