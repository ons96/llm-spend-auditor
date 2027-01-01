"""Scrape Artificial Analysis model stats into data/aa_stats.json.

Two kinds of AA pages are read:

  https://artificialanalysis.ai/leaderboards/models
      320 model variants with intelligence index, speed, latency, prices,
      cost per task, context window and the raw benchmark scores.
  https://artificialanalysis.ai/indexes/<slug>
      The six capability indexes (Finance & Accounting, Strategy & Ops, Legal,
      Healthcare & Medical, Engineering, Economics). Each page lists the top
      models for that profession, weighted from the component benchmarks
      documented at https://artificialanalysis.ai/methodology/capability-indexes.

AA server-renders these pages and embeds the numbers in its Next.js flight
data (`self.__next_f.push([1,"..."])`). No JS engine and no paid API are
needed. The parser refuses to write a collapsed dataset so a site redesign
fails loudly instead of committing garbage.

Usage: python3 scrape_aa_stats.py [--self-test]
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

AA_BASE = "https://artificialanalysis.ai"
AA_URL = AA_BASE + "/leaderboards/models"
METHODOLOGY_URL = AA_BASE + "/methodology/capability-indexes"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
OUT = Path(__file__).parent / "data" / "aa_stats.json"

# capability key -> (label, AA index page slug). Order is the page order on
# the methodology table.
CAPABILITY_INDEXES = {
    "finance_and_accounting": ("Finance & Accounting", "finance-and-accounting"),
    "strategy_and_ops": ("Strategy & Ops", "strategy-and-ops"),
    "legal": ("Legal", "legal"),
    "healthcare_and_medical": ("Healthcare & Medical", "healthcare-and-medical"),
    "engineering": ("Engineering", "engineering"),
    "economics": ("Economics", "economics"),
}

# Collapse guards: AA currently serves 320 model variants (105 with an
# intelligence index) and 29-30 models per capability index.
MIN_MODELS = 100
MIN_SCORED = 50
MIN_INDEX_ROWS = 10


def fetch(url: str, timeout: int = 45) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def flight_text(html: bytes | str) -> str:
    """Join the Next.js flight chunks embedded by self.__next_f.push."""
    text = html.decode("utf-8", "ignore") if isinstance(html, bytes) else html
    dec = json.JSONDecoder()
    parts: list[str] = []
    marker = "self.__next_f.push([1,"
    pos = 0
    while True:
        at = text.find(marker, pos)
        if at < 0:
            break
        start = at + len(marker)
        try:
            chunk, end = dec.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start
            continue
        if isinstance(chunk, str):
            parts.append(chunk)
        pos = end
    return "".join(parts)


def initial_models(html: bytes | str) -> list[dict]:
    """Return the `initialModels` array from a page's flight data."""
    flight = flight_text(html)
    key = '"initialModels":'
    at = flight.find(key)
    if at < 0:
        raise ValueError("no initialModels in flight data")
    models, _ = json.JSONDecoder().raw_decode(flight, at + len(key))
    if not isinstance(models, list):
        raise ValueError("initialModels is not a list")
    return models


def _num(v, places: int = 4):
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, places)


