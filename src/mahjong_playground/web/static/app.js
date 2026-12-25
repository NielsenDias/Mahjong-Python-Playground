"use strict";

const FACES = [];
for (const s of ["Man", "Pin", "Sou"]) for (let i = 1; i <= 9; i++) FACES.push(s + i);
FACES.push("Ton", "Nan", "Shaa", "Pei", "Haku", "Hatsu", "Chun");
const RED = new Set([16, 52, 88]);
const KANJI = { E: "東", S: "南", W: "西", N: "北" };
const WINDS = { E: "East", S: "South", W: "West", N: "North" };
let BOTS = [];           // seat catalog from /api/bots
const BOT_BY_NAME = {};
const botLabel = (name) => (BOT_BY_NAME[name] ? BOT_BY_NAME[name].label : name);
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
let prevView = null;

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
  el.dataset.t = String(t);
  const face = RED.has(id) ? FACES[t] + "-Dora" : FACES[t];
  const img = document.createElement("img");
  img.src = `tiles/${face}.svg`;
  img.alt = "";
  el.appendChild(img);
  if (t === 31) el.classList.add("haku"); // the haku face is blank in this tile set: draw its frame
  el.setAttribute("aria-label", tileName(id));
  el.title = tileName(id);
  return el;
}

// "discard 6z" -> "discard Green", "daiminkan" -> "open kan" (#117)
const VERBS = { daiminkan: "open kan", kyuushu: "abort (nine terminals)", tsumo: "tsumo (win)", ron: "ron (win)" };
function prettyMove(name) {
  if (/^kyuushu/.test(name || "")) return VERBS.kyuushu;
  return String(name || "").split(" ").map((w) => {
    const m = /^([0-9])([mpsz])$/.exec(w);
    if (!m) return VERBS[w] || w;
    const suit = "mpsz".indexOf(m[2]);
    if (m[1] === "0") return tileName([16, 52, 88][suit]); // red five
    return tileName((suit * 9 + Number(m[1]) - 1) * 4 + 1);
  }).join(" ");
}

function tileName(id) {
  const t = id >> 2;
  if (t >= 27) return ["East", "South", "West", "North", "White dragon", "Green dragon", "Red dragon"][t - 27];
  const n = RED.has(id) ? "red 5" : String((t % 9) + 1);
  return n + " " + ["man", "pin", "sou"][Math.floor(t / 9)];
}

// --- api ---------------------------------------------------------------------------

