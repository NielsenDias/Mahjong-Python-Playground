"use strict";

// A Pyodide web worker for the website (#129). Role "game": owns the GUI session and
// answers /api/* through web/api.py dispatch(). Role "odds": runs odds jobs
// (web/odds_job.py) and Analyze. Messages:
//   {type: "init", role, config} -> {type: "progress", text}* then {type: "ready"} | {type: "error", message}
//   {id, type: "api", method, path, query, body} -> {id, type: "result", result: {status, body}}
//   {id, type: "odds", job} -> {id, type: "result", result}
//   {id, type: "review", job} -> {id, type: "result", result: {id, mark}} (web/review.py)
// Python runs synchronously here, one message at a time.

let py = null;
let booting = null;

const say = (text) => self.postMessage({ type: "progress", text });

const SETUP = `
import json
from mahjong_playground.web.api import dispatch

_session = None
_store = None


def _game():
    global _session, _store
    from mahjong_playground.web.results import SnapshotStore
    from mahjong_playground.web.server import Session

    if _session is None:
        _session, _store = Session(), SnapshotStore("/site/eloworld.json")
    return _session, _store


def handle_api(role, method, path, query, body):
    s, store = _game() if role == "game" else (None, None)
    status, obj = dispatch(s, store, method, path, json.loads(query), json.loads(body))
    return json.dumps({"status": int(status), "body": obj})


def handle_odds(job):
    from mahjong_playground.web.odds_job import odds_job

    return json.dumps(odds_job(json.loads(job)))


def handle_review(job):
    from mahjong_playground.web.review import review_task

    return json.dumps(review_task(json.loads(job)))
`;

async function fetchBytes(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return new Uint8Array(await r.arrayBuffer());
}

async function boot(role, config) {
  say("Downloading Python (Pyodide)…");
  try {
    importScripts(config.pyodide + "pyodide.js");
  } catch (e) {
    throw new Error("pyodide.js failed to load (" + (e.message || "network") + ")");
  }
  py = await loadPyodide({ indexURL: config.pyodide });
  say("Loading numpy and the playground…");
  const base = new URL(".", self.location.href).href;
  await py.loadPackage(["numpy", ...config.wheels.map((w) => base + w)]);
  say("Loading tables…");
  py.FS.mkdirTree("/cache");
  py.FS.writeFile("/cache/tables.pkl.gz", await fetchBytes(base + config.tables));
  // unpack before anything imports mahjong_playground.tables (it would rebuild them, ~7 s)
  py.globals.set("tables_name", config.tablesName);
  py.runPython(`
import gzip, os, shutil
os.environ["MAHJONG_PLAYGROUND_CACHE"] = "/cache"
with gzip.open("/cache/tables.pkl.gz") as src, open("/cache/" + tables_name, "wb") as dst:
    shutil.copyfileobj(src, dst)
`);
  if (role === "game") {
    py.FS.mkdirTree("/site");
    py.FS.writeFile("/site/eloworld.json", await fetchBytes(base + "eloworld.json"));
  }
  py.runPython(SETUP);
  if (role === "game") {
    say("Dealing the first game…");
    py.runPython("_game()");
  }
}

self.onmessage = async (e) => {
  const m = e.data;
  if (m.type === "init") {
    booting = boot(m.role, m.config).then(
      () => self.postMessage({ type: "ready" }),
      (err) => self.postMessage({ type: "error", message: String(err.message || err) }),
    );
    self.role = m.role;
    return;
  }
  await booting;
  try {
    let out;
    if (m.type === "api") {
      out = py.globals.get("handle_api")(self.role, m.method, m.path, JSON.stringify(m.query || {}),
        JSON.stringify(m.body === undefined ? null : m.body));
    } else if (m.type === "odds") {
      out = py.globals.get("handle_odds")(JSON.stringify(m.job));
    } else if (m.type === "review") {
      out = py.globals.get("handle_review")(JSON.stringify(m.job));
    } else {
      throw new Error("unknown message " + m.type);
    }
    self.postMessage({ id: m.id, type: "result", result: JSON.parse(out) });
  } catch (err) {
    self.postMessage({ id: m.id, type: "error", message: String(err.message || err).split("\n").slice(-2).join(" ") });
  }
};
