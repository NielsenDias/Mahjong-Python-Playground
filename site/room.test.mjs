// Multiplayer rooms (#149): routing, seats, versions, reconnects. Run: node --test site/room.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const R = require("../src/mahjong_playground/web/static/room.js");

const tick = () => new Promise((r) => setTimeout(r, 0));

// a stand-in for the host's api(): just enough of the Python session to drive the room layer
function fakeHost(kinds = ["human", "guest", "heuristic", "guest"]) {
  const s = { kinds, guests: {}, benched: [], calls: [], refreshes: 0, now: 1000 };
  s.view = () => ({
    mode: "play",
    kinds: s.kinds,
    room: { guests: s.guests, benched: s.benched, odds_all: false },
    state: { seats: ["E", "S", "W", "N"].map((wind) => ({ wind })) },
  });
  s.api = async (path, body) => {
    s.calls.push([path, body]);
    if (path === "/api/room/seat") {
      if (body.name === null) delete s.guests[String(body.seat)];
      else s.guests[String(body.seat)] = body.name;
    } else if (path === "/api/room/bench") {
      s.benched = s.benched.filter((p) => p !== body.seat).concat(body.bench ? [body.seat] : []);
    } else if (path === "/api/guest/state") {
      return { mode: "play", guest: true, viewer: body.seat };
    } else if (path === "/api/guest/act") {
      if (body.action === 99) throw new Error("illegal action");
      return { mode: "play", guest: true, viewer: body.seat, acted: body.action };
    }
    return s.view();
  };
  s.host = R.createHost({ api: s.api, getView: s.view, refresh: async () => { s.refreshes++; }, commit: "abc", clock: () => s.now });
  return s;
}

// a guest wired to the host through an in-memory "connection"
function connect(s, id, opts = {}) {
  const g = { views: [], lobbies: [], statuses: [], tokens: [], welcome: null };
  s.host.open(id, (m) => g.core.data(m));
  g.core = R.createGuest({
    send: (m) => { s.host.data(id, m); },
    onView: (v) => g.views.push(v),
    onLobby: (m) => g.lobbies.push(m),
    onStatus: (text, fatal) => g.statuses.push([text, fatal]),
    onWelcome: (m) => { g.welcome = m; },
    onToken: (tk) => g.tokens.push(tk),
    name: opts.name || "Ana",
    token: opts.token || null,
    commit: opts.commit === undefined ? "abc" : opts.commit,
  });
  g.core.opened();
  return g;
}

async function settle() { for (let i = 0; i < 20; i++) await tick(); }

test("guest requests get the guest's seat, whatever they send", () => {
  assert.deepEqual(R.guestRequest(1, "/api/act", { seat: 3, action: 7 }), { path: "/api/guest/act", body: { seat: 1, action: 7 } });
  assert.deepEqual(R.guestRequest(1, "/api/state"), { path: "/api/guest/state", body: { seat: 1 } });
  assert.deepEqual(R.guestRequest(2, "/api/log?format=mjai"), { path: "/api/guest/log", body: { seat: 2, format: "mjai" } });
  assert.deepEqual(R.guestRequest(3, "/api/odds"), { path: "/api/odds?viewer=3" });
  assert.deepEqual(R.guestRequest(null, "/api/bots"), { path: "/api/bots", slim: true });
  assert.deepEqual(R.guestRequest(2, "/api/review?seat=0"), { path: "/api/review?seat=2" });  // own moves only
  assert.equal(R.guestRequest(null, "/api/review"), null);
  assert.equal(R.guestRequest(null, "/api/state"), null);
  for (const p of ["/api/new", "/api/step", "/api/review_jobs", "/api/reveal", "/api/replay/load", "/api/room/seat", "/api/guest/act", "/api/odds_position"]) {
    assert.equal(R.guestRequest(1, p, {}), null, p);
  }
});

test("versions: the protocol always, the commit when both know it", () => {
  assert.equal(R.versionProblem({ v: R.PROTO, commit: "a" }, "a"), null);
  assert.equal(R.versionProblem({ v: R.PROTO, commit: null }, "a"), null);
  assert.equal(R.versionProblem({ v: R.PROTO, commit: "b" }, null), null);
  assert.match(R.versionProblem({ v: R.PROTO, commit: "b" }, "a"), /different version/);
  assert.match(R.versionProblem({ v: R.PROTO + 1 }, null), /different version/);
});

