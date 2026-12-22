// Website transport (#129): routing, odds split/merge, errors. Run: node --test site/web.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Core = require("./web.js");

function fakeWorker(role, handlers, log) {
  return {
    role,
    ready: Promise.resolve(),
    async call(msg) {
      log.push([role, msg.type, msg.path || (msg.job && msg.job.part)]);
      return handlers[msg.type](msg);
    },
  };
}

test("merge weights parts by n", () => {
  const a = { n: 1, sums: { win: [1, 0, 0, 0], first: [1, 0, 0, 0], deal_in: [0, 0, 0, 0], avg_rank: [1, 2, 3, 4], draw: 0 },
    wall: { n: 1, win: [1, 0, 0, 0], draw: 0 } };
  const b = { n: 3, sums: { win: [0, 3, 0, 0], first: [0, 3, 0, 0], deal_in: [0, 0, 0, 0], avg_rank: [6, 3, 9, 12], draw: 0 },
    wall: { n: 3, win: [0, 0, 3, 0], draw: 0 } };
  const m = Core.mergeOdds([a, b]);
  assert.deepEqual(m.win, [0.25, 0.75, 0, 0]);
  assert.deepEqual(m.avg_rank, [1.75, 1.25, 3, 4]);
  assert.deepEqual(m.wall.win, [0.25, 0, 0.75, 0]);
  assert.equal(m.n, 4);
  assert.equal(m.available, true);
});

test("query strings parse like parse_qs", () => {
  assert.deepEqual(Core.splitPath("/api/eloworld?mode=global&bots=a,b"),
    { path: "/api/eloworld", query: { mode: ["global"], bots: ["a,b"] } });
  assert.deepEqual(Core.splitPath("/api/state"), { path: "/api/state", query: {} });
});

test("odds split over the odds workers and are cached by position", async () => {
  const log = [];
  const part = { n: 64, sums: { win: [64, 0, 0, 0], first: [64, 0, 0, 0], deal_in: [0, 0, 0, 0], avg_rank: [64, 128, 192, 256], draw: 0 },
    wall: { n: 86, win: [86, 0, 0, 0], draw: 0 } };
  const game = fakeWorker("game", { api: (m) => ({ status: 200, body: m.path === "/api/odds_position"
    ? { available: true, key: [0, 0, 0, 5, 1], pos: { actions: [] } } : { ok: m.path } }) }, log);
  const odds = [0, 1, 2].map(() => fakeWorker("odds", { odds: () => part, api: (m) => ({ status: 200, body: { analyzed: m.path } }) }, log));
  const client = Core.createClient({ game, odds });
  const got = await client.api("/api/odds");
  assert.equal(got.n, 192);
  assert.deepEqual(got.win, [1, 0, 0, 0]);
  assert.equal(log.filter((x) => x[1] === "odds").length, 3);
  await client.api("/api/odds");  // same position: cached
  assert.equal(log.filter((x) => x[1] === "odds").length, 3);
  assert.deepEqual(await client.api("/api/state"), { ok: "/api/state" });
  assert.deepEqual(await client.api("/api/analyze", { text: "x" }), { analyzed: "/api/analyze" });
  assert.equal(log.find((x) => x[2] === "/api/analyze")[0], "odds");  // the game worker stays free
});

test("no odds available passes through; errors throw with the message", async () => {
  const game = fakeWorker("game", { api: (m) => (m.path === "/api/odds_position"
    ? { status: 200, body: { available: false } } : { status: 400, body: { error: "illegal action" } }) }, []);
  const client = Core.createClient({ game, odds: [] });
  assert.deepEqual(await client.api("/api/odds"), { available: false });
  await assert.rejects(client.api("/api/act", { seat: 0, action: 99 }), /illegal action/);
});

test("a start-up failure names what failed", () => {
  const text = Core.failureText("pyodide.js failed to load (network)");
  assert.match(text, /could not start/);
  assert.match(text, /pyodide\.js failed to load/);
  assert.match(text, /github\.com\/NielsenDias\/mahjong-playground/);
});

