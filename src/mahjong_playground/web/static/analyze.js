"use strict";

// Analyze tab (#132): paste a wall or game logs, see which seats the walls favoured.
// Numbers come from POST /api/analyze; "Replay" opens a round in the Play tab's replay
// viewer (uses api(), post(), tileEl() and showView() from app.js, loaded after this).

const Analyze = (() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const pct = (x) => (x === null || x === undefined ? "–" : (100 * x).toFixed(0) + "%");
  let started = false;
  let last = null;
  let aliases = {};
  let busy = false;

  function opts() {
    return {
      order: document.querySelector('input[name="az-order"]:checked').value,
      dealer: Number($("#az-dealer").value),
      round_wind: Number($("#az-wind").value),
      aliases,
    };
  }

  function status(msg, err = false) {
    const el = $("#az-status");
    el.textContent = msg;
    el.classList.toggle("err", err);
  }

  async function run() {
    const text = $("#az-text").value.trim();
    if (!text) {
      status("Paste a game link, a game log or a wall first.", true);
      return;
    }
    if (busy) return;
    busy = true;
    $("#az-run").disabled = true;
    status("Analysing… (a few seconds per game; a link is fetched first)");
    try {
      last = await api("/api/analyze", { text, opts: opts() });
      status(summary(last));
      draw(last);
    } catch (e) {
      status(e.message, true);
    } finally {
      busy = false;
      $("#az-run").disabled = false;
    }
  }

  function summary(r) {
    if (r.kind === "wall") return "Read a wall (" + (r.format === "majsoul-wall" ? "Mahjong Soul order" : "this engine's order") + ").";
    const rounds = r.games.reduce((n, g) => n + g.rounds.length, 0);
    return `Read ${r.games.length} game${r.games.length > 1 ? "s" : ""} (${r.format}), ${rounds} rounds.`;
  }

  function hand(ids) {
    const div = document.createElement("div");
    div.className = "hand";
    for (const id of ids) div.append(tileEl(id));
    return div;
  }

  function resultText(res, names) {
    if (!res) return "unfinished";
    if (res.kind === "tsumo") return `${esc(names[res.winners[0]])} tsumo`;
    if (res.kind === "ron") return res.winners.map((w) => esc(names[w])).join(", ") + ` ron off ${esc(names[res.loser])}`;
    return esc(res.kind.replace(/_/g, " "));
  }

  function seatCell(s, best, showHand) {
    const td = document.createElement("td");
    const away = s.shanten <= 0 ? "tenpai" : `${s.shanten} away`;
    const alone = s.draws_to_tenpai === undefined ? "" : s.draws_to_tenpai < 0 ? ", not alone" : `, alone in ${s.draws_to_tenpai}`;
    td.innerHTML = `<span class="fav${best ? " top" : ""}">${pct(s.favour)}</span>` +
      `<span class="sub">${away}, ${s.ukeire} ukeire, ${s.dora} dora${showHand ? alone : ""}</span>`;
    td.title = s.hand;
    if (showHand) td.append(hand(s.hand_ids));
    return td;
  }

  async function openReplay(game, start) {
    try {
      await api("/api/replay/load", game.log);
      await post("/api/replay/seek", { index: start });
      showView("play");
    } catch (e) {
      status("Could not open the replay: " + e.message, true);
    }
  }

  function gameEl(r, game) {
    const wrap = document.createElement("section");
    wrap.className = "az-game";
    const h = document.createElement("h2");
    h.textContent = game.title;
    if (game.log) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Open replay";
      b.addEventListener("click", () => openReplay(game, 0));
      h.append(b);
    }
    wrap.append(h);
    if (game.wall_source === "tenhou-seed") {
      const w = document.createElement("p");
      w.className = "hint";
      w.textContent = "Complete walls: rebuilt from Tenhou's shuffle seed, so every tile of every round is known.";
      wrap.append(w);
    }
    if (r.kind === "wall" && !r.verified_order) {
      const w = document.createElement("p");
      w.className = "az-warn";
      w.textContent = "The Mahjong Soul wall order is not yet checked against a real record: compare these starting hands with the game before trusting the numbers.";
      wrap.append(w);
    }
    if (!r.odds_available) {
      const w = document.createElement("p");
      w.className = "az-warn";
      w.textContent = "Wall favour needs the C++ core (pip install ./cpp); starting-hand stats only.";
      wrap.append(w);
    }
    if (game.totals.length) {
      const t = game.totals.filter((x) => x.favour !== null);
      if (t.length) {
        const top = t.reduce((a, b) => (b.favour > a.favour ? b : a));
        const fr = game.rounds.filter((x) => x.favour);
        const even = fr.reduce((n, x) => n + (1 - x.favour.draw) / 4, 0) / fr.length;
        const p = document.createElement("p");
        p.className = "hint";
        p.textContent = `Over the game the walls favoured ${top.name} most (average win share ${pct(top.favour)}; an even share here is ${pct(even)}).`;
        wrap.append(p);
      }
    }
    const tbl = document.createElement("table");
    tbl.className = "az";
    const head = tbl.createTHead().insertRow();
    for (const x of ["Round", "Known", ...game.names, "Result", ""]) {
      const th = document.createElement("th");
      th.textContent = x;
      head.append(th);
    }
    const body = tbl.createTBody();
    const showHand = r.kind === "wall";
    for (const rnd of game.rounds) {
      const tr = body.insertRow();
      const fav = rnd.seats.map((s) => s.favour ?? -1);
      const best = Math.max(...fav);
      tr.insertCell().innerHTML = `${esc(rnd.label)}<span class="sub">dealer ${esc(game.names[rnd.dealer])}</span>`;
      const k = tr.insertCell();
      k.className = "num";
      k.textContent = `${rnd.known}/136`;
      rnd.seats.forEach((s, p) => tr.append(seatCell(s, best >= 0 && fav[p] === best, showHand)));
      tr.insertCell().innerHTML = resultText(rnd.result, game.names);
      const c = tr.insertCell();
      if (game.log) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = "Replay";
        b.setAttribute("aria-label", `Replay ${rnd.label}`);
        b.addEventListener("click", () => openReplay(game, rnd.replay_at));
        c.append(b);
      }
    }
    if (game.totals.length) {
      const tr = tbl.createTFoot().insertRow();
      tr.insertCell().textContent = "Game";
      tr.insertCell();
      for (const t of game.totals) {
        tr.insertCell().innerHTML = `<span class="fav">${pct(t.favour)}</span><span class="sub">${t.wins} wins, ${t.start_shanten.toFixed(1)} away on average</span>`;
      }
      tr.insertCell();
      tr.insertCell();
    }
    const sc = document.createElement("div");
    sc.className = "rv-scroll";
    sc.append(tbl);
    wrap.append(sc);
    return wrap;
  }

  function verdict(f) {
    const odds = (p) => (p <= 0 ? "never" : `1 in ${Math.max(1, Math.round(1 / p)).toLocaleString()}`);
    if (f.p_better < 0.01) return `better than fair shuffles: chance gives hands this good ${odds(f.p_better)}`;
    if (f.p_worse < 0.01) return `worse than fair shuffles: chance gives hands this bad ${odds(f.p_worse)}`;
    return "consistent with fair shuffles";
  }

  function accountsEl(r) {
    const wrap = document.createElement("section");
    wrap.className = "az-game";
    wrap.innerHTML = '<h2>Players across the games</h2><p class="hint">Rename a player to merge accounts: give two the same name. Fair deal compares their starting hands with fair shuffles.</p>';
    const tbl = document.createElement("table");
    tbl.className = "az";
    const head = tbl.createTHead().insertRow();
    for (const x of ["Player", "Games", "Rounds", "Wall favours", "Starting hands", "Fair deal"]) {
      const th = document.createElement("th");
      th.textContent = x;
      head.append(th);
    }
    const body = tbl.createTBody();
    for (const a of r.accounts) {
      const tr = body.insertRow();
      const inp = document.createElement("input");
      inp.value = a.name;
      inp.setAttribute("aria-label", `Name for ${a.name}`);
      inp.addEventListener("change", () => {
        const v = inp.value.trim();
        if (!v || v === a.name) return;
        for (const k of Object.keys(aliases)) if (aliases[k] === a.name) aliases[k] = v;
        aliases[a.name] = v;
        run();
      });
      tr.insertCell().append(inp);
      for (const v of [a.games, a.rounds]) {
        const td = tr.insertCell();
        td.className = "num";
        td.textContent = v;
      }
      tr.insertCell().textContent = pct(a.favour_mean);
      tr.insertCell().textContent = `${a.fair_deal.mean.toFixed(2)} away (fair ${a.fair_deal.fair_mean.toFixed(2)})`;
      tr.insertCell().textContent = verdict(a.fair_deal);
    }
    const sc = document.createElement("div");
    sc.className = "rv-scroll";
    sc.append(tbl);
    wrap.append(sc);
    return wrap;
  }

  function draw(r) {
    const out = $("#az-out");
    out.replaceChildren();
    for (const w of r.warnings || []) {
      const p = document.createElement("p");
      p.className = "az-warn";
      p.textContent = w;
      out.append(p);
    }
    for (const g of r.games) out.append(gameEl(r, g));
    if (r.accounts.length) out.append(accountsEl(r));
  }

  async function readFiles(files) {
    const texts = await Promise.all([...files].map((f) => f.text()));
    $("#az-text").value = texts.join("\n");
    aliases = {};
    run();
  }

  // the Mahjong Soul helper as a bookmarklet: the readable source minus comment lines
  async function bookmarklet() {
    try {
      const src = await (await fetch("majsoul-helper.js")).text();
      const code = src.split("\n").filter((l) => !l.trim().startsWith("//")).join("\n");
      $("#az-ms-bookmark").href = "javascript:" + encodeURIComponent(code);
    } catch (_e) {
      $("#az-ms-bookmark").removeAttribute("href");
    }
  }

  function start() {
    bookmarklet();
    $("#az-ms-bookmark").addEventListener("click", (e) => {
      e.preventDefault();
      status("Drag the link to your bookmarks bar, then click it on a Mahjong Soul replay.");
    });
    $("#az-run").addEventListener("click", () => { aliases = {}; run(); });
    $("#az-files").addEventListener("change", (e) => {
      if (e.target.files.length) readFiles(e.target.files);
      e.target.value = "";
    });
    const ta = $("#az-text");
    ta.addEventListener("dragover", (e) => { e.preventDefault(); ta.classList.add("drop"); });
    ta.addEventListener("dragleave", () => ta.classList.remove("drop"));
    ta.addEventListener("drop", (e) => {
      ta.classList.remove("drop");
      if (e.dataTransfer.files.length) {
        e.preventDefault();
        readFiles(e.dataTransfer.files);
      }
    });
    ta.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) run();
    });
    for (const id of ["#az-dealer", "#az-wind"]) $(id).addEventListener("change", () => last && last.kind === "wall" && run());
    for (const el of document.querySelectorAll('input[name="az-order"]')) el.addEventListener("change", () => last && last.kind === "wall" && run());
  }

  return {
    show() {
      if (!started) {
        started = true;
        start();
      }
    },
  };
})();
