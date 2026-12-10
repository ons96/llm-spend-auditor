#!/usr/bin/env bash
# Prove the published dashboard is up and carrying data.
#
# ui-check.yml already drives the page in a real browser against the working
# tree. This checks the deployed copy instead: the page a reader gets, and the
# JSON the page fetches. That catches a deploy that never landed, a refresh job
# that published an empty file, and a page that lost its title.
#
# Overrides, for testing the failure path:
#   SMOKE_BASE=https://example.invalid SMOKE_ATTEMPTS=1 bash scripts/smoke.sh
set -euo pipefail

BASE="${SMOKE_BASE:-https://ons96.github.io/llm-spend-auditor}"
ATTEMPTS="${SMOKE_ATTEMPTS:-6}"
SLEEP_SECONDS="${SMOKE_SLEEP:-10}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

fetch() {  # fetch <url> <dest>
  local url="$1" dest="$2" attempt=1 code
  while :; do
    code="$(curl -sS -o "$dest" -w '%{http_code}' --max-time 20 "$url" || echo 000)"
    if [[ "$code" == "200" ]]; then
      return 0
    fi
    if (( attempt >= ATTEMPTS )); then
      fail "$url returned $code after $attempt attempt(s)"
    fi
    echo "  $url -> $code, retry $attempt/$ATTEMPTS in ${SLEEP_SECONDS}s"
    sleep "$SLEEP_SECONDS"
    attempt=$((attempt + 1))
  done
}

echo "smoke: $BASE"

fetch "$BASE/" "$TMP/index.html"
grep -qi "LLM Spend Auditor" "$TMP/index.html" \
  || fail "index page no longer contains the dashboard title"

fetch "$BASE/data/prices.json" "$TMP/prices.json"
python3 - "$TMP/prices.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as handle:
    data = json.load(handle)
rows = data.get("rows") or []
cols = data.get("cols") or []
print(f"  prices: {len(rows)} rows, {len(cols)} columns, generated_at={data.get('generated_at')}")
if len(rows) < 10:
    print(f"FAIL: only {len(rows)} price rows in the live payload", file=sys.stderr)
    sys.exit(1)
if not cols:
    print("FAIL: the live payload has no columns", file=sys.stderr)
    sys.exit(1)
PY

fetch "$BASE/data/presets.json" "$TMP/presets.json"
python3 - "$TMP/presets.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as handle:
    presets = json.load(handle)
count = len(presets) if isinstance(presets, list) else len(presets.get("presets") or [])
print(f"  presets: {count}")
if count < 1:
    print("FAIL: the live payload has no presets", file=sys.stderr)
    sys.exit(1)
PY

echo "ok: dashboard is up and the payloads have data"
