// Smoke test of the built website's Python side in Pyodide under Node (#129).
//   npm i pyodide@0.29.5 && node site/smoke.mjs _site
// Installs the site's wheels and tables like site/worker.js does, then plays a game
// through dispatch(), runs an odds job, analyses a Tenhou mjlog, screens it for the move
// review and runs one review job, and reads the results
// snapshot. Exits non-zero on any failure.
import { loadPyodide } from "pyodide";
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const site = resolve(process.argv[2] || "_site");
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const html = readFileSync(`${site}/index.html`, "utf8");
const config = JSON.parse(html.match(/window\.PLAYGROUND_WEB = (\{.*?\});/)[1]);
const t0 = performance.now();
const py = await loadPyodide();
await py.loadPackage(["numpy", ...config.wheels.map((w) => `${site}/${w}`)]);
py.FS.mkdirTree("/cache");
py.FS.writeFile("/cache/tables.pkl.gz", readFileSync(`${site}/${config.tables}`));
py.FS.mkdirTree("/site");
py.FS.writeFile("/site/eloworld.json", readFileSync(`${site}/eloworld.json`));
py.FS.writeFile("/site/game.xml", readFileSync(`${root}/tests/data/mjlog/2026122000gm-00a9-0000-40448f13.xml`));
py.globals.set("tables_name", config.tablesName);
const out = py.runPython(`
import gzip, json, os, shutil, time
os.environ["MAHJONG_PLAYGROUND_CACHE"] = "/cache"
with gzip.open("/cache/tables.pkl.gz") as src, open("/cache/" + tables_name, "wb") as dst:
    shutil.copyfileobj(src, dst)
T = {}
t = time.perf_counter()
from mahjong_playground import native
from mahjong_playground.web.api import dispatch
from mahjong_playground.web.odds_job import merge_odds, odds_job
from mahjong_playground.web.results import SnapshotStore
from mahjong_playground.web.server import Session
assert native.available(), "C++ core not loaded"
T["import"] = time.perf_counter() - t

s, store = Session(), SnapshotStore("/site/eloworld.json")
t = time.perf_counter()
st, v = dispatch(s, store, "POST", "/api/new", {}, {"seed": 1, "seats": ["heuristic"] * 4})
assert st == 200, v
steps = 0
while not v["over"]:
    st, v = dispatch(s, store, "POST", "/api/step", {}, {})
    assert st == 200, v
    if v.get("round_end"):
        st, v = dispatch(s, store, "POST", "/api/continue", {}, {})
    steps += 1
    assert steps < 5000, "game did not finish"
T["game"] = time.perf_counter() - t

s2 = Session()
s2.new({"seed": 2, "seats": ["heuristic"] * 4})
for _ in range(10):
    s2.step_bot()
st, p = dispatch(s2, store, "GET", "/api/odds_position", {}, None)
assert st == 200 and p["available"], p
t = time.perf_counter()
o = merge_odds([odds_job({"pos": p["pos"], "part": 0, "parts": 1})])
T["odds"] = time.perf_counter() - t
assert o["n"] == 192 and o["wall"]["n"] == 256, o

t = time.perf_counter()
st, a = dispatch(None, None, "POST", "/api/analyze", {}, {"text": open("/site/game.xml").read()})
assert st == 200, a
assert all(r["known"] == 136 for r in a["games"][0]["rounds"]), "seed walls not complete"
T["analyze"] = time.perf_counter() - t

from mahjong_playground.web.review import review_task
s.load_replay({"mjlog": open("/site/game.xml").read()})
t = time.perf_counter()
st, rj = dispatch(s, store, "GET", "/api/review_jobs", {"seat": ["0"]}, None)
assert st == 200 and rj["jobs"], rj
T["review_screen"] = time.perf_counter() - t
t = time.perf_counter()
got = review_task(rj["jobs"][0])
assert got["id"] == rj["jobs"][0]["id"], got
T["review_job"] = time.perf_counter() - t
T["review_jobs"] = len(rj["jobs"])

st, e = dispatch(s, store, "GET", "/api/eloworld", {"mode": ["global"]}, None)
assert st == 200 and e["available"] and e["rows"], e
st, h = dispatch(s, store, "GET", "/api/eloworld", {"mode": ["h2h"]}, None)
assert st == 400 and "download the app" in h["error"], h
st, c = dispatch(None, None, "POST", "/api/analyze", {}, {"text": "d1qevh46mcid4gc9cop0"})
assert st == 400 and "rc.honk.li" in c["error"], c
json.dumps({k: round(v, 2) for k, v in T.items()})
`);
console.log("smoke ok", out, `(total ${((performance.now() - t0) / 1000).toFixed(1)} s)`);
