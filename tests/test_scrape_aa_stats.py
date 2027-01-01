"""Tests for the AA model stats scraper and the stats page data contract."""
import json
import os
import re

import pytest

import scrape_aa_stats as stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def page(models):
    """Build a minimal Next.js page whose flight data holds initialModels."""
    flight = '0:{"initialModels":' + json.dumps(models) + "}"
    return ("<html><script>self.__next_f.push([1," + json.dumps(flight)
            + "])</script></html>")


def model(name, **over):
    base = {
        "name": name,
        "shortName": name,
        "release": {"slug": "x", "name": name.split(" (")[0]},
        "deprecated": False,
        "isReasoning": True,
        "isOpenWeights": False,
        "parameters": 70,
        "priceClass": "low",
        "modelCreatorName": "Acme",
        "contextWindowTokens": 1000000,
        "intelligenceIndex": 42.12345,
        "omniscience": 10.5,
        "scores": {"hle-diamond": 0.4, "omniscience-non-hallucination": 0.8},
        "intelligenceIndexCostPerTask": 0.51234,
        "intelligenceIndexTimePerTask": 120.4,
        "price1mInputTokens": 1.5,
        "price1mOutputTokens": 6.0,
        "cacheHitPrice": 0.1,
        "outputSpeed": 88.88,
        "timeToFirstToken": 0.75,
        "timeToFirstAnswerToken": 12.3,
    }
    base.update(over)
    return base


def index_model(name, score, cost=1.5, time=300.0):
    return {
        "name": name,
        "weightedIndex": score,
        "headlineValue": score,
        "costPerTask": {"total": cost},
        "timePerTaskSeconds": time,
        "subScores": {"knowledge": 60.0, "reasoning": 70.0},
    }


def index_pages(rows_by_cap):
    out = {}
    for cap in stats.CAPABILITY_INDEXES:
        out[cap] = page(rows_by_cap.get(cap, []))
    return out


def test_parse_base_keeps_all_model_fields():
    rows = stats.parse_base(page([
        model("Acme One (Max)"),
        model("Acme One (High)", isOpenWeights=True, outputSpeed=None),
    ]))
    assert len(rows) == 2
    a, b = rows
    assert a["slug"] == "acme-one-max"
    assert b["slug"] == "acme-one-high"
    assert a["release_slug"] == "x"
    assert a["intelligence_index"] == 42.12
    assert a["output_speed_tps"] == 88.9
    assert a["price_in_per_m"] == 1.5
    assert a["price_out_per_m"] == 6.0
    assert a["cost_per_task_usd"] == 0.5123
    assert a["ttft_s"] == 0.75
    assert a["context_window"] == 1000000
    assert a["parameters_b"] == 70.0
    assert a["is_reasoning"] is True
    assert b["open_weights"] is True
    assert b["output_speed_tps"] is None
    assert a["benchmarks"]["omniscience-non-hallucination"] == 0.8
    assert a["capabilities"] == {}


def test_parse_base_keeps_unscored_models():
    rows = stats.parse_base(page([
        model("Scored", intelligenceIndex=50.5),
        model("Unscored", intelligenceIndex=None, outputSpeed=None),
    ]))
    assert [r["name"] for r in rows] == ["Scored", "Unscored"]
    assert rows[1]["intelligence_index"] is None


def test_parse_index_and_merge_by_name():
    base = [model("Acme One (Max)"), model("Acme Two (Low)")]
    pages = index_pages({
        "finance_and_accounting": [index_model("Acme One (Max)", 71.234, 2.5, 400.0),
                                   index_model("Missing Model", 50.0)],
        "economics": [index_model("Acme Two (Low)", 63.0)],
    })
    rows = [{"name": m["name"], "slug": stats.model_key(m["name"]),
             "intelligence_index": m["intelligenceIndex"], "capabilities": {}}
            for m in base]
    indexes = {cap: stats.parse_index(html) for cap, html in pages.items()}
    matched = stats.merge(rows, indexes)
    assert matched == 2
    fin = rows[0]["capabilities"]["finance_and_accounting"]
    assert fin["score"] == 71.23
    assert fin["cost_per_task"] == 2.5
    assert fin["time_per_task_s"] == 400.0
    assert fin["sub_scores"]["knowledge"] == 60.0
    assert rows[1]["capabilities"]["economics"]["score"] == 63.0
    assert "finance_and_accounting" not in rows[1]["capabilities"]