def model_key(name: str) -> str:
    """Unique key per model variant; keeps the effort suffix that slug() drops."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def parse_base(html: bytes | str) -> list[dict]:
    """Leaderboard page -> one record per model variant."""
    out: list[dict] = []
    for m in initial_models(html):
        name = m.get("name")
        if not name:
            continue
        release = m.get("release") or {}
        scores = m.get("scores") or {}
        out.append({
            "slug": model_key(name),
            "name": name,
            "short_name": m.get("shortName") or name,
            "release": release.get("name") or name,
            "release_slug": release.get("slug") or "",
            "creator": m.get("modelCreatorName") or "",
            "is_reasoning": bool(m.get("isReasoning")),
            "open_weights": bool(m.get("isOpenWeights")),
            "parameters_b": _num(m.get("parameters"), 2),
            "context_window": m.get("contextWindowTokens"),
            "price_class": m.get("priceClass"),
            "intelligence_index": _num(m.get("intelligenceIndex"), 2),
            "omniscience": _num(m.get("omniscience"), 2),
            "output_speed_tps": _num(m.get("outputSpeed"), 1),
            "ttft_s": _num(m.get("timeToFirstToken"), 2),
            "ttfa_s": _num(m.get("timeToFirstAnswerToken"), 2),
            "price_in_per_m": _num(m.get("price1mInputTokens"), 4),
            "price_out_per_m": _num(m.get("price1mOutputTokens"), 4),
            "cache_hit_per_m": _num(m.get("cacheHitPrice"), 4),
            "cost_per_task_usd": _num(m.get("intelligenceIndexCostPerTask"), 4),
            "time_per_task_s": _num(m.get("intelligenceIndexTimePerTask"), 1),
            "benchmarks": {k: _num(v, 4) for k, v in sorted(scores.items())},
            "capabilities": {},
        })
    return out


def parse_index(html: bytes | str) -> dict[str, dict]:
    """Capability index page -> {model name: {score, cost, time, sub_scores}}."""
    out: dict[str, dict] = {}
    for m in initial_models(html):
        name = m.get("name")
        if not name:
            continue
        score = m.get("weightedIndex")
        if score is None:
            score = m.get("headlineValue")
        if score is None:
            continue
        cost = m.get("costPerTask") or {}
        sub = m.get("subScores") or {}
        out[name] = {
            "score": _num(score, 2),
            "cost_per_task": _num(cost.get("total"), 4),
            "time_per_task_s": _num(m.get("timePerTaskSeconds"), 1),
            "sub_scores": {k: _num(v, 2) for k, v in sorted(sub.items())},
        }
    return out


def merge(models: list[dict], indexes: dict[str, dict[str, dict]]) -> int:
    """Attach capability index scores to base models by exact model name.

    Returns how many index rows matched a base model. AA uses one model naming
    scheme on every page, so an exact name match binds without slug guessing.
    """
    by_name = {m["name"]: m for m in models}
    matched = 0
    for cap, rows in indexes.items():
        for name, rec in rows.items():
            model = by_name.get(name)
            if model is None:
                continue
            model["capabilities"][cap] = rec
            matched += 1
    return matched


def collect(base_html: bytes | str, index_pages: dict[str, bytes | str]) -> dict:
    models = parse_base(base_html)
    if len(models) < MIN_MODELS:
        raise ValueError(f"only {len(models)} models parsed")
    if sum(1 for m in models if m["intelligence_index"] is not None) < MIN_SCORED:
        raise ValueError("intelligence index collapsed")
    slugs = [m["slug"] for m in models]
    if len(set(slugs)) != len(slugs):
        raise ValueError("duplicate model slugs")

    indexes: dict[str, dict[str, dict]] = {}
    for cap, (_, page_slug) in CAPABILITY_INDEXES.items():
        html = index_pages.get(cap)
        if html is None:
            raise ValueError(f"missing capability page: {page_slug}")
        rows = parse_index(html)
        if len(rows) < MIN_INDEX_ROWS:
            raise ValueError(f"only {len(rows)} rows on {page_slug}")
        indexes[cap] = rows
    merge(models, indexes)

    models.sort(key=lambda m: (
        m["intelligence_index"] is None,
        -(m["intelligence_index"] or 0),
        m["name"].lower(),
    ))
    return {
        "source": AA_URL,
        "methodology": METHODOLOGY_URL,
        "index_sources": {cap: f"{AA_BASE}/indexes/{s}"
                          for cap, (_, s) in CAPABILITY_INDEXES.items()},
        "capability_labels": {cap: label
                              for cap, (label, _) in CAPABILITY_INDEXES.items()},
        "scraped_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "model_count": len(models),
        "scored_count": sum(1 for m in models if m["intelligence_index"] is not None),
        "models": models,
    }


def main() -> int:
    try:
        base_html = fetch(AA_URL)
        index_pages = {
            cap: fetch(f"{AA_BASE}/indexes/{page_slug}")
            for cap, (_, page_slug) in CAPABILITY_INDEXES.items()
        }
        payload = collect(base_html, index_pages)
    except (ValueError, OSError) as exc:
        print(f"refusing to write: {exc}", file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=1, sort_keys=False) + "\n")
    caps = sum(1 for m in payload["models"] if m["capabilities"])
    print(f"wrote {payload['model_count']} models ({payload['scored_count']} scored, "
          f"{caps} with a capability index) -> {OUT}")
    return 0


def demo() -> None:
    model = {
        "name": "Claude Test 1 (Max)", "shortName": "Claude Test 1 (max)",
        "release": {"slug": "claude-test-1", "name": "Claude Test 1"},
        "modelCreatorName": "Anthropic", "isReasoning": True,
        "isOpenWeights": False, "contextWindowTokens": 1000000,
        "intelligenceIndex": 65.2297, "outputSpeed": 120.44,
        "timeToFirstToken": 1.5, "price1mInputTokens": 5.0,
        "price1mOutputTokens": 25.0, "scores": {"hle-diamond": 0.4},
    }
    html = ("<html><script>self.__next_f.push([1,"
            + json.dumps('0:{"initialModels":' + json.dumps([model]) + "}")
            + "])</script></html>")
    base = parse_base(html)
    assert base[0]["slug"] == "claude-test-1-max"
    assert base[0]["intelligence_index"] == 65.23
    assert base[0]["release_slug"] == "claude-test-1"
    print("self-check ok")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        demo()
    else:
        raise SystemExit(main())
