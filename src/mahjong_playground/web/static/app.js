"use strict";

const FACES = [];
for (const s of ["Man", "Pin", "Sou"]) for (let i = 1; i <= 9; i++) FACES.push(s + i);
FACES.push("Ton", "Nan", "Shaa", "Pei", "Haku", "Hatsu", "Chun");
const RED = new Set([16, 52, 88]);
const KANJI = { E: "東", S: "南", W: "西", N: "北" };
const WINDS = { E: "East", S: "South", W: "West", N: "North" };
const SEAT_KINDS = [
  ["human", "You"],
  ["heuristic", "Heuristic bot"],
  ["random", "Random bot"],
  ["rule:both:honors:0", "Calls everything, keeps honors"],
  ["rule:never::1", "Tsumogiri bot"],
];
const KIND_NAMES = ["chi", "pon", "open kan", "closed kan", "added kan"];

const $ = (s) => document.querySelector(s);
let view = null;
let timer = null;
let busy = false;
let autoplay = false;
let formDirty = false;
let odds = null;
let oddsKey = null;
let oddsBusy = false;

// --- tiles -------------------------------------------------------------------------

function tileEl(id, opts = {}) {
  const el = document.createElement(opts.button ? "button" : "div");
  el.className = "tile" + (opts.big ? " big" : "") + (opts.cls ? " " + opts.cls : "");
  if (id === -2 || id === null || id === undefined) {
    el.classList.add("back");
    el.setAttribute("aria-label", "hidden tile");
    return el;
  }
  const t = id >> 2;
  const face = RED.has(id) ? FACES[t] + "-Dora" : FACES[t];
  const img = document.createElement("img");
  img.src = `/tiles/${face}.svg`;
  img.alt = "";
  el.appendChild(img);
  el.setAttribute("aria-label", tileName(id));
  el.title = tileName(id);
  return el;
}

function tileName(id) {
  const t = id >> 2;
  if (t >= 27) return ["East", "South", "West", "North", "White", "Green", "Red"][t - 27];
  const n = RED.has(id) ? "red 5" : String((t % 9) + 1);
  return n + " " + ["man", "pin", "sou"][Math.floor(t / 9)];
}

// --- api ---------------------------------------------------------------------------

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function post(path, body = {}) {
  try {
    view = await api(path, body);
    render();
  } catch (e) {
    $("#status").textContent = e.message;
  }
}

// --- rendering ---------------------------------------------------------------------

function render() {
  clearTimeout(timer);
  const v = view;
  const s = v.state;
  const replay = v.mode === "replay";
  const viewer = replay ? 0 : v.viewer;
  const waiting = replay ? [] : v.waiting;
  const legal = !replay && waiting.length ? v.legal[String(waiting[0])] : [];
  const me = waiting[0];

  for (let pos = 0; pos < 4; pos++) {
    const p = (viewer + pos) % 4;
    renderSeat(document.querySelector(`.layer[data-pos="${pos}"]`), s, p, pos, me === p ? legal : [], v);
  }
  renderCompass(s, viewer);
  renderActions(legal, me, s);
  renderSide(v);
  renderResult(v);
  renderOdds();
  requestOdds();
  schedule();
}