def test_collect_sorts_scored_first_and_guards_collapse(monkeypatch):
    monkeypatch.setattr(stats, "MIN_MODELS", 2)
    monkeypatch.setattr(stats, "MIN_SCORED", 1)
    monkeypatch.setattr(stats, "MIN_INDEX_ROWS", 1)
    base_html = page([
        model("Low Model", intelligenceIndex=20.0),
        model("Unscored Model", intelligenceIndex=None),
        model("High Model", intelligenceIndex=70.0),
    ])
    pages = index_pages({cap: [index_model("High Model", 65.0)]
                         for cap in stats.CAPABILITY_INDEXES})
    doc = stats.collect(base_html, pages)
    assert doc["model_count"] == 3
    assert doc["scored_count"] == 2
    assert [m["name"] for m in doc["models"]] == ["High Model", "Low Model", "Unscored Model"]
    assert set(doc["index_sources"]) == set(stats.CAPABILITY_INDEXES)
    assert doc["capability_labels"]["finance_and_accounting"] == "Finance & Accounting"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["scraped_at"])

    # A collapsed table or a missing capability page must fail loudly.
    with pytest.raises(ValueError):
        stats.collect(page([model("Only One")]), pages)
    with pytest.raises(ValueError):
        stats.collect(base_html, {k: v for k, v in pages.items() if k != "legal"})
    with pytest.raises(ValueError):
        stats.collect(base_html, index_pages({}))


def test_duplicate_slugs_are_refused(monkeypatch):
    monkeypatch.setattr(stats, "MIN_MODELS", 2)
    monkeypatch.setattr(stats, "MIN_SCORED", 1)
    monkeypatch.setattr(stats, "MIN_INDEX_ROWS", 1)
    with pytest.raises(ValueError):
        stats.collect(page([model("Same"), model("same!")]),
                      index_pages({cap: [index_model("Same", 1.0)]
                                   for cap in stats.CAPABILITY_INDEXES}))


def test_main_writes_payload_and_guards(tmp_path, monkeypatch):
    out = tmp_path / "aa_stats.json"
    monkeypatch.setattr(stats, "OUT", out)
    monkeypatch.setattr(stats, "MIN_MODELS", 1)
    monkeypatch.setattr(stats, "MIN_SCORED", 1)
    monkeypatch.setattr(stats, "MIN_INDEX_ROWS", 1)
    base_html = page([model("Acme One (Max)")])
    pages = index_pages({cap: [index_model("Acme One (Max)", 50.0)]
                         for cap in stats.CAPABILITY_INDEXES})
    fetched = {"n": 0}

    def fake_fetch(url, timeout=45):
        fetched["n"] += 1
        if url == stats.AA_URL:
            return base_html
        slug = url.rsplit("/", 1)[-1]
        for cap, (_, page_slug) in stats.CAPABILITY_INDEXES.items():
            if page_slug == slug:
                return pages[cap]
        raise AssertionError("unexpected url " + url)

    monkeypatch.setattr(stats, "fetch", fake_fetch)
    assert stats.main() == 0
    payload = json.loads(out.read_text())
    assert payload["source"] == stats.AA_URL
    assert payload["methodology"] == stats.METHODOLOGY_URL
    assert payload["model_count"] == 1
    assert payload["models"][0]["capabilities"]["legal"]["score"] == 50.0
    assert fetched["n"] == 1 + len(stats.CAPABILITY_INDEXES)

    # Fetch failure: no write, non-zero exit.
    out.unlink()

    def broken(url, timeout=45):
        raise OSError("network down")

    monkeypatch.setattr(stats, "fetch", broken)
    assert stats.main() == 1
    assert not out.exists()


def test_committed_stats_dataset_contract():
    doc = json.load(open(os.path.join(ROOT, "data", "aa_stats.json")))
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["scraped_at"])
    assert doc["model_count"] == len(doc["models"]) >= stats.MIN_MODELS
    assert doc["scored_count"] == sum(
        1 for m in doc["models"] if m["intelligence_index"] is not None)
    assert doc["scored_count"] >= stats.MIN_SCORED
    assert set(doc["index_sources"]) == set(stats.CAPABILITY_INDEXES)
    slugs = [m["slug"] for m in doc["models"]]
    assert len(set(slugs)) == len(slugs)
    caps = {k for m in doc["models"] for k in m["capabilities"]}
    assert caps == set(stats.CAPABILITY_INDEXES)
    for m in doc["models"]:
        assert m["name"] and m["creator"] is not None
        for cap, rec in m["capabilities"].items():
            assert cap in stats.CAPABILITY_INDEXES
            assert 0 <= rec["score"] <= 100
        if m["intelligence_index"] is not None:
            assert 0 <= m["intelligence_index"] <= 100
    # Scores are sorted high to low, unscored models last.
    scored = [m["intelligence_index"] for m in doc["models"]
              if m["intelligence_index"] is not None]
    assert scored == sorted(scored, reverse=True)
    assert doc["models"][-1]["intelligence_index"] is None


def test_stats_page_files_are_ascii_and_wired():
    for name in ("stats.html", "stats.js", "scrape_aa_stats.py"):
        open(os.path.join(ROOT, name), "rb").read().decode("ascii")
    html = open(os.path.join(ROOT, "stats.html")).read()
    js = open(os.path.join(ROOT, "stats.js")).read()
    assert 'src="stats.js"' in html
    assert "data/aa_stats.json" in js
    assert "capability-indexes" in html
    index = open(os.path.join(ROOT, "index.html")).read()
    assert 'href="stats.html"' in index
    assert 'href="index.html"' in html