// Every request goes through here: the local server over HTTP, or on the website (#129)
// the Python worker in this tab (site/web.js sets window.PlaygroundWeb).
async function api(path, body) {
  const viaRoom = window.Room && window.Room.route(path, body);  // a room guest: the host answers (#149)
  if (viaRoom) return viaRoom;
  if (window.PlaygroundWeb) return window.PlaygroundWeb.api(path, body);
  const res = await fetch(path.replace(/^\//, ""), body === undefined ? {} : {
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
    if (window.Room) window.Room.changed();  // a room host: every guest gets the news (#149)
  } catch (e) {
    $("#status").textContent = e.message;
  }
}

// the room layer (room.js, #149) drives this page through these
window.Playground = {
  view: () => view,
  show(v) { view = v; render(); },
  async refresh() {
    try { view = await api("/api/state"); render(); } catch (e) { $("#status").textContent = e.message; }
  },
};

// --- rendering ---------------------------------------------------------------------

// a finished hand stays on the table (every hand open) until the next one starts
const tableState = (v) => (v.round_end && v.round_end.state ? v.round_end.state : v.state);
// the round of the hand on the table: a finished hand keeps its own number, though the game
// already counts the next round
const boardRound = (v) => (v.round_end && v.round_end.state && v.round_end.round !== undefined
  ? v.round_end.round : v.round);

// a room guest without a seat yet: an empty table and what to do
function renderWait(v) {
  for (const layer of document.querySelectorAll(".layer")) layer.replaceChildren();
  $("#compass").replaceChildren();
  $("#actions").replaceChildren();
  $("#result").hidden = true;
  $("#odds-panel").hidden = true;
  $("#wall-panel").hidden = true;
  $("#last").replaceChildren();
  $("#history tbody").replaceChildren();
  $("#status").classList.remove("my-turn");
  $("#status").textContent = v.text || "";
  prevView = null;
}

function render() {
  clearTimeout(timer);
  const v = view;
  if (v.mode === "wait") { renderWait(v); return; }
  const s = tableState(v);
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
  renderPlates(s, viewer, v);
  markLatestDiscard(s, viewer, v);
  const myTurn = !replay && waiting.length > 0 && !v.round_end && !willAutoPass(v, legal);
  document.querySelector('.layer[data-pos="0"]').classList.toggle("my-turn", myTurn);
  $("#status").classList.toggle("my-turn", myTurn);
  renderActions(legal, me, s);
  renderSide(v);
  renderResult(v);
  renderOdds();
  requestOdds();
  renderReview();
  applyMarks();
  requestReview();
  soundCues(prevView, v, willAutoPass(v, legal));
  autoPass(v, legal, me);
  renderHints(v, me);
  if (v.mode === "play" && v.over && prevView && !prevView.over) $("#new-game").open = true;
  prevView = v;
  schedule();
}

function renderSeat(layer, s, p, pos, legal, v) {
  layer.replaceChildren();
  const seat = s.seats[p];
  const big = pos === 0;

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

function seatName(v, p) {
  if (v.mode === "play" && v.kinds[p] === "human") return "You";
  if (v.mode === "play" && v.kinds[p] === "guest") return v.names[p];  // room seats (#149)
  return botLabel(v.mode === "replay" ? (v.agents[p] || `Seat ${p}`) : v.names[p]);
}

// Player plates (#112, #113), in each seat's own layer: beside the start of its hand, so
// the side seats' plates turn with them and read from their hand. The riichi stick lies
// between the compass and the pond, parallel to the hand, as most clients draw it.
function renderPlates(s, viewer, v) {
  for (let pos = 0; pos < 4; pos++) {
    const p = (viewer + pos) % 4;
    const seat = s.seats[p];
    const layer = document.querySelector(`.layer[data-pos="${pos}"]`);
    const el = document.createElement("div");
    const turn = s.turn === p && s.phase !== 2 && !v.round_end;
    el.className = "plate" + (turn ? " turn" : "") + (seat.riichi ? " riichi" : "");
    const name = seatName(v, p);
    el.title = `Seat ${p}, ${WINDS[seat.wind]}${seat.wind === "E" ? " (dealer)" : ""}: ${name}`;
    el.innerHTML = `<span class="wind">${KANJI[seat.wind]}</span>` +
      `<span class="who"><span class="name">${escapeHtml(name)}</span>` +
      `<span class="line"><span class="score">${seat.score.toLocaleString()}</span>` +
      (seat.wind === "E" ? '<span class="chip" title="Dealer">dealer</span>' : "") + "</span></span>";
    layer.appendChild(el);
    if (seat.riichi) layer.insertAdjacentHTML("beforeend", '<span class="riichi-stick" title="Riichi"></span>');
  }
}

// The newest discard on the table: outline it, and drop it in when it just arrived (#113).
let latest = null;     // {p, n, fresh}: seat that discarded last and its pond length then
let latestLens = null; // pond lengths at the previous render
function markLatestDiscard(s, viewer, v) {
  const lens = s.seats.map((x) => x.discards.length);
  if (v.mode === "replay") { // the log says exactly who moved last
    const la = v.last_action;
    const stepped = prevView && prevView.mode === "replay" && v.index === prevView.index + 1;
    latest = la && /^(discard|riichi)/.test(la.name) ? { p: la.seat, n: lens[la.seat], fresh: stepped } : null;
  } else if (latestLens) {
    for (let p = 0; p < 4; p++) if (lens[p] === latestLens[p] + 1) latest = { p, n: lens[p], fresh: true };
  }
  if (latest && lens[latest.p] !== latest.n) latest = null; // new round or replay jump
  latestLens = lens;
  if (!latest) return;
  const pos = (latest.p - viewer + 4) % 4;
  const tile = document.querySelector(`.layer[data-pos="${pos}"] .pond`)?.lastElementChild;
  if (tile) {
    tile.classList.add("latest");
    if (latest.fresh) tile.classList.add("fresh");
  }
  latest.fresh = false;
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
    c.appendChild(card);
  }
}

function renderActions(legal, seat, s) {
  const bar = $("#actions");
  bar.replaceChildren();
  const others = legal.filter((a) => a.kind !== "discard");
  if (!others.length) return;
  others.forEach((a, i) => {
    const b = document.createElement("button");
    if (i < 9) b.insertAdjacentHTML("beforeend", `<span class="key" aria-hidden="true">${i + 1}</span>`);
    const label = { tsumo: "Tsumo", ron: "Ron", riichi: "Riichi", pon: "Pon", daiminkan: "Kan",
      kyuushu: "Abort (nine terminals)", pass: "Pass", chi: "Chi", kan: "Kan" }[a.kind] || a.name;
    b.append(label);
    if (a.kind === "tsumo" || a.kind === "ron") b.className = "win";
    if (a.kind === "pass") b.className = "pass";
    for (const id of a.tiles || []) b.appendChild(tileEl(id));
    if (["chi", "pon", "daiminkan", "ron"].includes(a.kind) && s.call_tile >= 0) b.appendChild(tileEl(s.call_tile));
    b.addEventListener("click", () => post("/api/act", { seat, action: a.action }));
    bar.appendChild(b);
  });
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
    $("#replay-info").textContent = v.last_action ? `${seatName(v, v.last_action.seat)}: ${prettyMove(v.last_action.name)}` : "Start of game";
  } else if (v.over) {
    status.textContent = "Game over.";
  } else if (v.round_end) {
    status.textContent = "Round over.";
  } else if (v.waiting.length) {
    status.textContent = v.legal[String(v.waiting[0])].some((a) => a.kind === "discard") ? "Your turn: pick a tile to discard." : "Your call: claim the tile or pass.";
  } else if ((v.others_waiting || []).length) {
    status.textContent = `Waiting for ${v.others_waiting.map((p) => seatName(v, p)).join(" and ")}…`;
  } else {
    status.textContent = v.seed === undefined ? "" : `Seed ${v.seed}`;
  }
  const humans = replay ? [] : v.kinds.filter((k) => k === "human");
  $("#watch-controls").hidden = humans.length > 0 || roomPlayers(v);
  $("#keys-hint").hidden = !humans.length;
  $("#skip-calls").closest(".row").hidden = !humans.length;
  $("#auto").setAttribute("aria-pressed", String(autoplay));
  $("#reveal").checked = !!v.reveal;
  if (!replay && !formDirty && !v.guest) {  // a room guest's view comes before the form exists
    v.kinds.forEach((k, p) => {
      const sel = $(`#seat-${p}`);
      if (sel && sel.value !== k) { seatOptions(sel, k); describeSeat(p); }
    });
    $("#seed").value = v.seed;
  }

  // last moves + bot reasoning
  const last = $("#last");
  last.replaceChildren();
  if (!replay) {
    v.last.forEach((m, p) => {
      if (!m) return;
      const div = document.createElement("div");
      div.className = "move";
      const wind = v.state.seats[p].wind;
      div.innerHTML = `<b>${KANJI[wind]} ${escapeHtml(seatName(v, p))}</b>: ${escapeHtml(prettyMove(m.name))}`;
      const info = m.info;
      if (info && info.candidates) {
        const sh = info.shanten;
        div.insertAdjacentHTML("beforeend", ` <span class="hint">shanten ${sh}${info.defending ? ", folding" : ""}</span>`);
        const ol = document.createElement("ol");
        for (const c of info.candidates.slice(0, 4)) {
          const li = document.createElement("li");
          li.textContent = prettyMove(c.name) + (c.ukeire !== undefined ? `, ${c.ukeire} improving tiles` : "");
          ol.appendChild(li);
        }
        div.appendChild(ol);
      } else if (info && info.kind === "search") {
        const ol = document.createElement("ol");
        for (const c of info.top) {
          const li = document.createElement("li");
          li.textContent = `${prettyMove(c.name)}, ${c.value > 0 ? "+" : ""}${Number(c.value).toFixed(2)}`;
          ol.appendChild(li);
        }
        div.appendChild(ol);
        div.insertAdjacentHTML("beforeend", `<span class="hint">Average ${escapeHtml(info.unit)} over ${info.n} playouts to the end of the hand</span>`);
      } else if (info && (info.kind === "policy" || info.kind === "q")) {
        if (info.kind === "policy" && info.value !== null && info.value !== undefined) {
          div.insertAdjacentHTML("beforeend", ` <span class="hint">value ${info.value > 0 ? "+" : ""}${Number(info.value).toFixed(2)}</span>`);
        }
        const ol = document.createElement("ol");
        for (const c of info.top) {
          const li = document.createElement("li");
          li.textContent = info.kind === "policy" ? `${prettyMove(c.name)}, ${(100 * c.p).toFixed(0)}%` : `${prettyMove(c.name)}, Q ${Number(c.q).toFixed(2)}`;
          ol.appendChild(li);
        }
        div.appendChild(ol);
        if (info.kind === "q") div.insertAdjacentHTML("beforeend", '<span class="hint">Q: Mortal\'s expected result for each move (a score, not a probability)</span>');
      }
      last.appendChild(div);
    });
  }

  // wall
  // the tiles need "Show all hands"; the per-seat favour table is always there
  const wall = v.state.wall;
  $("#wall-panel").hidden = !wall && !v.wall_stats;
  if (wall || v.wall_stats) {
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
    if (wall) {
      line("Next draws", wall.next);
      line("Replacement tiles (kan)", wall.rinshan);
      line("Dora indicators", wall.dora);
      line("Ura dora indicators", wall.ura);
    }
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

// "View table" hides the result card to look at the finished hand; a button brings it back
let tableView = null; // the round_end being looked at without its card

function renderResult(v) {
  const box = $("#result");
  const re = v.round_end;
  if (!re || (v.mode === "replay" && !re.state)) {
    box.hidden = true;
    tableView = null;
    return;
  }
  if (tableView && JSON.stringify(tableView) === JSON.stringify(re.result || re)) {
    box.hidden = true;
    const back = document.createElement("button");
    back.className = "primary";
    back.textContent = "Show result";
    back.addEventListener("click", () => { tableView = null; renderResult(view); });
    $("#actions").replaceChildren(back);
    if (v.mode !== "replay") {
      const next = document.createElement("button");
      next.textContent = v.over ? "Show final scores" : "Next round";
      next.addEventListener("click", () => { tableView = null; post("/api/continue"); });
      $("#actions").appendChild(next);
    }
    return;
  }
  tableView = null;
  box.hidden = false;
  box.replaceChildren();
  const r = re.result || re;
  const card = document.createElement("div");
  card.className = "card";
  const titles = { tsumo: "Tsumo", ron: "Ron", ryuukyoku: "Exhaustive draw", nagashi_mangan: "Nagashi mangan",
    kyuushu: "Aborted: nine terminals", suufon_renda: "Aborted: four winds", suucha_riichi: "Aborted: four riichi",
    suukaikan: "Aborted: four kans", sanchahou: "Aborted: triple ron" };
  const st = re.state;
  const winners = r.winners || [];
  const nameOf = (p) => seatName(v, p);
  const h2 = document.createElement("h2");
  if ((r.kind === "ron" || r.kind === "tsumo") && winners.length) {
    const who = winners.map(nameOf).join(" and ");
    const verb = winners.length > 1 || who === "You" ? "win" : "wins";
    const from = r.loser >= 0 ? ` from ${nameOf(r.loser)}` : "";
    h2.textContent = r.kind === "ron" ? `${who} ${verb} by ron${from}` : `${who} ${verb} by tsumo`;
  } else {
    h2.textContent = titles[r.kind] || r.kind;
  }
  card.appendChild(h2);
  (r.hands || []).forEach((h, i) => {
    const p = document.createElement("p");
    p.className = "yaku";
    const c = h.cost || {};
    const sticks = c.kyoutaku_bonus ? ` (incl. ${c.kyoutaku_bonus.toLocaleString()} from riichi sticks)` : "";
    const pts = c.total ? `, ${c.total.toLocaleString()} points${sticks}` : "";
    const lead = winners.length > 1 ? `${nameOf(winners[i])}: ` : "";
    p.textContent = `${lead}${h.han} han ${h.fu} fu${h.yaku_level ? " (" + h.yaku_level + ")" : ""}${pts}: ${h.yaku.join(", ")}`;
    card.appendChild(p);
  });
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
    who.textContent = `${KANJI[st.seats[p].wind]} ${nameOf(p)}` + (tags.length ? ` (${tags.join(", ")})` : "");
    const delta = document.createElement("span");
    const d = r.deltas[p];
    delta.className = "delta " + (d > 0 ? "plus" : d < 0 ? "minus" : "");
    // the state already includes the deltas, and a riichi deposit made this round
    const after = st.seats[p].score;
    const before = after - d + (st.seats[p].riichi ? 1000 : 0);
    delta.innerHTML = `<span class="d">${d > 0 ? "+" : ""}${d.toLocaleString()}</span>` +
      `<span class="hint">${before.toLocaleString()} → ${after.toLocaleString()}</span>`;
    const tiles = document.createElement("span");
    tiles.className = "tiles";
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
  const indicators = (label, ids) => {
    const p = document.createElement("div");
    p.className = "indicators";
    p.append(label);
    ids.forEach((id) => p.appendChild(tileEl(id)));
    card.appendChild(p);
  };
  if (st.dora && st.dora.length) indicators("Dora indicators", st.dora);
  if (re.result && re.result.ura && re.result.ura.length && (r.hands || []).some((h) => h.yaku.some((y) => /Riichi/.test(y)))) {
    indicators("Ura dora indicators", re.result.ura);
  }
  if (v.mode !== "replay") {
    const btn = document.createElement("button");
    btn.className = "primary";
    btn.textContent = v.over ? "Show final scores" : "Next round";
    btn.addEventListener("click", () => post("/api/continue"));
    card.appendChild(btn);
    setTimeout(() => btn.focus(), 0);
    // a shared table (#149): the next round starts once every seated person is ready
    const others = (v.continue_waiting || []).filter((p) => v.kinds[p] !== "human");
    if (others.length) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = `Next round starts when everyone is ready. Waiting for ${others.map((q) => seatName(v, q)).join(", ")}.`;
      card.appendChild(p);
    }
  }
  if (re.state) {
    const look = document.createElement("button");
    look.className = "secondary";
    look.textContent = "View table";
    look.title = "Hide this card to look at the finished hand on the table";
    look.addEventListener("click", () => {
      tableView = re.result || re;
      renderResult(view);
    });
    card.appendChild(look);
  }
  box.appendChild(card);
}

// --- win odds --------------------------------------------------------------------

const pct = (x) => `${Math.round(x * 100)}%`;

function currentOddsKey(v) {
  if (!v || v.over) return null;
  // wall_stats comes and goes with the odds at a shared table (#149): a switch asks again
  return v.mode === "replay" ? `r${v.index}` : `p${v.seed}:${v.n_actions}:${v.reveal}:${!!v.wall_stats}`;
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
  renderCompass(tableState(view), view.mode === "replay" ? 0 : view.viewer);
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
    // only what fits: the full label on wide segments, the number on middling ones
    if (part.x >= 0.22) seg.textContent = `${part.text} ${pct(part.x)}`;
    else if (part.x >= 0.13) seg.textContent = pct(part.x);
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

// --- move review: ? mistake, ?? blunder, !! brilliant ---------------------------------
const MARK_GLYPH = { blunder: "??", mistake: "?", brilliant: "!!" };
const MARK_NAME = { blunder: "Blunder", mistake: "Mistake", brilliant: "Brilliant" };
const judgeOn = {
  play: localStorage.getItem("mjp.judge.play") === "1",  // off by default while playing
  replay: localStorage.getItem("mjp.judge.replay") !== "0",  // on by default in replays
};
let review = null;  // the last /api/review answer
let reviewSeat = 0;  // the seat reviewed in replays
let reviewBusy = false;
let reviewAt = 0;
let reviewTimer = null;

const judging = (v) => !!v && (v.mode === "replay" ? judgeOn.replay : judgeOn.play);
const reviewedSeat = (v) => (v.mode === "replay" ? reviewSeat : v.viewer);

async function requestReview(force = false) {
  const v = view;
  clearTimeout(reviewTimer);
  if (!judging(v)) return;
  if (reviewBusy || (!force && Date.now() - reviewAt < 1500)) {
    reviewTimer = setTimeout(() => requestReview(true), 1500);
    return;
  }
  reviewBusy = true;
  reviewAt = Date.now();
  try {
    review = await api(`/api/review?seat=${reviewedSeat(v)}`);
  } catch (e) {
    review = { error: e.message };
  }
  reviewBusy = false;
  renderReview();
  applyMarks();
  if (review && (review.running || review.error === undefined && view !== v)) {
    reviewTimer = setTimeout(() => requestReview(true), 1500);
  }
}

// marks for the move on screen and earlier ones only (a replay never shows the future)
function visibleMarks(v) {
  if (!review || !review.marks || review.seat !== reviewedSeat(v)) return [];
  return review.marks.filter((m) => v.mode !== "replay" || m.index < v.index);
}

function applyMarks() {
  const v = view;
  for (const b of document.querySelectorAll(".mv-badge")) b.remove();
  if (!judging(v)) return;
  const viewer = v.mode === "replay" ? 0 : v.viewer;
  const seat = reviewedSeat(v);
  const layer = document.querySelector(`.layer[data-pos="${(seat - viewer + 4) % 4}"]`);
  if (!layer) return;
  for (const m of visibleMarks(v)) {
    if (m.round !== boardRound(v)) continue;
    let el = null;
    if (m.kind === "discard" || m.kind === "riichi") el = layer.querySelectorAll(".pond .tile")[m.slot];
    else if (m.kind === "call") el = layer.querySelectorAll(".meld")[m.slot];
    if (!el) continue;
    const b = document.createElement("span");
    b.className = `mv-badge mv-${m.label}`;
    b.textContent = MARK_GLYPH[m.label];
    b.title = markText(m);
    el.appendChild(b);
  }
}

function markText(m) {
  let t = `${MARK_NAME[m.label]}: ${prettyMove(m.name)}`;
  if (m.reason) return `${t} (${m.reason})`;
  if (m.label === "brilliant") t += ` (gains ${m.cost.toFixed(2)} places on the network's choice)`;
  else t += ` (−${m.cost.toFixed(2)} places)`;
  if (m.better_name) t += `; better ${prettyMove(m.better_name)}`;
  return t;
}

function changeLine(m) {
  if (m.reason || m.better === null || m.better === undefined) return "";
  const a = m.values[m.action] || {}, b = m.values[m.better] || {};
  const parts = [`expected place ${a.rank.toFixed(2)} → ${b.rank.toFixed(2)}`];
  if (a.win !== null && b.win !== null && a.win !== undefined) parts.push(`win ${pct(a.win)} → ${pct(b.win)}`);
  if (a.deal_in !== null && b.deal_in !== null && a.deal_in !== undefined) parts.push(`deal-in ${pct(a.deal_in)} → ${pct(b.deal_in)}`);
  return parts.join(" · ");
}

function renderReview() {
  const v = view;
  const panel = $("#review-panel");
  panel.hidden = !v || !v.state;
  if (panel.hidden) return;
  const on = judging(v);
  $("#judge").checked = on;
  const seatBox = document.querySelector(".review-seat-box");
  seatBox.hidden = !(on && v.mode === "replay");
  const sel = $("#review-seat");
  if (!seatBox.hidden && sel.options.length !== 4) {
    sel.replaceChildren(...[0, 1, 2, 3].map((p) => new Option(seatName(v, p), String(p))));
  }
  sel.value = String(reviewSeat);
  const status = $("#review-status");
  const current = $("#review-current");
  const list = $("#review-list");
  current.replaceChildren();
  list.replaceChildren();
  if (!on) { status.textContent = ""; return; }
  if (!review) { status.textContent = "Reviewing…"; return; }
  if (review.error) { status.textContent = review.error; return; }
  const marks = visibleMarks(v);
  status.textContent = review.running
    ? `Reviewing… ${review.done} of ${review.total} moves checked in depth`
    : marks.length ? "" : "No clear mistakes or brilliant moves so far.";
  const now = v.mode === "replay" ? marks.find((m) => m.index === v.index - 1) : marks[marks.length - 1];
  if (now) {
    const p = document.createElement("p");
    p.className = `mv-line mv-${now.label}`;
    p.textContent = markText(now);
    const c = changeLine(now);
    if (c) {
      const small = document.createElement("span");
      small.className = "hint";
      small.textContent = c;
      p.append(document.createElement("br"), small);
    }
    current.appendChild(p);
  }
  for (const m of marks) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = `mv-item mv-${m.label}`;
    b.textContent = `${MARK_GLYPH[m.label]} Hand ${m.round + 1}, move ${m.index + 1}: ${prettyMove(m.name)}`;
    b.title = markText(m);
    if (v.mode === "replay") b.addEventListener("click", () => post("/api/replay/seek", { index: m.index + 1 }));
    else b.disabled = true;
    li.appendChild(b);
    list.appendChild(li);
  }
}

// --- sounds (#70) ------------------------------------------------------------------

function actionSound(name) {
  const w = (name || "").split(" ")[0];
  if (w === "discard") return "discard";
  if (w === "riichi") return "riichi";
  if (["chi", "pon", "kan", "daiminkan"].includes(w)) return "call";
  return null;
}

// Pick sounds by comparing successive views; jumps (replay seeks, new games) stay silent.
function soundCues(prev, v, quietTurn = false) {
  if (!prev || prev === v || prev.mode !== v.mode || prev.seed !== v.seed) return;
  const fast = v.mode === "play" && Number($("#speed").max) - Number($("#speed").value) < 150;
  let step;
  let name = null;
  let end = null;
  if (v.mode === "replay") {
    step = v.index === prev.index + 1;
    name = v.last_action && v.last_action.name;
    end = v.round_end && v.round_end.kind;
  } else {
    step = v.n_actions === prev.n_actions + 1;
    for (let p = 0; p < 4; p++) {
      if (JSON.stringify(v.last[p]) !== JSON.stringify(prev.last[p])) name = v.last[p] && v.last[p].name;
    }
    end = v.round_end && v.round_end.result.kind;
    if (!prev.waiting.length && v.waiting.length && !v.round_end && !quietTurn) Sound.play("yourTurn");
  }
  if (!step) return;
  if (end && !(prev.round_end)) Sound.play(end === "tsumo" || end === "ron" ? "win" : "roundEnd");
  else {
    const snd = actionSound(name);
    if (snd) Sound.play(snd, fast);
  }
}

// --- discard hints (#119) ------------------------------------------------------------

let showHints = localStorage.getItem("mjp.hints") === "1";

// --- tile size: a per-browser setting (players found the tiles small) -----------------
let tileSize = localStorage.getItem("mjp.tiles") || "normal";
function applyTileSize() {
  if (tileSize === "normal") delete document.documentElement.dataset.tiles;
  else document.documentElement.dataset.tiles = tileSize;
}
applyTileSize();
const typeName = (t) => tileName(t * 4 + 1);

const SHANTEN_TEXT = (n) => (n === 0 ? "tenpai" : `${n} away from tenpai`);

function tileRun(tiles) {
  if (tiles.length > 6) return `${tiles.length} kinds of tile`; // early hands: a count reads better
  const frag = document.createDocumentFragment();
  for (const w of tiles) {
    const span = document.createElement("span");
    span.className = "wait";
    span.append(tileEl(w.tile * 4 + 1), `×${w.left}`);
    frag.append(span);
  }
  return frag;
}

function renderHints(v, me) {
  const box = $("#hints");
  let hints = showHints && v.mode === "play" && v.hints ? v.hints[String(me)] : null;
  if (hints) {
    const legalTypes = new Set((v.legal[String(me)] || []).filter((a) => a.kind === "discard").map((a) => a.tile >> 2));
    hints = hints.filter((h) => legalTypes.has(h.tile)); // e.g. kuikae or riichi forbid some cuts
  }
  box.hidden = !hints || !hints.length;
  box.replaceChildren();
  if (box.hidden) return;
  // hints arrive best first: the cuts that keep the lowest shanten get a badge with their count
  const best = hints[0].shanten;
  const top = hints.filter((h) => h.shanten === best);
  const most = top[0].left;
  const byType = new Map(top.map((h) => [h.tile, h]));
  for (const el of document.querySelectorAll('.layer[data-pos="0"] button.tile.legal')) {
    const h = byType.get(Number(el.dataset.t));
    if (!h) continue;
    el.classList.add("hint-cut");
    const badge = Object.assign(document.createElement("span"), { className: "hint-badge" + (h.left === most ? " best" : ""), textContent: h.left });
    el.appendChild(badge);
    const what = best === 0 ? `tenpai, waits on ${h.waits.map((w) => typeName(w.tile)).join(", ")}` : `${SHANTEN_TEXT(best)}, ${h.waits.length} kinds of tile improve it`;
    el.title += ` — cut: ${what}, ${h.left} left` + (h.furiten ? " (furiten)" : "");
  }
  const head = document.createElement("p");
  head.className = "hint";
  head.innerHTML = best === 0
    ? "<b>Tenpai cuts</b>: waits, with copies still unseen"
    : `<b>Best cuts</b>: ${SHANTEN_TEXT(best)}; tiles that would improve the hand, with copies still unseen`;
  const ul = document.createElement("ul");
  for (const h of top.slice(0, 3)) {
    const li = document.createElement("li");
    li.append("Cut ", tileEl(h.tile * 4 + 1), " → ", tileRun(h.waits));
    li.insertAdjacentHTML("beforeend", ` <b>${h.left} left</b>` + (h.furiten ? ' <span class="furiten">furiten</span>' : ""));
    ul.appendChild(li);
  }
  box.append(head, ul);
  if (top.length > 3) box.append(Object.assign(document.createElement("p"), { className: "hint", textContent: `${top.length - 3} more ${top.length === 4 ? "cut keeps" : "cuts keep"} the hand ${SHANTEN_TEXT(best)}: see the numbers on your tiles.` }));
}

// --- skip calls and keyboard (#118) ------------------------------------------------

let skipCalls = localStorage.getItem("mjp.skipCalls") === "1";
const CALLS = new Set(["chi", "pon", "daiminkan"]);

let autoPassed = null; // the view already auto-passed (render can run twice on one view)
function willAutoPass(v, legal) {
  if (!skipCalls || v.mode !== "play" || v.round_end || !legal.length) return false;
  return legal.some((a) => a.kind === "pass") && legal.every((a) => a.kind === "pass" || CALLS.has(a.kind));
}

function autoPass(v, legal, seat) {
  if (!willAutoPass(v, legal) || autoPassed === v) return;
  autoPassed = v;
  const pass = legal.find((a) => a.kind === "pass");
  setTimeout(() => { if (view === v) post("/api/act", { seat, action: pass.action }); }, 0);
}

// keys belong to the table unless you're typing or choosing from a list; a checkbox or
// the speed slider you clicked last must not swallow the arrows (#121)
function typingIn(el) {
  if (el.tagName === "SELECT" || el.tagName === "TEXTAREA" || el.isContentEditable) return true;
  return el.tagName === "INPUT" && !["checkbox", "radio", "range", "button", "file"].includes(el.type);
}

function onKey(e) {
  if (!view || view.mode !== "play" || !$("#results-view").hidden || !$("#analyze-view").hidden) return;
  if (e.ctrlKey || e.metaKey || e.altKey || typingIn(e.target)) return;
  const tiles = [...document.querySelectorAll('.layer[data-pos="0"] button.tile.legal')];
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    if (!tiles.length) return;
    e.preventDefault();
    const i = tiles.indexOf(document.activeElement);
    const step = e.key === "ArrowRight" ? 1 : -1;
    const next = i < 0 ? (step > 0 ? 0 : tiles.length - 1) : (i + step + tiles.length) % tiles.length;
    tiles[next].focus();
    return;
  }
  const buttons = [...document.querySelectorAll("#actions button")];
  if (/^[1-9]$/.test(e.key) && buttons[Number(e.key) - 1]) {
    e.preventDefault();
    buttons[Number(e.key) - 1].click();
  } else if (e.key === "Escape") {
    const pass = buttons.find((b) => b.classList.contains("pass"));
    if (pass) { e.preventDefault(); pass.click(); }
  }
}