function renderSeat(layer, s, p, pos, legal, v) {
  layer.replaceChildren();
  const seat = s.seats[p];
  const big = pos === 0;

  const name = document.createElement("div");
  name.className = "seat-name";
  name.textContent = v.mode === "replay" ? (v.agents[p] || "") : v.names[p];
  layer.appendChild(name);

  const row = document.createElement("div");
  row.className = "hand-row";
  const hand = document.createElement("div");
  hand.className = "hand";
  const discards = new Map(legal.filter((a) => a.kind === "discard").map((a) => [a.tile, a.action]));
  const restricted = discards.size > 0 && (seat.hand || []).concat([seat.drawn]).some((id) => id >= 0 && !discards.has(id));
  if (restricted) hand.classList.add("restricted");

  const addTile = (id, cls) => {
    const isLegal = discards.has(id);
    const el = tileEl(seat.hand ? id : -2, { big, button: big, cls: (cls || "") + (isLegal ? " legal" : "") });
    if (isLegal) el.addEventListener("click", () => post("/api/act", { seat: p, action: discards.get(id) }));
    else if (big) el.tabIndex = -1;
    hand.appendChild(el);
  };
  if (seat.hand) seat.hand.forEach((id) => addTile(id));
  else for (let i = 0; i < seat.hand_size - (seat.drawn >= 0 || seat.drawn === -2 ? 1 : 0); i++) addTile(-2);
  if (seat.drawn !== -1) addTile(seat.drawn, "drawn");
  row.appendChild(hand);

  const melds = document.createElement("div");
  melds.className = "melds";
  for (const m of seat.melds) {
    const el = document.createElement("div");
    el.className = "meld";
    el.title = KIND_NAMES[m.kind];
    // called tile sits sideways on the side it came from (1 right, 2 across, 3 left)
    const side = m.kind === 3 ? -1 : m.from === 3 ? 0 : m.from === 2 ? 1 : m.tiles.length - 1;
    m.tiles.forEach((id, i) => {
      const hidden = m.kind === 3 && (i === 0 || i === 3);
      el.appendChild(tileEl(hidden ? -2 : id, { cls: i === side ? "sideways" : "" }));
    });
    melds.appendChild(el);
  }
  row.appendChild(melds);
  layer.appendChild(row);

  const pond = document.createElement("div");
  pond.className = "pond";
  for (const d of seat.discards) {
    const cls = [d.riichi ? "sideways" : "", d.called ? "called" : "", d.tsumogiri ? "tsumogiri" : ""].join(" ");
    pond.appendChild(tileEl(d.tile, { cls }));
  }
  if (s.call_tile >= 0 && s.call_from === p) {
    pond.lastChild && pond.lastChild.classList.add("offered");
  }
  layer.appendChild(pond);
}

function renderCompass(s, viewer) {
  const c = $("#compass");
  c.replaceChildren();
  const mid = document.createElement("div");
  mid.className = "mid";
  const round = document.createElement("div");
  round.className = "round";
  round.textContent = `${WINDS[s.round[0]]} ${s.round.slice(1)}`;
  const counters = document.createElement("div");
  counters.className = "counters";
  counters.innerHTML = `${s.tiles_left} tiles left<br>${s.honba} honba, ${s.sticks} riichi`;
  const dora = document.createElement("div");
  dora.className = "dora";
  dora.title = "Dora indicators";
  for (let i = 0; i < 5; i++) dora.appendChild(tileEl(i < s.dora.length ? s.dora[i] : -2));
  mid.append(round, dora, counters);
  c.appendChild(mid);
  for (let pos = 0; pos < 4; pos++) {
    const p = (viewer + pos) % 4;
    const seat = s.seats[p];
    const card = document.createElement("div");
    card.className = `seatcard sc-${pos}` + (s.turn === p && s.phase !== 2 ? " turn" : "") + (seat.wind === "E" ? " dealer" : "");
    card.innerHTML = `<span class="wind">${KANJI[seat.wind]}</span><span class="score">${seat.score}</span>`;
    if (odds && odds.available && !odds.hidden && odds.first) {
      card.insertAdjacentHTML("beforeend", `<span class="odds odds-${p}" title="Chance to finish 1st">${pct(odds.first[p])}</span>`);
    }
    card.title = `Seat ${p}: ${WINDS[seat.wind]}`;
    if (seat.riichi) card.insertAdjacentHTML("beforeend", '<span class="stick" title="Riichi"></span>');
    c.appendChild(card);
  }
}