test("odds and analyze skip odds workers that failed or died", async () => {
  const log = [];
  const part = { n: 64, sums: { win: [64, 0, 0, 0], first: [64, 0, 0, 0], deal_in: [0, 0, 0, 0], avg_rank: [64, 128, 192, 256], draw: 0 },
    wall: { n: 86, win: [86, 0, 0, 0], draw: 0 } };
  const game = fakeWorker("game", { api: () => ({ status: 200, body: { available: true, key: [1], pos: {} } }) }, log);
  const ok = fakeWorker("odds", { odds: () => part, api: () => ({ status: 200, body: { analyzed: true } }) }, log);
  const broken = fakeWorker("odds-broken", {}, log);
  broken.ready = Promise.reject(new Error("out of memory"));
  broken.ready.catch(() => {});
  const dead = fakeWorker("odds-dead", {}, log);
  dead.dead = true;
  const client = Core.createClient({ game, odds: [broken, ok, dead] });
  const got = await client.api("/api/odds");
  assert.equal(got.n, 64);
  for (let i = 0; i < 3; i++) assert.deepEqual(await client.api("/api/analyze", { text: "x" }), { analyzed: true });
  assert.deepEqual(new Set(log.map((x) => x[0])), new Set(["game", "odds"]));
});

test("with no odds worker left, odds run on the game worker", async () => {
  const part = { n: 8, sums: { win: [8, 0, 0, 0], first: [8, 0, 0, 0], deal_in: [0, 0, 0, 0], avg_rank: [8, 16, 24, 32], draw: 0 },
    wall: { n: 8, win: [8, 0, 0, 0], draw: 0 } };
  const game = fakeWorker("game", { api: () => ({ status: 200, body: { available: true, key: [2], pos: {} } }), odds: () => part }, []);
  const broken = fakeWorker("odds", {}, []);
  broken.ready = Promise.reject(new Error("out of memory"));
  broken.ready.catch(() => {});
  const client = Core.createClient({ game, odds: [broken] });
  assert.equal((await client.api("/api/odds")).n, 8);
});

test("review jobs spread over odds workers, odds first, results cached", async () => {
  const log = [];
  const part = { n: 8, sums: { win: [8, 0, 0, 0], first: [8, 0, 0, 0], deal_in: [0, 0, 0, 0], avg_rank: [8, 16, 24, 32], draw: 0 },
    wall: { n: 8, win: [8, 0, 0, 0], draw: 0 } };
  const jobs = [0, 1, 2, 3, 4, 5].map((i) => ({ id: `k:0:${i}`, key: "k", index: i }));
  const pending = [];
  const game = fakeWorker("game", { api: (m) => ({ status: 200, body: m.path === "/api/review_jobs"
    ? { key: "k", seat: 0, total: jobs.length, jobs, marks: [] }
    : { available: true, key: [9], pos: {} } }) }, log);
  const mk = (name) => fakeWorker(name, {
    odds: () => part,
    review: (m) => new Promise((ok) => pending.push(() => ok({ id: m.job.id, mark: m.job.index === 2 ? { index: 2, label: "mistake" } : null }))),
  }, log);
  const client = Core.createClient({ game, odds: [mk("w1"), mk("w2")] });
  const first = await client.api("/api/review?seat=0");
  assert.equal(first.total, 6);
  assert.equal(first.running, true);
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(log.filter((x) => x[1] === "review").length, 2);  // one job per odds worker
  const odds = await client.api("/api/odds");  // answered while 4 jobs still wait
  assert.equal(odds.n, 16);
  while (pending.length) {
    pending.shift()();
    await new Promise((r) => setTimeout(r, 0));
  }
  const done = await client.api("/api/review?seat=0");
  assert.equal(done.done, 6);
  assert.equal(done.running, false);
  assert.deepEqual(done.marks, [{ index: 2, label: "mistake" }]);
  const before = log.filter((x) => x[1] === "review").length;
  await client.api("/api/review?seat=0");
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(log.filter((x) => x[1] === "review").length, before);  // cached
});
