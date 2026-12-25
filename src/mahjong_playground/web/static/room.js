"use strict";

// Multiplayer rooms (#149): several people at one table, peer to peer.
//
// The host's page runs the game, as always (the local server or the website's game
// worker); guests open a #room=<id> link and their page sends its requests to the host
// over a WebRTC data channel (PeerJS) instead of to its own Python. The host fills in the
// guest's seat from the connection, so a guest can only see and act for their own seat;
// what a guest may see is decided in Python (web/api.py /api/guest/*, Session.guest_view).
//
// Messages (JSON), guest -> host:
//   {t: "hello", v, commit, name, token}   first message; token gives a seat back
//   {t: "take", seat, name} / {t: "leave"}  sit in an open guest seat / stand up
//   {t: "req", id, path, body}              a GUI request (api(path, body))
//   {t: "bye"}                              the guest's page is closing
// both ways: {t: "ping"} every few seconds. A data channel doesn't always report that the
// other side went away, so silence for STALE_MS counts as a dropped connection.
// host -> guest:
//   {t: "welcome", seat, token} | {t: "refused", why}
//   {t: "lobby", seats: [{seat, wind, name, live, benched}], seat, token}  token: gives the seat back
//   {t: "view", view}                       after every change
//   {t: "res", id, ok, body | error}
// Keep messages small: a data channel drops a message that is too big without an error
// (the full bot list, ~150 KB, never arrived), so guests get the slim one and the host
// answers anything over MAX_MSG with an error instead.
// In Node (site/room.test.mjs) this file exports its pure parts instead of starting.