test("a guest's page: host routes, local routes, host-only routes", async () => {
  const sent = [];
  const g = R.createGuest({ send: (m) => sent.push(m), onView() {}, onLobby() {}, onStatus() {} });
  assert.equal(g.route("/api/eloworld?mode=global"), null);  // Results stay on the guest's page
  assert.equal(g.route("/api/analyze", { text: "" }), null);
  await assert.rejects(g.route("/api/new", {}), /Only the host/);
  await assert.rejects(g.route("/api/review_jobs?seat=1"), /Only the host/);
  assert.equal((await g.route("/api/state")).mode, "wait");  // before the host answers
  const bots = g.route("/api/bots");  // waits for the welcome
  await tick();
  assert.equal(sent.length, 0);
  g.data({ t: "welcome", seat: null, token: null });
  await tick();
  assert.deepEqual(sent[0], { t: "req", id: 1, path: "/api/bots", body: null });
  g.data({ t: "res", id: 1, ok: true, body: { bots: [] } });
  assert.deepEqual(await bots, { bots: [] });
});

test("join, sit, play: the host acts for the guest's own seat only", async () => {
  const s = fakeHost();
  const g = connect(s, 1);
  await settle();
  assert.deepEqual(g.welcome, { t: "welcome", seat: null, token: null });
  assert.equal(g.views.at(-1).mode, "wait");
  assert.deepEqual(g.lobbies.at(-1).seats.map((x) => [x.seat, x.live]), [[1, false], [3, false]]);

  g.core.take(2, "Ana");  // not a guest seat
  await settle();
  assert.equal(s.guests["2"], undefined);
  g.core.take(3, "Ana");
  await settle();
  assert.equal(s.guests["3"], "Ana");
  assert.equal(g.lobbies.at(-1).seat, 3);
  assert.deepEqual(g.views.at(-1), { mode: "play", guest: true, viewer: 3 });

  const r = await g.core.route("/api/act", { seat: 0, action: 5 });
  assert.equal(r.viewer, 3);
  assert.deepEqual(s.calls.find((c) => c[0] === "/api/guest/act"), ["/api/guest/act", { seat: 3, action: 5 }]);
  assert.ok(s.refreshes > 0);
  await assert.rejects(g.core.route("/api/act", { action: 99 }), /illegal action/);
});

test("a second guest can't take a seat someone sits in", async () => {
  const s = fakeHost();
  const a = connect(s, 1, { name: "Ana" });
  const b = connect(s, 2, { name: "Bo" });
  await settle();
  a.core.take(1, "Ana");
  await settle();
  b.core.take(1, "Bo");
  await settle();
  assert.equal(s.guests["1"], "Ana");
  assert.equal(b.lobbies.at(-1).seat, null);
  b.core.take(3, "Bo");
  await settle();
  assert.deepEqual(s.guests, { 1: "Ana", 3: "Bo" });
});

test("a dropped guest is benched and gets the seat back with their token", async () => {
  const s = fakeHost();
  const a = connect(s, 1);
  await settle();
  a.core.take(1, "Ana");
  await settle();
  const token = a.tokens.at(-1);
  assert.ok(token, "the seat's token reaches the guest");
  await s.host.close(1);
  assert.deepEqual(s.benched, [1]);
  assert.equal(s.guests["1"], "Ana");

  const stranger = connect(s, 2, { token: "nope" });
  await settle();
  assert.equal(stranger.welcome.seat, null);

  const back = connect(s, 3, { token });
  await settle();
  assert.equal(back.welcome.seat, 1);
  assert.deepEqual(s.benched, []);
  assert.equal(back.lobbies.at(-1).seat, 1);
  assert.notEqual(back.tokens.at(-1), token, "a fresh token each time they sit");
});