function renderActions(legal, seat, s) {
  const bar = $("#actions");
  bar.replaceChildren();
  const others = legal.filter((a) => a.kind !== "discard");
  if (!others.length) return;
  for (const a of others) {
    const b = document.createElement("button");
    const label = { tsumo: "Tsumo", ron: "Ron", riichi: "Riichi", pon: "Pon", daiminkan: "Kan",
      kyuushu: "Abort (nine terminals)", pass: "Pass", chi: "Chi", kan: "Kan" }[a.kind] || a.name;
    b.append(label);
    if (a.kind === "tsumo" || a.kind === "ron") b.className = "win";
    if (a.kind === "pass") b.className = "pass";
    for (const id of a.tiles || []) b.appendChild(tileEl(id));
    if (["chi", "pon", "daiminkan", "ron"].includes(a.kind) && s.call_tile >= 0) b.appendChild(tileEl(s.call_tile));
    b.addEventListener("click", () => post("/api/act", { seat, action: a.action }));
    bar.appendChild(b);
  }
}

function renderSide(v) {
  const replay = v.mode === "replay";
  $("#replay").hidden = !replay;
  $("#controls").hidden = replay;
  $("#new-game").hidden = replay;
  $("#decisions").hidden = replay;
  const status = $("#status");
  if (replay) {
    status.textContent = `Replay of seed ${v.seed}: move ${v.index} of ${v.length}`;
    $("#replay-pos").max = v.length;
    $("#replay-pos").value = v.index;
    $("#replay-info").textContent = v.last_action ? `Seat ${v.last_action.seat}: ${v.last_action.name}` : "Start of game";
  } else if (v.over) {
    status.textContent = "Game over.";
  } else if (v.round_end) {
    status.textContent = "Round over.";
  } else if (v.waiting.length) {
    status.textContent = v.legal[String(v.waiting[0])].every((a) => a.kind === "discard") ? "Your turn: pick a tile to discard." : "Your call.";
  } else {
    status.textContent = `Seed ${v.seed}`;
  }
  const humans = replay ? [] : v.kinds.filter((k) => k === "human");
  $("#watch-controls").hidden = humans.length > 0;
  $("#auto").setAttribute("aria-pressed", String(autoplay));
  $("#reveal").checked = !!v.reveal;
  if (!replay && !formDirty) v.kinds.forEach((k, p) => { $(`#seat-${p}`).value = k; });
  if (!replay && !formDirty) $("#seed").value = v.seed;

  // last moves + bot reasoning
  const last = $("#last");
  last.replaceChildren();
  if (!replay) {
    v.last.forEach((m, p) => {
      if (!m) return;
      const div = document.createElement("div");
      div.className = "move";
      div.innerHTML = `<b>Seat ${p}</b> (${v.names[p]}): ${m.name}`;
      if (m.info && m.info.candidates) {
        const sh = m.info.shanten;
        div.insertAdjacentHTML("beforeend", ` <span class="hint">shanten ${sh}${m.info.defending ? ", folding" : ""}</span>`);
        const ol = document.createElement("ol");
        for (const c of m.info.candidates.slice(0, 4)) {
          const li = document.createElement("li");
          li.textContent = c.name + (c.ukeire !== undefined ? `, ${c.ukeire} improving tiles` : "");
          ol.appendChild(li);
        }
        div.appendChild(ol);
      }
      last.appendChild(div);
    });
  }

  // wall
  const wall = v.state.wall;
  $("#wall-panel").hidden = !wall;
  if (wall) {
    const w = $("#wall");
    w.replaceChildren();
    const line = (title, ids) => {
      const p = document.createElement("p");
      p.textContent = title;
      const d = document.createElement("div");
      d.className = "line";
      ids.forEach((id) => d.appendChild(tileEl(id)));
      w.append(p, d);
    };
    line("Next draws", wall.next);
    line("Replacement tiles (kan)", wall.rinshan);
    line("Dora indicators", wall.dora);
    line("Ura dora indicators", wall.ura);
    if (v.wall_stats) {
      const t = document.createElement("table");
      t.id = "wall-stats";
      t.innerHTML = "<tr><th>Seat</th><th>Start shanten</th><th>Ukeire</th><th>Dora</th><th>Draws to tenpai</th></tr>" +
        v.wall_stats.map((r) => `<tr><td>${r.seat}</td><td>${r.shanten}</td><td>${r.ukeire}</td><td>${r.dora}</td>` +
          `<td>${r.draws_to_tenpai < 0 ? "not reached" : r.draws_to_tenpai}</td></tr>`).join("");
      const p = document.createElement("p");
      p.textContent = "Starting hands on this wall (draws to tenpai if each seat played alone on its own draws):";
      w.append(p, t);
    }
  }

  // history
  const tb = $("#history tbody");
  tb.replaceChildren();
  for (const h of v.history || []) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${h.round}${h.honba ? "-" + h.honba : ""}</td><td>${h.kind}</td>` +
      h.deltas.map((d) => `<td class="num">${d > 0 ? "+" : ""}${d || ""}</td>`).join("");
    tb.appendChild(tr);
  }
  if (v.final) {
    const tr = document.createElement("tr");
    tr.innerHTML = "<td><b>Final</b></td><td>points</td>" + v.final.points.map((x) => `<td class="num"><b>${x.toFixed(1)}</b></td>`).join("");
    tb.appendChild(tr);
  }
}

function renderResult(v) {
  const box = $("#result");
  const re = v.round_end;
  if (!re || (v.mode === "replay" && !re.state)) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.replaceChildren();
  const r = re.result || re;
  const card = document.createElement("div");
  card.className = "card";
  const titles = { tsumo: "Tsumo", ron: "Ron", ryuukyoku: "Exhaustive draw", nagashi_mangan: "Nagashi mangan",
    kyuushu: "Aborted: nine terminals", suufon_renda: "Aborted: four winds", suucha_riichi: "Aborted: four riichi",
    suukaikan: "Aborted: four kans", sanchahou: "Aborted: triple ron" };
  const h2 = document.createElement("h2");
  h2.textContent = titles[r.kind] || r.kind;
  card.appendChild(h2);
  for (const h of r.hands || []) {
    const p = document.createElement("p");
    p.className = "yaku";
    p.textContent = `${h.han} han ${h.fu} fu${h.yaku_level ? " (" + h.yaku_level + ")" : ""}: ${h.yaku.join(", ")}`;
    card.appendChild(p);
  }
  const st = re.state;
  const hands = document.createElement("div");
  hands.className = "hands";
  for (let p = 0; p < 4; p++) {
    const row = document.createElement("div");
    const who = document.createElement("span");
    who.className = "who";
    const tags = [];
    if ((r.winners || []).includes(p)) tags.push("won");
    if (r.loser === p) tags.push("dealt in");
    if ((r.tenpai || []).includes(p)) tags.push("tenpai");
    who.textContent = `Seat ${p} ${st.seats[p].wind}` + (tags.length ? ` (${tags.join(", ")})` : "");
    const delta = document.createElement("span");
    const d = r.deltas[p];
    delta.className = "delta " + (d > 0 ? "plus" : d < 0 ? "minus" : "");
    delta.textContent = d > 0 ? "+" + d : String(d);
    const tiles = document.createElement("span");
    tiles.style.display = "flex";
    (st.seats[p].hand || []).forEach((id) => tiles.appendChild(tileEl(id)));
    if (st.seats[p].drawn >= 0) {
      const t = tileEl(st.seats[p].drawn);
      t.style.marginLeft = "6px";
      tiles.appendChild(t);
    }
    if (r.kind === "ron" && (r.winners || []).includes(p) && r.win_tile >= 0) {
      tiles.appendChild(tileEl(r.win_tile, { cls: "win-tile" }));
    }
    for (const m of st.seats[p].melds) {
      const g = document.createElement("span");
      g.style.cssText = "display:flex;margin-left:8px";
      m.tiles.forEach((id) => g.appendChild(tileEl(id)));
      tiles.appendChild(g);
    }
    row.append(who, delta, tiles);
    hands.appendChild(row);
  }
  card.appendChild(hands);
  if (re.result && re.result.ura && re.result.ura.length && (r.hands || []).some((h) => h.yaku.some((y) => /Riichi/.test(y)))) {
    const p = document.createElement("p");
    p.className = "yaku";
    p.textContent = "Ura dora indicators: " + re.result.ura.map(tileName).join(", ");
    card.appendChild(p);
  }
  if (v.mode !== "replay") {
    const btn = document.createElement("button");
    btn.className = "primary";
    btn.textContent = v.over ? "Show final scores" : "Next round";
    btn.addEventListener("click", () => post("/api/continue"));
    card.appendChild(btn);
    setTimeout(() => btn.focus(), 0);
  }
  box.appendChild(card);
}

// --- win odds --------------------------------------------------------------------

const pct = (x) => `${Math.round(x * 100)}%`;

function currentOddsKey(v) {
  if (!v || v.over) return null;
  return v.mode === "replay" ? `r${v.index}` : `p${v.seed}:${v.n_actions}:${v.reveal}`;
}

async function requestOdds() {
  const key = currentOddsKey(view);
  if (key === oddsKey || oddsBusy) return;
  if (key === null) { odds = null; oddsKey = null; renderOdds(); return; }
  oddsBusy = true;
  try {
    const got = await api("/api/odds");
    oddsKey = key;
    odds = got;
  } catch (e) {
    odds = null;
    oddsKey = key;
  }
  oddsBusy = false;
  renderOdds();
  renderCompass(view.state, view.mode === "replay" ? 0 : view.viewer);
  if (currentOddsKey(view) !== oddsKey) requestOdds();  // the game moved on meanwhile
}

function oddsBar(label, values, extra) {
  const row = document.createElement("div");
  row.className = "odds-row";
  const name = document.createElement("span");
  name.className = "odds-label";
  name.textContent = label;
  const bar = document.createElement("div");
  bar.className = "odds-bar";
  const seats = view.state.seats;
  const parts = values.map((x, p) => ({ x, cls: `odds-${p}`, text: KANJI[seats[p].wind],
    title: `Seat ${p} (${WINDS[seats[p].wind]}): ${pct(x)}` }));
  if (extra) parts.push(extra);
  for (const part of parts) {
    if (part.x <= 0) continue;
    const seg = document.createElement("span");
    seg.className = "seg " + part.cls;
    seg.style.flexGrow = String(part.x);
    seg.title = part.title;
    if (part.x >= 0.08) seg.textContent = part.text === "draw" ? `draw ${pct(part.x)}` : `${part.text} ${pct(part.x)}`;
    bar.appendChild(seg);
  }
  row.append(name, bar);
  return row;
}

function renderOdds() {
  const panel = $("#odds-panel");
  const body = $("#odds-body");
  const note = $("#odds-note");
  const fresh = odds && oddsKey === currentOddsKey(view);
  panel.hidden = !odds || !odds.available;
  if (panel.hidden) return;
  panel.classList.toggle("stale", !fresh);
  body.replaceChildren();
  if (odds.hidden) {
    note.textContent = "Turn on “Show all hands” to see win odds: they are worked out from every player's hand.";
    return;
  }
  const draw = (x) => ({ x, cls: "odds-draw", text: "draw", title: `No winner: ${pct(x)}` });
  body.append(
    oddsBar("Finish 1st", odds.first),
    oddsBar("Win this hand", odds.win, draw(odds.draw)),
    oddsBar("Wall favours", odds.wall.win, draw(odds.wall.draw)),
  );
  note.textContent = `Bots play the rest of the game ${odds.n} times from here, knowing every hand but not the wall. ` +
    "“Wall favours” replays this hand on its real wall with slightly random play.";
}

// --- bot pacing --------------------------------------------------------------------

function schedule() {
  const v = view;
  if (v.mode !== "play" || v.over || v.round_end || !v.bots_pending) return;
  const humans = v.kinds.includes("human");
  if (!humans && !autoplay) return;
  const delay = Number($("#speed").max) - Number($("#speed").value);
  timer = setTimeout(stepBot, delay);
}

async function stepBot() {
  if (busy) return;
  busy = true;
  await post("/api/step");
  busy = false;
}

// --- controls ----------------------------------------------------------------------

function buildForm() {
  const seats = $("#seats");
  const defaults = ["human", "heuristic", "heuristic", "heuristic"];
  for (let p = 0; p < 4; p++) {
    const row = document.createElement("div");
    row.className = "row";
    const id = `seat-${p}`;
    row.innerHTML = `<label for="${id}">Seat ${p}</label>`;
    const sel = document.createElement("select");
    sel.id = id;
    for (const [val, label] of SEAT_KINDS) sel.add(new Option(label, val, false, val === defaults[p]));
    sel.addEventListener("change", () => { formDirty = true; });
    row.appendChild(sel);
    seats.appendChild(row);
  }
  const hands = $("#scenario-hands");
  for (let p = 0; p < 4; p++) {
    hands.insertAdjacentHTML("beforeend", `<label>Seat ${p} hand <input id="sc-${p}" placeholder="up to 13 tiles"></label>`);
  }
}

function newGame() {
  const cfg = {
    seed: Number($("#seed").value) || 0,
    seats: [0, 1, 2, 3].map((p) => $(`#seat-${p}`).value),
    reveal: $("#reveal").checked,
  };
  const hands = [0, 1, 2, 3].map((p) => $(`#sc-${p}`).value.trim());
  const draws = $("#sc-draws").value.trim();
  const dora = $("#sc-dora").value.trim();
  if (hands.some(Boolean) || draws || dora) cfg.scenario = { hands, draws, dora };
  autoplay = false;
  formDirty = false;
  post("/api/new", cfg);
}

