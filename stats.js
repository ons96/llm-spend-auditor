/* Client-side renderer for the static LLM Model Stats page.
 *
 * Reads data/aa_stats.json (written by scrape_aa_stats.py) and renders every
 * model in the snapshot. No build step, no backend, no dependencies.
 *
 * Honesty rules carried over from the audit page:
 *   - every model in the snapshot is listed, including unscored ones;
 *   - a missing value is shown as "-" and sorts last, never as zero;
 *   - the freshness date comes from the data file, not from Date.now().
 */
(function () {
  "use strict";

  var DATA_URL = "data/aa_stats.json";
  var CAPS = [
    { key: "finance_and_accounting", label: "Fin.", full: "Finance & Accounting" },
    { key: "strategy_and_ops", label: "Ops", full: "Strategy & Ops" },
    { key: "legal", label: "Legal", full: "Legal" },
    { key: "healthcare_and_medical", label: "Health", full: "Healthcare & Medical" },
    { key: "engineering", label: "Eng.", full: "Engineering" },
    { key: "economics", label: "Econ.", full: "Economics" }
  ];

  var state = {
    doc: null,
    models: [],
    sortKey: "intelligence_index",
    sortDir: -1,
    q: "",
    creator: "",
    reasoning: false,
    open: false,
    caps: false,
    scored: false
  };

  var $ = function (id) { return document.getElementById(id); };
  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) { return ESC[c]; });
  }

  function capScore(m, cap) {
    return m.capabilities && m.capabilities[cap] ? m.capabilities[cap].score : null;
  }
  function blended(m) {
    if (m.price_in_per_m === null || m.price_in_per_m === undefined) { return null; }
    if (m.price_out_per_m === null || m.price_out_per_m === undefined) { return null; }
    return (3 * m.price_in_per_m + m.price_out_per_m) / 4;
  }
  function value(m) {
    var b = blended(m);
    if (b === null || b <= 0) { return null; }
    if (m.intelligence_index === null || m.intelligence_index === undefined) { return null; }
    return m.intelligence_index / b;
  }
  function nonHallucination(m) {
    var v = m.benchmarks ? m.benchmarks["omniscience-non-hallucination"] : null;
    if (v === null || v === undefined) { return null; }
    return v * 100;
  }

  function fmt(v, places, suffix) {
    if (v === null || v === undefined || !isFinite(v)) { return "-"; }
    var s = Number(v).toFixed(places);
    return suffix ? s + suffix : s;
  }
  function fmtPrice(v) {
    if (v === null || v === undefined) { return "-"; }
    if (v === 0) { return "$0"; }
    if (v >= 1) { return "$" + Number(v).toFixed(2); }
    return "$" + String(Number(Number(v).toFixed(4)));
  }
  function fmtContext(v) {
    if (!v) { return "-"; }
    if (v >= 1000000) { return (v / 1000000) + "M"; }
    return Math.round(v / 1000) + "k";
  }

  var COLUMNS = [
    { key: "name", label: "Model", cls: "model", get: function (m) { return m.name; },
      sortVal: function (m) { return m.name.toLowerCase(); },
      cell: function (m) {
        var sub = esc(m.creator || "unknown creator");
        if (m.is_reasoning) { sub += ' <span class="pill">reasoning</span>'; }
        if (m.open_weights) { sub += ' <span class="pill">open weights</span>'; }
        return esc(m.name) + '<span class="td-sub">' + sub + "</span>";
      } },
    { key: "intelligence_index", label: "Intel.", title: "Artificial Analysis Intelligence Index", num: true,
      get: function (m) { return m.intelligence_index; },
      cell: function (m) { return fmt(m.intelligence_index, 1); } },
    { key: "finance_and_accounting", label: "Fin.", title: "Finance & Accounting Index", num: true, cap: "finance_and_accounting",
      get: function (m) { return capScore(m, "finance_and_accounting"); },
      cell: capCell("finance_and_accounting") },
    { key: "strategy_and_ops", label: "Ops", title: "Strategy & Ops Index", num: true, cap: "strategy_and_ops",
      get: function (m) { return capScore(m, "strategy_and_ops"); },
      cell: capCell("strategy_and_ops") },
    { key: "legal", label: "Legal", title: "Legal Index", num: true, cap: "legal",
      get: function (m) { return capScore(m, "legal"); },
      cell: capCell("legal") },
    { key: "healthcare_and_medical", label: "Health", title: "Healthcare & Medical Index", num: true, cap: "healthcare_and_medical",
      get: function (m) { return capScore(m, "healthcare_and_medical"); },
      cell: capCell("healthcare_and_medical") },
    { key: "engineering", label: "Eng.", title: "Engineering Index", num: true, cap: "engineering",
      get: function (m) { return capScore(m, "engineering"); },
      cell: capCell("engineering") },
    { key: "economics", label: "Econ.", title: "Economics Index", num: true, cap: "economics",
      get: function (m) { return capScore(m, "economics"); },
      cell: capCell("economics") },
    { key: "output_speed_tps", label: "Speed", title: "Output speed, tokens per second", num: true,
      get: function (m) { return m.output_speed_tps; },
      cell: function (m) { return fmt(m.output_speed_tps, 0); } },
    { key: "ttft_s", label: "TTFT s", title: "Time to first token, seconds", num: true,
      get: function (m) { return m.ttft_s; },
      cell: function (m) { return fmt(m.ttft_s, 2); } },
    { key: "price_in_per_m", label: "$/M in", title: "Price per 1M input tokens, USD", num: true,
      get: function (m) { return m.price_in_per_m; },
      cell: function (m) { return fmtPrice(m.price_in_per_m); } },
    { key: "price_out_per_m", label: "$/M out", title: "Price per 1M output tokens, USD", num: true,
      get: function (m) { return m.price_out_per_m; },
      cell: function (m) { return fmtPrice(m.price_out_per_m); } },
    { key: "blended", label: "Blend", title: "Blended price per 1M tokens: (3 x input + output) / 4", num: true,
      get: function (m) { return blended(m); },
      cell: function (m) { return fmtPrice(blended(m)); } },
    { key: "value", label: "Value", title: "Intelligence index points per blended $ per 1M tokens", num: true,
      get: function (m) { return value(m); },
      cell: function (m) { return fmt(value(m), 1); } },
    { key: "cost_per_task_usd", label: "$/task", title: "Cost per task on the intelligence index, USD", num: true,
      get: function (m) { return m.cost_per_task_usd; },
      cell: function (m) { return fmtPrice(m.cost_per_task_usd); } },
    { key: "non_hallucination", label: "Non-halluc.", title: "AA-Omniscience non-hallucination rate, percent", num: true,
      get: function (m) { return nonHallucination(m); },
      cell: function (m) { return fmt(nonHallucination(m), 1, "%"); } },
    { key: "context_window", label: "Context", title: "Context window in tokens", num: true,
      get: function (m) { return m.context_window; },
      cell: function (m) { return fmtContext(m.context_window); } }
  ];

  function capCell(cap) {
    return function (m) {
      var rec = m.capabilities ? m.capabilities[cap] : null;
      if (!rec) { return "-"; }
      var title = cap + " index " + fmt(rec.score, 1);
      if (rec.cost_per_task !== null && rec.cost_per_task !== undefined) {
        title += ", cost per task " + fmtPrice(rec.cost_per_task);
      }
      return '<span class="cap-top" title="' + esc(title) + '">' + fmt(rec.score, 1) + "</span>";
    };
  }

  function colByKey(key) {
    for (var i = 0; i < COLUMNS.length; i++) {
      if (COLUMNS[i].key === key) { return COLUMNS[i]; }
    }
    return COLUMNS[1];
  }

  function load() {
    fetch(DATA_URL, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) { throw new Error(DATA_URL + ": HTTP " + r.status); }
      return r.json();
    }).then(function (doc) {
      state.doc = doc;
      state.models = (doc.models || []).slice();
      buildFilters();
      renderFreshness();
      renderCards();
      renderHead();
      renderBody();
      wire();
    }).catch(function (err) {
      $("freshness").textContent = "Dataset failed to load";
      $("count").innerHTML = '<div class="notice bad"><strong>Could not load the dataset</strong>' +
        esc(err.message) + " If you opened this file directly, serve the folder instead: " +
        "<code>python3 -m http.server</code> then open " +
        "<code>http://localhost:8000/stats.html</code>.</div>";
      $("coverage").textContent = "Coverage unknown: the dataset did not load.";
      document.querySelector(".table-wrap").style.display = "none";
      $("fine").style.display = "none";
    });
  }

  function renderFreshness() {
    var d = state.doc || {};
    var line = d.scraped_at
      ? "Data last updated <b>" + esc(d.scraped_at) + "</b> (Artificial Analysis scrape)"
      : "Data last updated <b>unknown</b> (the scrape wrote no date)";
    line += ". Committed static snapshot, not live calls.";
    $("freshness").innerHTML = line;
  }

  function renderCards() {
    var models = state.models;
    var scored = 0, speed = 0, priced = 0, cpt = 0, caps = 0, speedN = 0;
    var topFin = null, bestValue = null, fastest = null;
    models.forEach(function (m) {
      if (m.intelligence_index !== null && m.intelligence_index !== undefined) { scored += 1; }
      if (m.output_speed_tps !== null && m.output_speed_tps !== undefined) { speed += 1; }
      if (m.price_in_per_m !== null && m.price_in_per_m !== undefined) { priced += 1; }
      if (m.cost_per_task_usd !== null && m.cost_per_task_usd !== undefined) { cpt += 1; }
      if (m.capabilities && Object.keys(m.capabilities).length) { caps += 1; }
      var fin = capScore(m, "finance_and_accounting");
      if (fin !== null && (!topFin || fin > topFin.score)) {
        topFin = { score: fin, m: m, rec: m.capabilities.finance_and_accounting };
      }
      var v = value(m);
      if (v !== null && (!bestValue || v > bestValue.v)) { bestValue = { v: v, m: m }; }
      if (m.output_speed_tps !== null && m.output_speed_tps !== undefined &&
          (!fastest || m.output_speed_tps > fastest.m.output_speed_tps)) {
        fastest = { m: m };
      }
    });
    speedN = speed;
    state.coverage = { total: models.length, scored: scored, speed: speedN, priced: priced,
                       cpt: cpt, caps: caps };

    var html = "";
    html += card("Models tracked", String(models.length),
      "<b>" + scored + "</b> have an intelligence index; <b>" + caps +
      "</b> have at least one business capability index.");
    if (topFin) {
      html += card("Top Finance & Accounting", fmt(topFin.score, 1),
        "<b>" + esc(topFin.m.name) + "</b>" +
        (topFin.rec.cost_per_task !== null && topFin.rec.cost_per_task !== undefined
          ? ", $" + Number(topFin.rec.cost_per_task).toFixed(2) + " per task"
          : "") + ".");
    } else {
      html += card("Top Finance & Accounting", "-", "No capability index rows in this snapshot.");
    }
    if (bestValue) {
      html += card("Best value (index per $)", fmt(bestValue.v, 1) + " pts/$",
        "<b>" + esc(bestValue.m.name) + "</b>, index " +
        fmt(bestValue.m.intelligence_index, 1) + " at " +
        fmtPrice(blended(bestValue.m)) + " blended per 1M.");
    } else {
      html += card("Best value (index per $)", "-", "No model has both a score and a price.");
    }
    if (fastest) {
      html += card("Fastest output", fmt(fastest.m.output_speed_tps, 0) + " tok/s",
        "<b>" + esc(fastest.m.name) + "</b>" +
        (fastest.m.ttft_s !== null && fastest.m.ttft_s !== undefined
          ? ", first token in " + fmt(fastest.m.ttft_s, 2) + " s"
          : "") + ".");
    } else {
      html += card("Fastest output", "-", "No speed rows in this snapshot.");
    }
    $("cards").innerHTML = html;
  }

  function card(label, value_, sub) {
    return '<div class="card"><div class="card-label">' + label + "</div>" +
      '<div class="card-value">' + value_ + "</div>" +
      '<div class="card-sub">' + sub + "</div></div>";
  }

  function buildFilters() {
    var set = {};
    state.models.forEach(function (m) { if (m.creator) { set[m.creator] = true; } });
    var names = Object.keys(set).sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : 1; });
    var sel = $("creator");
    names.forEach(function (name) {
      var opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name + " (" + state.models.filter(function (m) {
        return m.creator === name;
      }).length + ")";
      sel.appendChild(opt);
    });
  }

  function renderHead() {
    var html = "<tr>";
    COLUMNS.forEach(function (col) {
      var sorted = state.sortKey === col.key
        ? (state.sortDir < 0 ? "descending" : "ascending") : "none";
      html += '<th scope="col"' + (col.num ? ' class="num"' : "") +
        ' aria-sort="' + sorted + '"' +
        (col.title ? ' title="' + esc(col.title) + '"' : "") + ">" +
        '<button type="button" data-sort="' + esc(col.key) + '">' + esc(col.label) + "</button></th>";
    });
    html += "</tr>";
    $("stats-head").innerHTML = html;
  }

  function visibleModels() {
    var q = state.q.trim().toLowerCase();
    var out = state.models.filter(function (m) {
      if (state.creator && m.creator !== state.creator) { return false; }
      if (state.reasoning && !m.is_reasoning) { return false; }
      if (state.open && !m.open_weights) { return false; }
      if (state.caps && !(m.capabilities && Object.keys(m.capabilities).length)) { return false; }
      if (state.scored && (m.intelligence_index === null || m.intelligence_index === undefined)) { return false; }
      if (q) {
        var hay = (m.name + " " + m.creator + " " + m.release).toLowerCase();
        if (hay.indexOf(q) === -1) { return false; }
      }
      return true;
    });
    var col = colByKey(state.sortKey);
    var dir = state.sortDir;
    out.sort(function (a, b) {
      var av = col.sortVal ? col.sortVal(a) : col.get(a);
      var bv = col.sortVal ? col.sortVal(b) : col.get(b);
      var an = av === null || av === undefined;
      var bn = bv === null || bv === undefined;
      if (an && bn) { return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1; }
      if (an) { return 1; }
      if (bn) { return -1; }
      if (av < bv) { return -dir; }
      if (av > bv) { return dir; }
      return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1;
    });
    return out;
  }

  function renderBody() {
    var shown = visibleModels();
    var rows = shown.map(function (m) {
      var cells = COLUMNS.map(function (col) {
        return "<td" + (col.cls ? ' class="' + col.cls + '"' : (col.num ? ' class="num"' : "")) + ">" +
          col.cell(m) + "</td>";
      }).join("");
      return "<tr>" + cells + "</tr>";
    }).join("");
    $("stats-body").innerHTML = rows;
    var total = state.models.length;
    $("count").textContent = "Showing " + shown.length + " of " + total +
      " models in the snapshot." + (shown.length === 0 ? " No model matches these filters." : "");
    renderCoverage();
  }

  function renderCoverage() {
    var c = state.coverage;
    if (!c) { return; }
    $("coverage").innerHTML =
      "This snapshot lists <b>" + c.total + " models</b>. " + c.scored +
      " have an intelligence index, " + c.speed + " have speed and latency, " +
      c.priced + " have a published token price, " + c.cpt +
      " have a cost per task, and " + c.caps +
      " have at least one business capability index. AA publishes each capability " +
      "index for only the top models per field (about 30), so most rows show \"-\" " +
      "in those columns rather than zero. Models without a score stay in the " +
      "table and are never given an estimated one.";
  }

  function wire() {
    $("stats-head").addEventListener("click", function (e) {
      var btn = e.target && e.target.closest ? e.target.closest("button[data-sort]") : null;
      if (!btn) { return; }
      var key = btn.getAttribute("data-sort");
      if (state.sortKey === key) {
        state.sortDir = -state.sortDir;
      } else {
        state.sortKey = key;
        state.sortDir = key === "name" ? 1 : -1;
      }
      renderHead();
      renderBody();
    });

    $("q").addEventListener("input", function () {
      state.q = $("q").value;
      renderBody();
    });
    $("creator").addEventListener("change", function () {
      state.creator = $("creator").value;
      renderBody();
    });
    $("f-reasoning").addEventListener("change", function () {
      state.reasoning = $("f-reasoning").checked;
      renderBody();
    });
    $("f-open").addEventListener("change", function () {
      state.open = $("f-open").checked;
      renderBody();
    });
    $("f-caps").addEventListener("change", function () {
      state.caps = $("f-caps").checked;
      renderBody();
    });
    $("f-scored").addEventListener("change", function () {
      state.scored = $("f-scored").checked;
      renderBody();
    });
  }

  load();
})();