test("silence drops a guest; a goodbye drops them at once; a silent host fails the guest", async () => {
  const s = fakeHost();
  const a = connect(s, 1);
  const b = connect(s, 2, { name: "Bo" });
  await settle();
  a.core.take(1, "Ana");
  b.core.take(3, "Bo");
  await settle();
  assert.equal(await s.host.heartbeat(), false);
  // Ana goes quiet; Bo keeps pinging
  s.now += R.STALE_MS;
  b.core.heartbeat();
  await settle();
  s.now += 1000;
  assert.equal(await s.host.heartbeat(), true);
  assert.deepEqual(s.benched, [1]);
  assert.equal(s.host.count(), 1);
  b.core.bye();
  await settle();
  assert.deepEqual(s.benched.sort(), [1, 3]);
  assert.equal(s.host.count(), 0);
  // on the guest's side: no word from the host for too long
  b.core.heartbeat(Date.now() + R.STALE_MS + 1);
  assert.match(b.statuses.at(-1)[0], /host closed the room/);
});

test("refused on a different version, with the reason shown", async () => {
  const s = fakeHost();
  const g = connect(s, 1, { commit: "zzz" });
  await settle();
  assert.equal(g.welcome, null);
  assert.match(g.statuses.at(-1)[0], /different version/);
  assert.equal(g.statuses.at(-1)[1], true);
  assert.equal((await g.core.route("/api/state")).mode, "wait");
  await assert.rejects(g.core.route("/api/act", { action: 1 }), /different version/);
});

test("a new game without the guest's seat stands them up", async () => {
  const s = fakeHost();
  const g = connect(s, 1);
  await settle();
  g.core.take(1, "Ana");
  await settle();
  s.kinds = ["human", "heuristic", "heuristic", "heuristic"];
  s.guests = {};
  await s.host.changed();
  assert.equal(g.lobbies.at(-1).seat, null);
  assert.equal(g.views.at(-1).mode, "wait");
});

test("room links and hashes", () => {
  assert.equal(R.roomFromHash("#room=abc-123"), "abc-123");
  assert.equal(R.roomFromHash("#results"), null);
  assert.equal(R.roomLink("x", "https://h/site/#play", true), "https://h/site/#room=x");
  assert.equal(R.roomLink("x", "http://127.0.0.1:8765/", false), `${R.SITE}#room=x`);
  assert.match(R.peerError({ type: "peer-unavailable" }), /No room/);
});

test("guests get the slim bot list; answers too big for a data channel become errors", async () => {
  const s = fakeHost();
  const big = { bots: Array.from({ length: 150 }, (_, i) => ({ name: `bot${i}`, label: `Bot ${i}`, group: "G", long: "x".repeat(1000) })) };
  const api = s.api;
  s.api = async (path, body) => (path === "/api/bots" ? big : path === "/api/log" ? { text: "y".repeat(R.MAX_MSG) } : api(path, body));
  s.host = R.createHost({ api: (p, b) => s.api(p, b), getView: s.view, refresh: async () => {}, commit: "abc", clock: () => s.now });
  const g = connect(s, 1);
  await settle();
  const bots = await g.core.route("/api/bots");
  assert.equal(bots.bots.length, 150);
  assert.deepEqual(bots.bots[0], { name: "bot0", label: "Bot 0", group: "G" });
  assert.ok(JSON.stringify(bots).length < R.MAX_MSG);
  assert.equal(R.fit({ t: "view", view: { x: "z".repeat(R.MAX_MSG) } }), null);
  assert.match(R.fit({ t: "res", id: 4, ok: true, body: "z".repeat(R.MAX_MSG) }).error, /too big/);
});

test("a guest's request the host never answers fails instead of hanging", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const g = R.createGuest({ send() {}, onView() {}, onLobby() {}, onStatus() {} });
  g.data({ t: "welcome", seat: 1, token: "t" });
  const r = g.route("/api/bots");
  for (let i = 0; i < 5; i++) await Promise.resolve();  // (setTimeout is mocked: no tick())
  t.mock.timers.tick(R.REQUEST_MS + 1);
  await assert.rejects(r, /didn't answer/);
});

test("a seated guest's move review is their own seat's, through the host", async () => {
  const s = fakeHost();
  const api = s.api;
  s.api = async (path, body) => (path.startsWith("/api/review") ? { path } : api(path, body));
  s.host = R.createHost({ api: (p, b) => s.api(p, b), getView: s.view, refresh: async () => {}, commit: "abc", clock: () => s.now });
  const g = connect(s, 1);
  await settle();
  await assert.rejects(g.core.route("/api/review?seat=0"), /Take a seat/);
  g.core.take(3, "Ana");
  await settle();
  assert.deepEqual(await g.core.route("/api/review?seat=0"), { path: "/api/review?seat=3" });
});
