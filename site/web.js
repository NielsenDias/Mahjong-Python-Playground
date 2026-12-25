"use strict";

// The website's transport (#129). The GUI's api() hands every request to
// window.PlaygroundWeb.api(); here those requests go to Python running in this tab:
// - a game worker (Pyodide + the playground) answers the GUI's /api/* routes through
//   web/api.py dispatch();
// - odds workers compute win odds and wall favour (split into parts, merged here, as in
//   web/odds_job.py), Analyze and the move review's playouts, so the board never waits
//   for them. Review jobs go one per odds worker at a time: odds requests wait behind at
//   most one job, never behind the whole queue.
// In Node (site/web.test.mjs) this file exports its pure parts instead of starting.

const PlaygroundWebCore = (() => {
  const REPO = "https://github.com/NielsenDias/mahjong-playground";
  const FIELDS = ["win", "first", "deal_in", "avg_rank"];

  // n-weighted merge of odds_job() answers (web/odds_job.py merge_odds)
  function mergeOdds(parts) {
    const n = parts.reduce((a, p) => a + p.n, 0);
    const wn = parts.reduce((a, p) => a + p.wall.n, 0);
    const out = { available: true, hidden: false, n };
    for (const k of FIELDS) out[k] = [0, 1, 2, 3].map((q) => parts.reduce((a, p) => a + p.sums[k][q], 0) / n);
    out.draw = parts.reduce((a, p) => a + p.sums.draw, 0) / n;
    out.wall = {
      win: [0, 1, 2, 3].map((q) => parts.reduce((a, p) => a + p.wall.win[q], 0) / wn),
      draw: parts.reduce((a, p) => a + p.wall.draw, 0) / wn,
      n: wn,
    };
    return out;
  }

  // "/api/x?a=1&b=2" -> {path, query} with parse_qs-style lists
  function splitPath(full) {
    const i = full.indexOf("?");
    const query = {};
    if (i < 0) return { path: full, query };
    for (const [k, v] of new URLSearchParams(full.slice(i + 1))) (query[k] = query[k] || []).push(v);
    return { path: full.slice(0, i), query };
  }

  function failureText(why) {
    return `The playground could not start in this browser: ${why}. It needs a recent Chrome, `
      + `Firefox, Edge or Safari and downloads about 12 MB on the first visit. You can also `
      + `download the full app from ${REPO}.`;
  }

  // workers: {game, odds: [...]}, each with ready (a promise) and call(msg) -> promise
  function createClient(workers) {
    const cache = new Map();
    let turn = 0;

    function answer(got) {
      if (got.status !== 200) throw new Error((got.body && got.body.error) || `error ${got.status}`);
      return got.body;
    }

    // the odds workers that started and are still running; the game worker if none are
    async function oddsPool() {
      const started = await Promise.allSettled(workers.odds.map((w) => w.ready));
      const live = workers.odds.filter((w, i) => started[i].status === "fulfilled" && !w.dead);
      return live.length ? live : [workers.game];
    }

    // query.viewer: odds asked for a room guest's seat (#149); Python decides if they're shown
    async function odds(query = {}) {
      const got = answer(await workers.game.call({ type: "api", method: "GET", path: "/api/odds_position", query }));
      if (!got.available) return got;
      const key = JSON.stringify(got.key);
      if (cache.has(key)) return cache.get(key);
      const pool = await oddsPool();
      const parts = await Promise.all(pool.map((w, i) => w.call({ type: "odds", job: { pos: got.pos, part: i, parts: pool.length } })));
      const merged = mergeOdds(parts);
      cache.set(key, merged);
      if (cache.size > 32) cache.delete(cache.keys().next().value);
      return merged;
    }

    // --- move review: the game worker screens (review_jobs), odds workers play out
    const review = { key: null, seat: null, queue: [], results: new Map(), running: new Map(), busy: new Set() };

    async function pump() {
      const pool = await oddsPool();
      if (pool[0] === workers.game) return;  // never on the game worker: the board would wait
      for (const w of pool) {
        if (review.busy.has(w) || !review.queue.length) continue;
        const job = review.queue.shift();
        review.busy.add(w);
        review.running.set(job.id, job.key);
        w.call({ type: "review", job }).then(
          (r) => review.results.set(job.id, r.mark || null),
          () => review.results.set(job.id, null),
        ).finally(() => {
          review.busy.delete(w);
          review.running.delete(job.id);
          pump();
        });
      }
    }

    async function reviewApi(query) {
      const got = answer(await workers.game.call({ type: "api", method: "GET", path: "/api/review_jobs", query }));
      if (review.key !== got.key || review.seat !== got.seat) {
        review.queue = [];
        review.key = got.key;
        review.seat = got.seat;
      }
      const queued = new Set(review.queue.map((j) => j.id));
      for (const j of got.jobs) {
        if (!review.results.has(j.id) && !queued.has(j.id) && !review.running.has(j.id)) review.queue.push(j);
      }
      if (review.results.size > 5000) review.results.clear();
      pump();
      const ids = got.jobs.map((j) => j.id);
      return {
        key: got.key,
        seat: got.seat,
        done: ids.filter((id) => review.results.has(id)).length,
        total: ids.length,
        marks: [...(got.marks || []), ...ids.map((id) => review.results.get(id)).filter(Boolean)]
          .sort((a, b) => a.index - b.index),
        running: review.queue.length > 0 || [...review.running.values()].includes(got.key),
      };
    }

    async function api(full, body) {
      const { path, query } = splitPath(full);
      if (path === "/api/odds") return odds(query);
      if (path === "/api/review") return reviewApi(query);
      const msg = { type: "api", method: body === undefined ? "GET" : "POST", path, query, body: body === undefined ? null : body };
      if (path === "/api/analyze") {
        const pool = await oddsPool();
        const w = pool[turn++ % pool.length];  // (may share a worker with a review job)
        await w.ready;
        return answer(await w.call(msg));
      }
      await workers.game.ready;
      return answer(await workers.game.call(msg));
    }

    return { api };
  }

  return { mergeOdds, splitPath, failureText, createClient, REPO };
})();