// --- bot pacing --------------------------------------------------------------------

// a room with someone sitting in a guest seat (#149)
const roomPlayers = (v) => !!(v.room && Object.keys(v.room.guests).length);

function schedule() {
  const v = view;
  if (v.guest) return;  // the host's page steps the bots
  if (v.mode !== "play" || v.over || v.round_end || !v.bots_pending) return;
  const humans = v.kinds.includes("human") || roomPlayers(v);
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

function escapeHtml(x) {
  return String(x).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

function seatOptions(sel, current) {
  sel.replaceChildren(new Option("You", "human"), new Option("Guest (a friend in your room)", "guest"));
  const groups = new Map();
  for (const b of BOTS) {
    if (!groups.has(b.band)) groups.set(b.band, []);  // skill bands, strongest first
    groups.get(b.band).push(b);
  }
  for (const [g, list] of groups) {
    const og = document.createElement("optgroup");
    og.label = g;
    for (const b of list) {
      let text = b.elo != null ? `${b.label} · ${b.elo}` : b.label;
      if (b.note) text += ` (${b.note})`;
      const o = new Option(text, b.name);
      o.title = b.available ? b.desc : b.reason;
      o.disabled = !b.available;
      og.appendChild(o);
    }
    sel.appendChild(og);
  }
  if (current && ![...sel.options].some((o) => o.value === current)) sel.add(new Option(current, current));
  sel.value = current;
}

function describeSeat(p) {
  const sel = $(`#seat-${p}`);
  const kind = sel.value;
  sel.title = sel.selectedOptions[0] ? sel.selectedOptions[0].textContent : ""; // full name when cut
  const box = $(`#seat-desc-${p}`);
  const b = BOT_BY_NAME[kind];
  box.hidden = kind === "human" || kind === "guest" || !b;
  if (box.hidden) return;
  box.querySelector("summary").textContent = `How ${b.label} plays`;
  box.querySelector("div").innerHTML = `<p><b>${escapeHtml(b.desc)}</b></p>` +
    (b.long || "").split("\n\n").map((para) => `<p>${escapeHtml(para)}</p>`).join("");
}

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
    seatOptions(sel, defaults[p]);
    sel.addEventListener("change", () => { formDirty = true; describeSeat(p); });
    row.appendChild(sel);
    seats.appendChild(row);
    const d = document.createElement("details");
    d.id = `seat-desc-${p}`;
    d.className = "seat-desc";
    d.innerHTML = "<summary></summary><div></div>";
    seats.appendChild(d);
    describeSeat(p);
  }
  const hands = $("#scenario-hands");
  for (let p = 0; p < 4; p++) {
    hands.insertAdjacentHTML("beforeend", `<label>Seat ${p} hand <input id="sc-${p}" placeholder="up to 13 tiles"></label>`);
  }
  Scenario.attach();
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
  $("#new-game").open = false; // keep the table and Last moves in view during play (#116)
  post("/api/new", cfg);
}