const RoomCore = (() => {
  const PROTO = 1;
  const PEERJS = "https://cdn.jsdelivr.net/npm/peerjs@1.5.4/dist/peerjs.min.js";
  const SITE = "https://nielsendias.github.io/mahjong-playground/";
  const CONNECT_MS = 20000;
  const PING_MS = 4000;
  const STALE_MS = 15000;
  const REQUEST_MS = 30000;
  const MAX_MSG = 60000;  // characters of JSON
  const WINDS = ["East", "South", "West", "North"];
  // GUI routes a guest's page sends to the host; the rest of its routes (Results, Analyze)
  // stay on the guest's own page, except the host-only ones below
  const TO_HOST = new Set(["/api/state", "/api/act", "/api/continue", "/api/log", "/api/odds", "/api/bots", "/api/review"]);
  const HOST_ONLY = /^\/api\/(step|new|reveal|replay\/|review_jobs|odds_position|room\/|guest\/)/;
  const NOT_FOR_GUESTS = "Only the host can do that.";

  const waitView = (text) => ({ mode: "wait", guest: true, text });
  const cleanName = (x) => String(x || "").replace(/\s+/g, " ").trim().slice(0, 24) || "Guest";
  const newToken = () => Array.from({ length: 4 }, () => Math.random().toString(36).slice(2, 8)).join("");

  function splitPath(full) {
    const i = full.indexOf("?");
    const query = {};
    if (i >= 0) for (const [k, v] of new URLSearchParams(full.slice(i + 1))) query[k] = v;
    return { path: i < 0 ? full : full.slice(0, i), query };
  }

  // A guest's request as the host's own api() call ({path, body}; body undefined = GET),
  // with the guest's seat filled in; null if guests may not make it. slim: send only the
  // bots' names and labels (a guest's page only shows them).
  function guestRequest(seat, full, body) {
    const { path, query } = splitPath(full);
    if (path === "/api/bots") return { path, slim: true };
    if (seat === null || seat === undefined) return null;
    if (path === "/api/state") return { path: "/api/guest/state", body: { seat } };
    if (path === "/api/act") return { path: "/api/guest/act", body: { seat, action: Number(body && body.action) } };
    if (path === "/api/continue") return { path: "/api/guest/continue", body: { seat } };
    if (path === "/api/log") return { path: "/api/guest/log", body: { seat, format: query.format || "playground" } };
    if (path === "/api/odds") return { path: `/api/odds?viewer=${seat}` };
    if (path === "/api/review") return { path: `/api/review?seat=${seat}` };  // own moves only
    return null;
  }

  // Version check of a guest's hello: null if fine, else the reason shown to the guest.
  // The commit is compared only when both pages are website builds that know it (a host on
  // the local app runs whatever version it was installed at).
  const slimBots = (body) => ({ bots: ((body && body.bots) || []).map((b) => ({ name: b.name, label: b.label, group: b.group })) });

  // A message as sent: too big for a data channel, an answer becomes an error (null: drop it).
  function fit(m) {
    if (JSON.stringify(m).length <= MAX_MSG) return m;
    return m.t === "res" ? { t: "res", id: m.id, ok: false, error: "That answer is too big to send over the room connection." } : null;
  }

  function versionProblem(hello, commit) {
    if (!hello || hello.v !== PROTO || (commit && hello.commit && hello.commit !== commit)) {
      return "The host runs a different version of the playground. Reload this page; "
        + "if that doesn't help, the host needs to reload or update theirs.";
    }
    return null;
  }

  // The host's side. api(path, body) is the GUI's api(); getView() the host's current view;
  // refresh() re-renders the host's page after a guest's move.
  function createHost({ api, getView, refresh, commit = null, clock = Date.now }) {
    const guests = new Map();  // connection id -> {send, name, seat, token}
    const tokens = new Map();  // token -> seat
    let pending = null;
    let again = false;

    const guestSeats = (v) => (v && v.mode === "play" ? v.kinds.map((k, p) => (k === "guest" ? p : -1)).filter((p) => p >= 0) : []);
    const holder = (seat) => [...guests.values()].find((g) => g.seat === seat);

    function lobby() {
      const v = getView();
      const room = (v && v.room) || { guests: {}, benched: [] };
      return guestSeats(v).map((p) => ({
        seat: p,
        wind: v.state ? v.state.seats[p].wind : WINDS[p][0],
        name: room.guests[String(p)] || null,
        live: !!holder(p),
        benched: room.benched.includes(p),
      }));
    }

    async function broadcast() {
      const v = getView();
      const open = new Set(guestSeats(v));
      const room = (v && v.room) || { guests: {} };
      const seats = lobby();
      for (const g of guests.values()) {
        // a new game without this guest seat, or the host removed them: they stand up
        // (a replay on the host's page keeps everyone seated: the game is still there)
        const playing = v && v.mode === "play";
        if (playing && g.seat !== null && (!open.has(g.seat) || !room.guests[String(g.seat)])) g.seat = null;
        g.send({ t: "lobby", seats, seat: g.seat, token: g.seat === null ? null : g.token });
        let view;
        if (g.seat === null) {
          view = waitView(seats.some((s) => !s.live)
            ? "Pick a seat in the Room panel to join the game."
            : "No open seat yet: the host chooses Guest for a seat in New game and starts a game.");
        } else {
          try {
            view = await api("/api/guest/state", { seat: g.seat });
          } catch (e) {
            view = waitView(e.message);
          }
        }
        g.send({ t: "view", view });
      }
    }

    // after any change: send every guest their view (runs one at a time, coalesced)
    function changed() {
      if (pending) { again = true; return pending; }
      pending = (async () => {
        do { again = false; await broadcast(); } while (again);
      })().finally(() => { pending = null; });
      return pending;
    }

    async function seat(g, p, name) {
      await api("/api/room/seat", { seat: p, name });
      for (const [t, q] of tokens) if (q === p) tokens.delete(t);
      g.seat = p;
      g.token = newToken();
      tokens.set(g.token, p);
    }

    async function handle(id, m) {
      const g = guests.get(id);
      if (!g || !m || typeof m !== "object") return;
      g.seen = clock();
      if (m.t === "ping") return;
      if (m.t === "bye") { await drop(id); return; }
      if (m.t === "hello") {
        const why = versionProblem(m, commit);
        if (why) { g.send({ t: "refused", why }); return; }
        g.name = cleanName(m.name);
        g.hello = true;
        const p = tokens.get(m.token);
        if (p !== undefined && guestSeats(getView()).includes(p) && !holder(p)) {
          await seat(g, p, g.name);
          await api("/api/room/bench", { seat: p, bench: false });
          await refresh();
        }
        g.send({ t: "welcome", seat: g.seat, token: g.token });
      } else if (!g.hello) {
        return;
      } else if (m.t === "take") {
        const p = Number(m.seat);
        if (m.name) g.name = cleanName(m.name);
        if (g.seat === p || !guestSeats(getView()).includes(p) || holder(p)) return;
        if (g.seat !== null) await api("/api/room/seat", { seat: g.seat, name: null });
        g.seat = null;
        await seat(g, p, g.name);
        await api("/api/room/bench", { seat: p, bench: false });
        await refresh();
      } else if (m.t === "leave") {
        if (g.seat === null) return;
        await api("/api/room/seat", { seat: g.seat, name: null });
        for (const [t, q] of tokens) if (q === g.seat) tokens.delete(t);
        g.seat = null;
        await refresh();
      } else if (m.t === "req") {
        const r = guestRequest(g.seat, String(m.path || ""), m.body);
        if (!r) {
          if (splitPath(String(m.path || "")).path === "/api/state") {
            g.send({ t: "res", id: m.id, ok: true, body: waitView("Pick a seat in the Room panel to join the game.") });
          } else {
            g.send({ t: "res", id: m.id, ok: false, error: g.seat === null ? "Take a seat first." : NOT_FOR_GUESTS });
          }
          return;
        }
        try {
          let body = await api(r.path, r.body);
          if (r.slim) body = slimBots(body);
          g.send({ t: "res", id: m.id, ok: true, body });
        } catch (e) {
          g.send({ t: "res", id: m.id, ok: false, error: e.message });
        }
        if (r.path === "/api/guest/act" || r.path === "/api/guest/continue") await refresh();
        else return;
      } else {
        return;
      }
      await changed();
    }

    // a guest's connection dropped: the heuristic plays their seat until they come back
    async function drop(id) {
      const g = guests.get(id);
      if (!g) return;
      guests.delete(id);
      if (g.seat !== null) {
        try { await api("/api/room/bench", { seat: g.seat, bench: true }); } catch (_e) { /* seat gone */ }
        await refresh();
      }
      await changed();
    }

    return {
      // a guest connected: send(msg) reaches them
      open(id, send) {
        const safe = (m) => { const x = fit(m); if (x) send(x); };
        guests.set(id, { send: safe, name: "Guest", seat: null, token: null, hello: false, seen: clock() });
      },
      async data(id, m) {
        try {
          await handle(id, m);
        } catch (e) {
          const g = guests.get(id);
          if (g && m && m.t === "req") g.send({ t: "res", id: m.id, ok: false, error: e.message });
        }
      },
      close: drop,
      // every PING_MS: ping each guest, drop the ones silent for STALE_MS; true if any went
      async heartbeat(now = clock()) {
        const stale = [...guests].filter(([, g]) => now - g.seen > STALE_MS).map(([id]) => id);
        for (const g of guests.values()) g.send({ t: "ping" });
        for (const id of stale) await drop(id);
        return stale.length > 0;
      },
      async bench(p, on) { await api("/api/room/bench", { seat: p, bench: on }); await refresh(); await changed(); },
      async remove(p) {
        await api("/api/room/seat", { seat: p, name: null });
        for (const [t, q] of tokens) if (q === p) tokens.delete(t);
        const g = holder(p);
        if (g) g.seat = null;
        await refresh();
        await changed();
      },
      changed,
      lobby,
      count: () => guests.size,
    };
  }

  // The guest's side. send(msg) reaches the host; onView(view), onLobby({seats, seat}),
  // onStatus(text, fatal) update the page.
  function createGuest({ send, onView, onLobby, onStatus, onWelcome = () => {}, onToken = () => {}, name = "Guest", token = null, commit = null }) {
    const waiting = new Map();
    let next = 1;
    let welcomed = false;
    let failed = null;
    let seen = Date.now();
    let readyOk, readyFail;
    const ready = new Promise((ok, no) => { readyOk = ok; readyFail = no; });
    ready.catch(() => {});

    async function request(path, body) {
      await ready;
      const id = next++;
      return new Promise((ok, no) => {
        const timer = setTimeout(() => {
          waiting.delete(id);
          no(new Error("The host didn't answer."));
        }, REQUEST_MS);
        waiting.set(id, { ok: (x) => { clearTimeout(timer); ok(x); }, no: (e) => { clearTimeout(timer); no(e); } });
        send({ t: "req", id, path, body: body === undefined ? null : body });
      });
    }

    return {
      // the connection opened
      opened() { send({ t: "hello", v: PROTO, commit, name: cleanName(name), token }); },
      // where a GUI request goes: a promise if the host (or this layer) answers it, null if
      // the guest's own page does (Results, Analyze)
      route(full, body) {
        const { path } = splitPath(full);
        if (HOST_ONLY.test(path)) return Promise.reject(new Error(NOT_FOR_GUESTS));
        if (!TO_HOST.has(path)) return null;
        if (failed) return path === "/api/state" ? Promise.resolve(waitView(failed)) : Promise.reject(new Error(failed));
        if (path === "/api/state" && !welcomed) return Promise.resolve(waitView("Connecting to the room…"));
        return request(full, body);
      },
      data(m) {
        if (!m || typeof m !== "object") return;
        seen = Date.now();
        if (m.t === "welcome") {
          welcomed = true;
          onWelcome(m);
          readyOk();
        } else if (m.t === "refused") {
          this.fail(m.why);
        } else if (m.t === "view") {
          onView(m.view);
        } else if (m.t === "lobby") {
          if (m.token) onToken(m.token);
          onLobby(m);
        } else if (m.t === "res") {
          const w = waiting.get(m.id);
          if (!w) return;
          waiting.delete(m.id);
          if (m.ok) w.ok(m.body);
          else w.no(new Error(m.error));
        }
      },
      // every PING_MS: ping the host; a host silent for STALE_MS has left
      heartbeat(now = Date.now()) {
        if (failed) return;
        if (now - seen > STALE_MS) this.fail("The host closed the room or left. Ask them for a new link.");
        else send({ t: "ping" });
      },
      bye() { send({ t: "bye" }); },
      take(seat, newName) { send({ t: "take", seat, name: cleanName(newName) }); },
      leave() { send({ t: "leave" }); },
      // the connection failed or closed: every request in flight fails with the reason
      fail(why) {
        if (failed) return;
        failed = why;
        readyFail(new Error(why));
        for (const w of waiting.values()) w.no(new Error(why));
        waiting.clear();
        onStatus(why, true);
        onView(waitView(why));
      },
    };
  }

  // "#room=<id>" -> id, or null
  function roomFromHash(hash) {
    const m = /(?:^#|&)room=([A-Za-z0-9_-]+)/.exec(hash || "");
    return m ? m[1] : null;
  }

  // the link guests open: the website (guests always use it), or this page if it is the website
  function roomLink(id, here, onWebsite) {
    const base = onWebsite ? here.split("#")[0] : SITE;
    return `${base}#room=${id}`;
  }

  function peerError(err) {
    const type = err && err.type;
    if (type === "peer-unavailable") return "No room at that link: the host may have closed it. Ask them for a new link.";
    if (type === "browser-incompatible") return "This browser can't make direct connections (WebRTC). Try a recent Chrome, Firefox, Edge or Safari.";
    if (type === "network" || type === "server-error" || type === "socket-error" || type === "socket-closed") {
      return "Couldn't reach the room service. Check your internet connection and try again.";
    }
    return `The room connection failed (${(err && (err.message || type)) || "unknown error"}).`;
  }

  const BLOCKED = "Your network blocks direct connections. Try another network, or download the app.";

  return {
    PROTO, PEERJS, SITE, CONNECT_MS, PING_MS, STALE_MS, REQUEST_MS, MAX_MSG, BLOCKED, NOT_FOR_GUESTS,
    splitPath, guestRequest, fit, slimBots, versionProblem, createHost, createGuest, roomFromHash, roomLink, peerError, cleanName,
  };
})();

if (typeof module !== "undefined" && module.exports) {
  module.exports = RoomCore;
} else {
  window.Room = (() => {
    const C = RoomCore;
    const $ = (s) => document.querySelector(s);
    const web = window.PLAYGROUND_WEB || null;
    const commit = (web && web.commit) || null;
    const joinId = C.roomFromHash(location.hash);
    let peer = null;
    let host = null;    // RoomCore host, while hosting
    let guest = null;   // RoomCore guest, when this page joined a room
    let link = "";
    let lobby = { seats: [], seat: null };
    let status = "";

    function loadPeer() {
      if (window.Peer) return Promise.resolve();
      return new Promise((ok, no) => {
        const s = document.createElement("script");
        s.src = C.PEERJS;
        s.onload = () => ok();
        s.onerror = () => no(new Error("the room library (PeerJS) didn't load; check your internet connection"));
        document.head.appendChild(s);
      });
    }

    const esc = (x) => String(x).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    const savedName = () => localStorage.getItem("mjp.name") || "";

    // --- host

    async function create() {
      status = "Opening the room…";
      render();
      try {
        await loadPeer();
      } catch (e) {
        status = `Couldn't open a room: ${e.message}.`;
        render();
        return;
      }
      peer = new window.Peer();
      host = C.createHost({
        api: (path, body) => api(path, body),
        getView: () => window.Playground.view(),
        refresh: () => window.Playground.refresh(),
        commit,
      });
      let n = 0;
      peer.on("open", (id) => {
        link = C.roomLink(id, location.href, !!web);
        status = "";
        render();
      });
      peer.on("connection", (conn) => {
        const id = ++n;
        conn.on("open", () => {
          host.open(id, (m) => { if (conn.open) conn.send(m); });
          render();
        });
        conn.on("data", (m) => host.data(id, m).then(render));
        conn.on("close", () => host.close(id).then(render));
        conn.on("error", () => {});
      });
      peer.on("disconnected", () => { if (peer && !peer.destroyed) peer.reconnect(); });
      const h = host;
      const beat = setInterval(() => {
        if (host !== h) { clearInterval(beat); return; }
        h.heartbeat().then((dropped) => { if (dropped) render(); });
      }, C.PING_MS);
      peer.on("error", (err) => {
        if (err && err.type === "peer-unavailable") return;
        status = C.peerError(err);
        render();
      });
    }

    function close() {
      if (peer) peer.destroy();
      peer = null;
      host = null;
      link = "";
      status = "";
      render();
    }

    // --- guest

    function join(id) {
      document.documentElement.classList.add("room-guest");
      const key = `mjp.room.${id}`;
      let conn = null;
      guest = C.createGuest({
        send: (m) => { if (conn && conn.open) conn.send(m); },
        onView: (v) => window.Playground && window.Playground.show(v),
        onLobby: (m) => { lobby = m; render(); },
        onStatus: (text) => { status = text; render(); },
        onWelcome: () => { status = ""; render(); },
        onToken: (t) => localStorage.setItem(key, t),
        name: savedName() || "Guest",
        token: localStorage.getItem(key),
        commit,
      });
      status = "Connecting to the room…";
      render();
      const timer = setTimeout(() => guest.fail(C.BLOCKED), C.CONNECT_MS);
      loadPeer().then(() => {
        peer = new window.Peer();
        peer.on("open", () => {
          conn = peer.connect(id, { reliable: true, serialization: "json" });
          conn.on("open", () => {
            clearTimeout(timer);
            guest.opened();
            const beat = setInterval(() => guest.heartbeat(), C.PING_MS);
            window.addEventListener("pagehide", () => { clearInterval(beat); guest.bye(); });
          });
          conn.on("data", (m) => guest.data(m));
          conn.on("close", () => guest.fail("The host closed the room or left. Ask them for a new link."));
          conn.on("error", () => {});
        });
        peer.on("error", (err) => { clearTimeout(timer); guest.fail(C.peerError(err)); });
      }, (e) => { clearTimeout(timer); guest.fail(`Couldn't join: ${e.message}.`); });
    }

    // --- the Room panel

    function seatLine(s) {
      const who = s.name ? `${esc(s.name)}${s.live ? "" : " (away)"}${s.benched ? ", bot playing" : ""}` : "open, bot playing";
      return `<b>Seat ${s.seat}</b> ${esc(s.wind)}: ${who}`;
    }

    function render() {
      const box = $("#room-body");
      if (!box) return;
      let html = "";
      if (guest) {
        if (status) html += `<p class="room-status">${esc(status)}</p>`;
        const name = savedName() || "Guest";
        if (lobby.seat !== null && lobby.seat !== undefined) {
          html += `<p>You sit in seat ${lobby.seat}. <button type="button" data-room="leave">Leave seat</button></p>`;
        } else if (!status) {
          html += `<label>Your name <input id="room-name" maxlength="24" value="${esc(name)}"></label>`;
          const open = lobby.seats.filter((s) => !s.live);
          html += open.length
            ? `<div class="room-seats">${open.map((s) => `<button type="button" data-room="take" data-seat="${s.seat}">Sit in seat ${s.seat} (${esc(s.wind)})</button>`).join("")}</div>`
            : `<p class="hint">No open seat yet: the host picks seats for guests.</p>`;
        }
        const others = lobby.seats.filter((s) => s.seat !== lobby.seat);
        if (others.length) html += `<ul class="room-list">${others.map((s) => `<li>${seatLine(s)}</li>`).join("")}</ul>`;
        html += `<p class="hint">You're a guest at the host's table: the host runs the game and the bots. `
          + `Results and Analyze still work on your own.</p>`;
      } else if (host || peer) {
        if (status) html += `<p class="room-status">${esc(status)}</p>`;
        if (link) {
          html += `<div class="row"><input id="room-link" readonly value="${esc(link)}" aria-label="Room link">`
            + `<button type="button" data-room="copy">Copy link</button></div>`;
        }
        const seats = host ? host.lobby() : [];
        html += seats.length
          ? `<ul class="room-list">${seats.map((s) => `<li>${seatLine(s)}${s.name ? ` <button type="button" data-room="bench" data-seat="${s.seat}" data-on="${s.benched ? 0 : 1}">${s.benched ? "Give back" : "Hand to bot"}</button> <button type="button" data-room="remove" data-seat="${s.seat}">Remove</button>` : ""}</li>`).join("")}</ul>`
          : `<p class="hint">No guest seats in this game: choose <b>Guest</b> for the seats your friends take in New game, then start the game.</p>`;
        const v = window.Playground && window.Playground.view();
        const oddsAll = !!(v && v.room && v.room.odds_all);
        html += `<label class="check" title="Win odds and wall favour use every hand. Off: nobody seated at this table sees them, you included. Show all hands turns them on too."><input type="checkbox" id="room-odds" ${oddsAll ? "checked" : ""}> Show odds to everyone</label>`;
        html += `<p class="hint">${host ? host.count() : 0} connected. Keep this page open: the game runs here.</p>`;
        html += `<button type="button" data-room="close">Close room</button>`;
      } else {
        html += `<p class="hint">Play with friends: they open a link, sit in the seats you mark as Guest, and bots play the rest. `
          + `It connects your browsers directly, without a server; some strict networks block that.</p>`;
        html += `<button type="button" data-room="create">Create room</button>`;
        if (status) html += `<p class="room-status">${esc(status)}</p>`;
      }
      box.innerHTML = html;
    }

    function onClick(e) {
      const b = e.target.closest("[data-room]");
      if (!b) return;
      const what = b.dataset.room;
      const seat = Number(b.dataset.seat);
      if (what === "create") create();
      else if (what === "close") close();
      else if (what === "copy") {
        const input = $("#room-link");
        (navigator.clipboard ? navigator.clipboard.writeText(link) : Promise.reject()).then(
          () => { b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy link"; }, 1500); },
          () => { input.select(); },
        );
      } else if (what === "bench") host.bench(seat, b.dataset.on === "1").then(render);
      else if (what === "remove") host.remove(seat).then(render);
      else if (what === "take") {
        const name = C.cleanName(($("#room-name") || {}).value);
        localStorage.setItem("mjp.name", name);
        guest.take(seat, name);
      } else if (what === "leave") guest.leave();
    }

    function onChange(e) {
      if (e.target.id === "room-odds") {
        api("/api/room/odds", { all: e.target.checked }).then(() => window.Playground.refresh()).then(() => host && host.changed());
      }
    }

    // a guest joins at once, so the GUI's first requests (app.js init) already go to the host
    if (joinId) join(joinId);
    const attach = () => {
      const box = $("#room-body");
      if (!box) return;
      box.addEventListener("click", onClick);
      box.addEventListener("change", onChange);
      render();
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", attach);
    else attach();

    return {
      isGuest: () => !!guest || !!joinId,
      // app.js api(): a promise when the room answers the request, null otherwise
      route(path, body) { return guest ? guest.route(path, body) : null; },
      // app.js after every change on the host's page
      changed() {
        if (host) host.changed().then(render);
        else if (peer) render();
      },
    };
  })();
}