if (typeof module !== "undefined" && module.exports) {
  module.exports = PlaygroundWebCore;
} else {
  (() => {
    const C = window.PLAYGROUND_WEB;
    const Core = PlaygroundWebCore;

    // --- page furniture: header link, loading overlay, failure panel
    const header = document.createElement("div");
    header.className = "web-banner";
    header.innerHTML = `<span>Mahjong Playground in your browser</span> · `
      + `<a href="${Core.REPO}" target="_blank" rel="noopener">Full version on GitHub</a>`
      + `<details><summary>About</summary><p>Everything here runs in your browser: the same `
      + `Python engine and C++ core as the app, compiled for the web. The downloadable app adds `
      + `the Mortal AI and trained networks as opponents, training, running tournaments, `
      + `head-to-head results, and faster analysis on every CPU core.</p></details>`;
    const overlay = document.createElement("div");
    overlay.className = "web-loading";
    overlay.innerHTML = `<div><h1>Mahjong Playground</h1><p id="web-progress">Starting…</p></div>`;
    document.addEventListener("DOMContentLoaded", () => {
      document.body.prepend(header);
      document.body.append(overlay);
    });
    const progress = (text) => { const p = document.getElementById("web-progress"); if (p) p.textContent = text; };
    const fail = (why) => {
      if (!overlay.isConnected) document.body.append(overlay);  // a crash after start
      overlay.classList.add("failed");
      overlay.innerHTML = `<div><h1>Mahjong Playground</h1><p></p></div>`;
      overlay.querySelector("p").textContent = Core.failureText(why);
    };

    // --- workers
    function makeWorker(role) {
      const w = new Worker("worker.js");
      const pending = new Map();
      let next = 1;
      let readyOk, readyFail;
      const ready = new Promise((ok, no) => { readyOk = ok; readyFail = no; });
      w.onmessage = (e) => {
        const m = e.data;
        if (m.type === "progress") { if (role === "game") progress(m.text); return; }
        if (m.type === "ready") { readyOk(); return; }
        if (m.type === "error" && m.id === undefined) { readyFail(new Error(m.message)); return; }
        const p = pending.get(m.id);
        if (!p) return;
        pending.delete(m.id);
        if (m.type === "error") p.no(new Error(m.message));
        else p.ok(m.result);
      };
      const handle = { role, ready, dead: false };
      w.onerror = (e) => {
        const err = new Error(e.message || "the worker stopped");
        readyFail(err);  // no-op once started
        handle.dead = true;
        for (const p of pending.values()) p.no(err);
        pending.clear();
        if (role === "game") fail(`the game stopped (${err.message}); reload the page`);
      };
      w.postMessage({ type: "init", role, config: C });
      return Object.assign(handle, {
        call(msg) {
          if (handle.dead) return Promise.reject(new Error("the worker stopped"));
          const id = next++;
          return new Promise((ok, no) => { pending.set(id, { ok, no }); w.postMessage(Object.assign({ id }, msg)); });
        },
      });
    }

    const nOdds = Math.max(1, Math.min(3, (navigator.hardwareConcurrency || 2) - 1));
    const game = makeWorker("game");
    const workers = { game, odds: [] };
    game.ready.then(() => {
      overlay.remove();
      for (let i = 0; i < nOdds; i++) workers.odds.push(makeWorker("odds"));
    }, (e) => fail(e.message));
    window.PlaygroundWeb = Core.createClient(workers);
  })();
}