function showView(name) {
  for (const b of document.querySelectorAll("#tabs button")) b.setAttribute("aria-pressed", String(b.dataset.view === name));
  $("#results-view").hidden = name !== "results";
  if (name === "results") Results.show();
  localStorage.setItem("mjp.view", name);
  history.replaceState(null, "", name === "results" ? "#results" : "#");
}

function init() {
  buildForm();
  for (const b of document.querySelectorAll("#tabs button")) b.addEventListener("click", () => showView(b.dataset.view));
  if (location.hash === "#results" || localStorage.getItem("mjp.view") === "results") showView("results");
  $("#start").addEventListener("click", newGame);
  $("#random-seed").addEventListener("click", () => { formDirty = true; $("#seed").value = Math.floor(Math.random() * 1e9); });
  $("#seed").addEventListener("input", () => { formDirty = true; });
  $("#reveal").addEventListener("change", (e) => post("/api/reveal", { reveal: e.target.checked }));
  $("#step").addEventListener("click", () => { autoplay = false; stepBot(); });
  $("#auto").addEventListener("click", () => { autoplay = !autoplay; render(); });
  $("#speed").addEventListener("change", () => render());
  $("#download").addEventListener("click", async () => {
    const log = await api("/api/log");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(log)], { type: "application/json" }));
    a.download = `mahjong-seed${log.seed}.json`;
    a.click();
  });
  $("#load").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      await post("/api/replay/load", JSON.parse(await f.text()));
    } catch (err) {
      $("#status").textContent = "Could not open that file (expects a playground log or tenhou.net/6 JSON): " + err.message;
    }
    e.target.value = "";
  });
  $("#replay-pos").addEventListener("input", (e) => post("/api/replay/seek", { index: Number(e.target.value) }));
  $("#replay-prev").addEventListener("click", () => post("/api/replay/seek", { index: view.index - 1 }));
  $("#replay-next").addEventListener("click", () => post("/api/replay/seek", { index: view.index + 1 }));
  $("#replay-close").addEventListener("click", () => post("/api/replay/close"));
  document.addEventListener("keydown", (e) => {
    if (view && view.mode === "replay" && e.target.tagName !== "INPUT") {
      if (e.key === "ArrowRight") post("/api/replay/seek", { index: view.index + 1 });
      if (e.key === "ArrowLeft") post("/api/replay/seek", { index: view.index - 1 });
    }
  });
  api("/api/state").then((v) => { view = v; render(); });
}

init();
