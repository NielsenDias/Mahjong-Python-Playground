"use strict";

// Results tab: Elo World leaderboard, chart and head-to-head grid for a chosen set of bots.
// Numbers come from /api/eloworld (global: whole-field ratings filtered to the picks;
// h2h: re-computed from games among the picks only). Bot names and texts from /api/bots.

const Results = (() => {
  const STATS = [
    { key: "elo", label: "Elo", get: (r) => r.elo, fmt: (r) => `${r.elo} <span class="ci">${r.lo}–${r.hi}</span>`, higher: true },
    { key: "avg_rank", label: "Avg rank", get: (r) => r.avg_rank, fmt: (r) => r.avg_rank.toFixed(2), higher: false },
    { key: "first", label: "1st %", get: (r) => r.ranks[0], pct: true, higher: true },
    { key: "second", label: "2nd %", get: (r) => r.ranks[1], pct: true, higher: true },
    { key: "third", label: "3rd %", get: (r) => r.ranks[2], pct: true, higher: false },
    { key: "fourth", label: "4th %", get: (r) => r.ranks[3], pct: true, higher: false },
    { key: "win_rate", label: "Win %", get: (r) => r.win_rate, pct: true, higher: true },
    { key: "tsumo_rate", label: "Tsumo %", get: (r) => r.tsumo_rate, pct: true, higher: true },
    { key: "deal_in_rate", label: "Deal-in %", get: (r) => r.deal_in_rate, pct: true, higher: false },
    { key: "riichi_rate", label: "Riichi %", get: (r) => r.riichi_rate, pct: true, higher: true },
    { key: "call_rate", label: "Call %", get: (r) => r.call_rate, pct: true, higher: true },
    { key: "avg_points", label: "Points/game", get: (r) => r.avg_points, fmt: (r) => signed(r.avg_points.toFixed(1)), higher: true },
    { key: "avg_win", label: "Points/win", get: (r) => r.avg_win, fmt: (r) => r.avg_win.toLocaleString(), higher: true },
    { key: "games", label: "Games", get: (r) => r.games, fmt: (r) => r.games.toLocaleString(), higher: true },
  ];
  const DEFAULT_COLS = ["elo", "avg_rank", "win_rate", "deal_in_rate", "games"];
  const KEY = "mjp.results.";

  let catalog = {};       // name -> catalog entry (label, group, desc, long)
  let all = [];           // bots with results, best global Elo first
  let picked = new Set();
  let mode = "global";
  let cols = new Set(DEFAULT_COLS);
  let chartKey = "elo";
  let sort = { key: "elo", dir: -1 };
  let data = null;
  let started = false;
  let timer = null;
  let seq = 0;
  let detail = null;

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const signed = (s) => (Number(s) > 0 ? "+" + s : s);
  const label = (b) => (catalog[b] ? catalog[b].label : b);
  const group = (b) => (catalog[b] ? catalog[b].group : "Other");
  const cheater = (b) => Boolean(catalog[b] && catalog[b].cheater);
  const stat = (k) => STATS.find((s) => s.key === k);

  function cell(s, r) {
    if (s.fmt) return s.fmt(r);
    const v = s.get(r);
    return s.pct ? (100 * v).toFixed(1) : String(v);
  }

  function load(k, fallback) {
    try {
      const v = JSON.parse(localStorage.getItem(KEY + k));
      return v === null ? fallback : v;
    } catch (_e) {
      return fallback;
    }
  }

  function save() {
    localStorage.setItem(KEY + "picked", JSON.stringify([...picked]));
    localStorage.setItem(KEY + "mode", JSON.stringify(mode));
    localStorage.setItem(KEY + "cols", JSON.stringify([...cols]));
    localStorage.setItem(KEY + "chart", JSON.stringify(chartKey));
  }

  async function start() {
    started = true;
    $("#rv-status").textContent = "Loading…";
    const [bots, first] = await Promise.all([
      api("/api/bots"),
      api("/api/eloworld?mode=global"),
    ]);
    for (const b of bots.bots) catalog[b.name] = b;
    if (!first.available) {
      $("#rv-status").textContent = `No Elo World results in ${first.dir || "the results folder"}. Run mahjong-eloworld -o ${first.dir || "eloworld/full"} first.`;
      $("#rv-body").hidden = true;
      return;
    }
    all = first.bots;
    const saved = load("picked", null);
    picked = new Set((saved || all.slice(0, 10)).filter((b) => all.includes(b)));
    if (!picked.size) picked = new Set(all.slice(0, 10));
    mode = load("mode", "global") === "h2h" ? "h2h" : "global";
    cols = new Set(load("cols", DEFAULT_COLS).filter((k) => stat(k)));
    if (!cols.size) cols = new Set(DEFAULT_COLS);
    chartKey = stat(load("chart", "elo")) ? load("chart", "elo") : "elo";
    $("#rv-body").hidden = false;
    buildControls();
    buildPicker();
    refresh();
  }

  // --- controls ------------------------------------------------------------------

  function buildControls() {
    for (const r of document.querySelectorAll('input[name="rv-mode"]')) {
      r.checked = r.value === mode;
      r.onchange = () => { mode = r.value; save(); refresh(); };
    }
    const box = $("#rv-cols");
    box.replaceChildren();
    for (const s of STATS) {
      const l = document.createElement("label");
      l.className = "check";
      l.innerHTML = `<input type="checkbox" value="${s.key}"${cols.has(s.key) ? " checked" : ""}> ${esc(s.label)}`;
      l.querySelector("input").onchange = (e) => {
        if (e.target.checked) cols.add(s.key); else cols.delete(s.key);
        save();
        draw();
      };
      box.appendChild(l);
    }
    const sel = $("#rv-chart");
    sel.replaceChildren(...STATS.map((s) => new Option(s.label, s.key, false, s.key === chartKey)));
    sel.onchange = () => { chartKey = sel.value; save(); draw(); };
  }

  function buildPicker() {
    const groups = new Map();
    for (const b of all) {
      const g = group(b);
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(b);
    }
    const order = [...groups.keys()].sort((a, b) => (a === "Networks" ? -1 : b === "Networks" ? 1 : a.localeCompare(b)));
    const list = $("#rv-picker");
    list.replaceChildren();
    for (const g of order) {
      const fs = document.createElement("fieldset");
      fs.innerHTML = `<legend>${esc(g)} <button type="button" data-g="all">all</button> <button type="button" data-g="none">none</button></legend>`;
      for (const b of groups.get(g)) {
        const l = document.createElement("label");
        l.className = "check pick";
        l.dataset.search = (b + " " + label(b)).toLowerCase();
        l.title = catalog[b] ? catalog[b].desc : b;
        l.innerHTML = `<input type="checkbox" value="${esc(b)}"${picked.has(b) ? " checked" : ""}> ${esc(label(b))}`;
        l.querySelector("input").onchange = (e) => {
          if (e.target.checked) picked.add(b); else picked.delete(b);
          changed();
        };
        fs.appendChild(l);
      }
      fs.querySelectorAll("legend button").forEach((btn) => {
        btn.onclick = () => {
          for (const b of groups.get(g)) if (btn.dataset.g === "all") picked.add(b); else picked.delete(b);
          syncPicker();
          changed();
        };
      });
      list.appendChild(fs);
    }
    $("#rv-search").oninput = (e) => {
      const q = e.target.value.trim().toLowerCase();
      for (const l of list.querySelectorAll("label.pick")) l.hidden = q && !l.dataset.search.includes(q);
    };
    $("#rv-all").onclick = () => { picked = new Set(all); syncPicker(); changed(); };
    $("#rv-none").onclick = () => { picked = new Set(); syncPicker(); changed(); };
    $("#rv-top").onclick = () => { picked = new Set(all.slice(0, 10)); syncPicker(); changed(); };
  }

  function syncPicker() {
    for (const i of document.querySelectorAll("#rv-picker input")) i.checked = picked.has(i.value);
  }

  function changed() {
    save();
    clearTimeout(timer);
    timer = setTimeout(refresh, 250);
  }

  async function refresh() {
    $("#rv-count").textContent = `${picked.size} of ${all.length} bots`;
    if (!picked.size) {
      seq++;  // drop any request still in flight
      data = null;
      $("#rv-status").textContent = "Pick at least one bot.";
      draw();
      return;
    }
    const my = ++seq;
    $("#rv-status").textContent = "Computing…";
    const q = new URLSearchParams({ mode, bots: all.filter((b) => picked.has(b)).join(",") });
    try {
      const v = await api("/api/eloworld?" + q);  // api() from app.js; throws on errors
      if (my !== seq) return;  // a newer request is on its way
      data = v;
      const n = v.rows.length;
      const pairs = (n * (n - 1)) / 2;
      let note = mode === "global"
        ? `Ratings from all ${v.games.toLocaleString()} games of the full field.`
        : `Re-rated from the ${v.games.toLocaleString()} games among these ${n} bots only.`;
      if (mode === "h2h" && pairs && v.games / pairs < 12) note += " Few games per pair: wide intervals.";
      $("#rv-status").textContent = note;
      draw();
    } catch (e) {
      if (my === seq) $("#rv-status").textContent = e.message;
    }
  }

  // --- drawing --------------------------------------------------------------------

  function sortedRows() {
    if (!data) return [];
    const s = stat(sort.key) || stat("elo");
    return [...data.rows].sort((a, b) => sort.dir * (s.get(a) - s.get(b)) || a.bot.localeCompare(b.bot));
  }

  function draw() {
    const rows = sortedRows();
    drawTable(rows);
    drawChart(rows);
    drawGrid();
  }

  function drawTable(rows) {
    const shown = STATS.filter((s) => cols.has(s.key));
    const head = `<tr><th class="rank">#</th><th>Bot</th>${shown.map((s) =>
      `<th class="num" data-k="${s.key}" aria-sort="${sort.key === s.key ? (sort.dir < 0 ? "descending" : "ascending") : "none"}"><button type="button">${esc(s.label)}${sort.key === s.key ? (sort.dir < 0 ? " ▾" : " ▴") : ""}</button></th>`).join("")}</tr>`;
    const body = rows.map((r, i) => `<tr><td class="rank">${i + 1}</td><td><button type="button" class="bot" data-b="${esc(r.bot)}">${esc(label(r.bot))}</button>${cheater(r.bot) ? ' <span class="cheat-tag" title="Reads hidden information: other hands and the wall">cheater</span>' : ""}</td>${shown.map((s) => `<td class="num">${cell(s, r)}</td>`).join("")}</tr>`).join("");
    const t = $("#rv-table");
    t.innerHTML = `<thead>${head}</thead><tbody>${body}</tbody>`;
    t.querySelectorAll("th[data-k] button").forEach((btn) => {
      btn.onclick = () => {
        const k = btn.parentElement.dataset.k;
        sort = sort.key === k ? { key: k, dir: -sort.dir } : { key: k, dir: stat(k).higher ? -1 : 1 };
        draw();
      };
    });
    t.querySelectorAll("button.bot").forEach((btn) => { btn.onclick = () => showDetail(btn.dataset.b); });
  }

  function drawChart(rows) {
    const s = stat(chartKey);
    $("#rv-chart-title").textContent = s.label;
    const svg = $("#rv-chart-svg");
    if (!rows.length) { svg.innerHTML = ""; return; }
    const vals = rows.map((r) => s.get(r));
    const lo = Math.min(0, ...vals);
    const hi = Math.max(...vals);
    const base = chartKey === "elo" ? Math.min(...vals) - 50 : lo;  // Elo: zoom on the spread
    const W = 640, L = 170, R = 60, H = 18, G = 4;
    const scale = (v) => ((v - base) / ((hi - base) || 1)) * (W - L - R);
    svg.setAttribute("viewBox", `0 0 ${W} ${rows.length * (H + G)}`);
    svg.innerHTML = rows.map((r, i) => {
      const y = i * (H + G);
      const w = Math.max(1, scale(s.get(r)));
      const txt = s.pct ? (100 * s.get(r)).toFixed(1) + "%" : chartKey === "avg_rank" ? s.get(r).toFixed(2) : String(s.get(r));
      return `<g><text x="${L - 8}" y="${y + H * 0.72}" text-anchor="end" class="lbl">${esc(label(r.bot))}</text>` +
        `<rect x="${L}" y="${y}" width="${w.toFixed(1)}" height="${H}" rx="2" class="bar${cheater(r.bot) ? " cheat" : r.bot.includes(":") ? " net" : ""}"><title>${esc(label(r.bot))}: ${txt}</title></rect>` +
        `<text x="${L + w + 6}" y="${y + H * 0.72}" class="val">${txt}</text></g>`;
    }).join("");
  }

  function shade(share) {
    if (share === null || share === undefined) return "#e8e6df";
    const t = Math.max(-1, Math.min(1, (share - 0.5) * 2.5));
    const mid = [246, 244, 238], end = t > 0 ? [0, 122, 94] : [178, 34, 52];
    const a = Math.abs(t);
    return `rgb(${mid.map((m, i) => Math.round(m + (end[i] - m) * a)).join(",")})`;
  }

  function drawGrid() {
    const g = $("#rv-grid");
    if (!data || data.rows.length < 2) {
      g.innerHTML = '<p class="hint">Pick two or more bots to see who beats whom.</p>';
      return;
    }
    const m = data.matrix;
    const order = sortedRows().map((r) => m.bots.indexOf(r.bot));
    let html = '<table class="h2h"><thead><tr><th></th>' + order.map((j) => `<th class="col"><span>${esc(label(m.bots[j]))}</span></th>`).join("") + "</tr></thead><tbody>";
    for (const i of order) {
      html += `<tr><th class="rowh">${esc(label(m.bots[i]))}</th>`;
      for (const j of order) {
        if (i === j) { html += '<td class="self"></td>'; continue; }
        const sh = m.share[i][j];
        const tip = sh === null ? "never met" : `${label(m.bots[i])} placed above ${label(m.bots[j])} in ${(100 * sh).toFixed(0)}% of ${m.games[i][j]} comparisons; mean margin ${signed((m.points[i][j] || 0).toFixed(1))} points`;
        html += `<td style="background:${shade(sh)}" title="${esc(tip)}">${sh === null ? "" : Math.round(100 * sh)}</td>`;
      }
      html += "</tr>";
    }
    g.innerHTML = html + "</tbody></table>";
  }

  function showDetail(b) {
    detail = b;
    const c = catalog[b] || { label: b, group: "", desc: "", long: "" };
    const p = $("#rv-detail");
    p.hidden = false;
    p.innerHTML = `<button type="button" class="close" aria-label="Close">×</button>` +
      `<p class="hint">${esc(c.group)}</p><h2>${esc(c.label)}</h2><p><b>${esc(c.desc)}</b></p>` +
      (c.long || "").split("\n\n").map((para) => `<p>${esc(para)}</p>`).join("");
    p.querySelector(".close").onclick = () => { p.hidden = true; detail = null; };
  }

  return {
    show() {
      if (!started) start().catch((e) => { $("#rv-status").textContent = e.message; });
    },
  };
})();