function showView(name) {
  for (const b of document.querySelectorAll("#tabs button")) b.setAttribute("aria-pressed", String(b.dataset.view === name));
  $("#results-view").hidden = name !== "results";
  $("#analyze-view").hidden = name !== "analyze";
  if (name === "results") Results.show();
  if (name === "analyze") Analyze.show();
  localStorage.setItem("mjp.view", name);
  history.replaceState(null, "", name === "play" ? "#" : "#" + name);
}

async function init() {
  try {
    BOTS = (await api("/api/bots")).bots;
  } catch (_e) {
    BOTS = [];
  }
  for (const b of BOTS) BOT_BY_NAME[b.name] = b;
  buildForm();
  for (const b of document.querySelectorAll("#tabs button")) b.addEventListener("click", () => showView(b.dataset.view));
  const saved = location.hash.slice(1) || localStorage.getItem("mjp.view");
  if (saved === "results" || saved === "analyze") showView(saved);
  $("#start").addEventListener("click", newGame);
  $("#random-seed").addEventListener("click", () => { formDirty = true; $("#seed").value = Math.floor(Math.random() * 1e9); });
  $("#seed").addEventListener("input", () => { formDirty = true; });
  $("#reveal").addEventListener("change", (e) => post("/api/reveal", { reveal: e.target.checked }));
  $("#step").addEventListener("click", () => { autoplay = false; stepBot(); });
  $("#auto").addEventListener("click", () => { autoplay = !autoplay; render(); });
  $("#speed").addEventListener("change", () => render());
  const speedLabel = () => {
    const ms = Number($("#speed").max) - Number($("#speed").value);
    $("#speed-ms").textContent = ms ? `${ms} ms/move` : "instant";
  };
  $("#speed").addEventListener("input", speedLabel);
  speedLabel();
  $("#mute").checked = Sound.muted;
  $("#volume").value = Sound.volume;
  $("#mute").addEventListener("change", (e) => Sound.setMuted(e.target.checked));
  $("#volume").addEventListener("input", (e) => Sound.setVolume(e.target.value));
  $("#download").addEventListener("click", async () => {
    const fmt = $("#log-format").value;
    try {
      const log = await api(`/api/log?format=${fmt}`);
      const seed = view && view.seed !== undefined ? view.seed : "game";
      let body = JSON.stringify(log);
      let name = fmt === "tenhou6" ? `mahjong-seed${seed}.tenhou6.json` : `mahjong-seed${seed}.json`;
      let type = "application/json";
      if (fmt === "mjai") {
        body = log.map((e) => JSON.stringify(e)).join("\n") + "\n";
        name = `mahjong-seed${seed}.mjson`;
        type = "application/x-ndjson";
      }
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([body], { type }));
      a.download = name;
      a.click();
    } catch (err) {
      $("#status").textContent = "Could not export the log: " + err.message;
    }
  });
  $("#load").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const text = await f.text();
    let payload;
    if (text.trimStart().startsWith("<")) {
      payload = { mjlog: text };  // Tenhou mjlog XML
    } else {
      try {
        payload = JSON.parse(text);
      } catch (_err) {
        payload = { mjai: text };  // JSON lines: an mjai log
      }
    }
    try {
      view = await api("/api/replay/load", payload);
      render();
    } catch (err) {
      $("#status").textContent = "Could not open that file (expects a playground log, tenhou.net/6 JSON, Tenhou mjlog XML or an mjai log): " + err.message;
    }
    e.target.value = "";
  });
  $("#load-link").addEventListener("click", async () => {
    const text = prompt("A Tenhou or Riichi City game link or ID:");
    if (!text) return;
    $("#status").textContent = "Fetching the game…";
    try {
      view = await api("/api/replay/load", { text });
      $("#status").textContent = "";
      render();
    } catch (err) {
      $("#status").textContent = "Could not open that game: " + err.message;
    }
  });
  $("#replay-pos").addEventListener("input", (e) => post("/api/replay/seek", { index: Number(e.target.value) }));
  $("#replay-prev").addEventListener("click", () => post("/api/replay/seek", { index: view.index - 1 }));
  $("#replay-next").addEventListener("click", () => post("/api/replay/seek", { index: view.index + 1 }));
  $("#replay-close").addEventListener("click", () => post("/api/replay/close"));
  $("#show-hints").checked = showHints;
  $("#show-hints").addEventListener("change", (e) => {
    showHints = e.target.checked;
    localStorage.setItem("mjp.hints", showHints ? "1" : "0");
    if (view) render();
  });
  $("#tile-size").value = tileSize;
  $("#tile-size").addEventListener("change", (e) => {
    tileSize = e.target.value;
    localStorage.setItem("mjp.tiles", tileSize);
    applyTileSize();
  });
  $("#skip-calls").checked = skipCalls;
  $("#skip-calls").addEventListener("change", (e) => {
    skipCalls = e.target.checked;
    localStorage.setItem("mjp.skipCalls", skipCalls ? "1" : "0");
    if (view) render();
  });
  $("#judge").addEventListener("change", (e) => {
    const mode = view && view.mode === "replay" ? "replay" : "play";
    judgeOn[mode] = e.target.checked;
    localStorage.setItem(`mjp.judge.${mode}`, e.target.checked ? "1" : "0");
    review = null;
    if (view) { renderReview(); applyMarks(); requestReview(true); }
  });
  $("#review-seat").addEventListener("change", (e) => {
    reviewSeat = Number(e.target.value);
    review = null;
    renderReview();
    applyMarks();
    requestReview(true);
  });
  document.addEventListener("keydown", onKey);
  document.addEventListener("keydown", (e) => {
    if (view && view.mode === "replay" && !["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) && $("#analyze-view").hidden && $("#results-view").hidden) {
      if (e.key === "ArrowRight") post("/api/replay/seek", { index: view.index + 1 });
      if (e.key === "ArrowLeft") post("/api/replay/seek", { index: view.index - 1 });
    }
  });
  api("/api/state").then((v) => { view = v; render(); });
}

init();
