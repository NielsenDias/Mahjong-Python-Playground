# Website step 3: the playground on GitHub Pages — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A static website on GitHub Pages runs the playground in the visitor's browser
(Pyodide + the C++ core as WebAssembly): Play with rule bots, win odds and wall favour,
Analyze, replays, Results (global), with a link to the repository. It is published on
every merge to `main`.

**Architecture:**
- **Two transports for one GUI.**
  - The GUI's static files are shared with the local app; only `api()` changes transport. On the website it posts to a **game worker** running Pyodide, which calls `web/api.py: dispatch`.
  - **Odds workers** (a pool, `min(3, hardwareConcurrency - 1)`, at least 1) compute odds, wall favour and Analyze off the game worker. The page merges split odds results.
- **Website-only differences live in Python, switched on `sys.platform == "emscripten"`:**
  - results come from a committed snapshot;
  - Tenhou is fetched with a synchronous XHR (allowed in workers);
  - Riichi City shows the CityLogs guide;
  - network seats read "only in the downloadable app".
- **Build:** `site/build.py` assembles `_site/`. A Pages workflow builds the core wheel with `pyodide build`, runs a Node smoke test of the Python side in Pyodide, and deploys.

**Tech Stack:** Pyodide 0.29.5 (Python 3.13, Emscripten 4.0.9) from the jsDelivr CDN, Web Workers, vanilla JS, GitHub Actions (`actions/upload-pages-artifact`, `actions/deploy-pages`).

**Spec:** `docs/superpowers/specs/2026-12-21-website-design.md` ("Shape of the website", "What ships in the site", "Seats on the website", "Repository link", "Publishing", "Import by game ID"; order of work step 3).

## Global Constraints

- **One set of GUI files.** The local app keeps working exactly as now.
- **Same rules and engine everywhere:**
  - the website runs this repo's Python package and the C++ core built from `cpp/`;
  - Pyodide is pinned to **0.29.5**, both the CDN URL and the `pyodide xbuildenv` used to build the core.
- **No threads in the browser.** Python code paths used by the website call the core with `threads=1` and never start a thread pool.
- **Requests the website makes:**
  - The website calls no PyPI and no server of ours.
  - The `mahjong==2.3.0` wheel ships in the site.
  - Only game IDs leave the browser: Tenhou fetches go to `https://tenhou.net/0/log/?<id>`.
- **Not on the website** (anti-goals and non-goals): Mortal, `ckpt:` seats, training, head-to-head re-rating (message: "Head-to-head needs the full game data: download the app"), a relay server.
- **Repository link:** `https://github.com/NielsenDias/Mahjong-Python-Playground`.
- **Site URL:** `https://nielsendias.github.io/Mahjong-Python-Playground/`. Every GUI path must be relative.
- **Python ↔ C++ parity and lint rules** as in AGENTS.md. Module docstrings cite `(#129)`.
- **Commits:** messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Paths:** the site lives under `/Mahjong-Python-Playground/`. Any absolute `/…` path (CSS, JS, tile SVGs, the userscript link, fetches) breaks there. Test in Task 1.
2. **Odds on the website:**
   - they must never block the board: game requests answer while odds compute;
   - a stale odds answer for an earlier position must not overwrite a newer one;
   - test in Task 5 (JS unit test with fake workers).
3. **Analyze on the website:**
   - a Tenhou link works (sync XHR from the worker);
   - a Riichi City ID shows the CityLogs guide, not a network error;
   - a Mahjong Soul link shows the userscript help;
   - test in Task 2.
4. **First load:**
   - a visitor sees progress while Pyodide and the wheels download (about 12 MB);
   - a failure says what failed (old browser, network) instead of a blank page;
   - test in Task 5 (fake worker reports an error, and the page shows it).
5. **Results on the website:**
   - the global leaderboard loads from the snapshot;
   - choosing head-to-head shows the download-the-app message, not an error dump;
   - test in Task 2.

---

### Task 1: Relative paths and one `api()` for every request

**Files:**
- Modify: `src/mahjong_playground/web/static/index.html` (`href="/style.css"`, `src="/….js"`)
- Modify: `src/mahjong_playground/web/static/app.js` (tile `img.src`)
- Modify: `src/mahjong_playground/web/static/results.js` (the two direct `fetch` calls become `api()`)
- Test: `tests/test_web.py`

- [ ] **Step 1:** Write the failing test `test_static_paths_are_relative`.
  - No `src="/`, `href="/` or `` `/tiles `` in `index.html`/`*.js`.
  - No `fetch("/` in `results.js`.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Make every path relative, and route `results.js` through `api()`. `results.js` loads before `app.js`, so `api` must be defined at call time, not load time.
- [ ] **Step 4:** Run `pytest -q tests/test_web.py`. Expected: PASS, including `test_http_smoke`.
- [ ] **Step 5:** Commit: `GUI: relative paths, one api() for every request (#129)`.

### Task 2: Website behaviour in Python

**Files:**
- Modify: `src/mahjong_playground/web/results.py` (add `SnapshotStore`, `write_snapshot`, `H2H_WEB`)
- Create: `src/mahjong_playground/web/snapshot.py` (CLI `python -m mahjong_playground.web.snapshot SRC_DIR OUT_JSON`)
- Modify: `src/mahjong_playground/importers/fetch.py` (`http_get` on Emscripten; `CITYLOGS_GUIDE`)
- Modify: `src/mahjong_playground/web/seats.py` (`network_status` on Emscripten)
- Create: `site/data/eloworld.json` (committed snapshot)
- Test: `tests/test_site_python.py`

**Interfaces:**
- Produces `SnapshotStore(path: str)` with the same methods `api.py` uses on `ResultsStore`: `available()`, `bots()`, `ratings()`, `view(bots, mode)`, `path`.
  - `view(..., "h2h")` raises `ValueError(H2H_WEB)`.
  - `H2H_WEB = "Head-to-head needs the full game data: download the app from GitHub to re-rate any group of bots."`
- Produces `write_snapshot(src_dir: str, out: str) -> dict`. It copies `leaderboard`, `matrix` and `games` from `<src_dir>/summary.json`, and adds `"created"` (UTC date) and `"rules"` (`rules_key(DEFAULT_RULES)`).
- `fetch.http_get` on `sys.platform == "emscripten"`:
  - uses `js.XMLHttpRequest` synchronously: `open(…, False)`, `overrideMimeType("text/plain; charset=x-user-defined")`, response text back to bytes;
  - a non-200 status raises `urllib.error.HTTPError`.
- `fetch_record` for Riichi City on Emscripten raises `ImportError_(CITYLOGS_GUIDE)` without any request:
  - `CITYLOGS_GUIDE = "The website can't reach CityLogs directly. Open https://rc.honk.li/, paste the Riichi City log ID, press Submit, then copy the whole result here (or download the app, which fetches it for you)."`
- `seats.network_status(name)` on Emscripten returns `(False, "only in the downloadable app")`.

- [ ] **Step 1: Failing tests.**
  - `test_snapshot_round_trip(tmp_path)`:
    - build a tiny tournament folder the way `test_http_bots_and_eloworld` does, then `write_snapshot`;
    - `SnapshotStore(out).view(["random"], "global")` equals `ResultsStore(folder).view(["random"], "global")`, except for `"dir"`.
  - `test_snapshot_h2h_says_download`.
  - `test_dispatch_with_snapshot_store`: `dispatch(Session(), SnapshotStore(out), "GET", "/api/eloworld", {"mode": ["h2h"]}, None)` gives `(400, {"error": H2H_WEB})`.
  - `test_browser_riichicity_shows_guide(monkeypatch)`: set `fetch.sys.platform` to `"emscripten"`; `fetch_record` raises with "rc.honk.li", and the getter is never called.
  - `test_browser_network_seats_say_app(monkeypatch)`.
  - `test_committed_snapshot_is_current_rules`: `site/data/eloworld.json` exists, its `rules == rules_key(DEFAULT_RULES)`, and its leaderboard is non-empty.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
  - Write `site/data/eloworld.json` with `python -m mahjong_playground.web.snapshot eloworld/full site/data/eloworld.json`.
  - `http_get`'s Emscripten branch is not exercised by CPython tests; the Node smoke test (Task 4) covers the import path.
- [ ] **Step 4:** Tests pass. Then commit: `Website: results snapshot, browser fetch, CityLogs guide (#129)`.

### Task 3: Odds as a pure function of a JSON position

**Files:**
- Modify: `src/mahjong_playground/web/server.py` (`Session.odds_view` delegates)
- Create: `src/mahjong_playground/web/odds_job.py`
- Modify: `src/mahjong_playground/web/api.py` (`GET /api/odds_position`)
- Test: `tests/test_site_python.py`

**Interfaces:**
- Produces `position_json(pos: dict) -> dict`: `pos` with `rules` replaced by `rules_to_dict(rules)`.
- Produces `odds_job(job: dict) -> dict`.
  - `job = {"pos": position_json, "part": int, "parts": int}` computes this part's share of the live odds and wall favour.
  - Live: `n = ceil(192 / parts)`, seed `len(actions) * parts + part`, `threads=1`. Wall: `n = ceil(256 / parts)`, same seed rule, `reshuffle=False, eps=0.1, full_game=False`.
  - Returns raw sums weighted by `n`.
- Produces `merge_odds(parts: list[dict]) -> dict`: the same shape `Session.odds_view` returns today (`available`, `hidden`, `n`, `first`, `win`, `draw`, `deal_in`, `avg_rank`, `wall{win,draw,n}`).
- `GET /api/odds_position` returns `{"available": False}` or `{"available": True, "key": [round_wind, dealer, honba, n_actions, hash(wall)], "pos": position_json}`.
- The local app keeps `/api/odds` as is.

- [ ] **Step 1: Failing tests.**
  - `test_odds_job_single_part_matches_session` (needs core): `merge_odds([odds_job({"pos": pj, "part": 0, "parts": 1})])["win"]` equals `odds.compute(pos, n=192, seed=len(actions), threads=1)["win"]`.
  - `test_merge_weights_by_n`: two fake parts give an n-weighted mean.
  - `test_odds_position_route_is_json`: `json.dumps` of the dispatch result works, and a round-trip through `rules_from_dict` gives equal rules.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -q tests/test_site_python.py tests/test_odds.py tests/test_web.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `Website: odds as jobs that split over workers (#129)`.

### Task 4: Site runtime, build script and Node smoke test

**Files:**
- Create: `site/worker.js` (one script, role from the first message: `"game"` or `"odds"`)
- Create: `site/web.js` (transport, worker pool, loading screen, header banner)
- Create: `site/build.py` (assemble `_site/`)
- Create: `site/smoke.mjs` (Node: Python side in Pyodide)
- Create: `site/README.md` (how to build and test locally)
- Test: `tests/test_site_build.py` (build with dummy wheels)

**Interfaces:**
- **`site/build.py`:** `build(out: Path, core_wheel: Path, pkg_wheel: Path, mahjong_wheel: Path, tables: Path) -> None`, plus a CLI with the same flags. It:
  - copies `web/static/*`;
  - writes `index.html` with a `<script>` defining `window.PLAYGROUND_WEB = {pyodide: "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/", wheels: [...relative names], tables: "tables_v3.pkl", repo: "<repo url>"}`, then `<script src="web.js">`, before `app.js`;
  - copies `site/web.js`, `site/worker.js`, the wheels, the tables and `site/data/eloworld.json`;
  - writes `.nojekyll`.
- **`site/worker.js` protocol:**
  - `{type: "init", role, config}` → `{type: "ready"}` or `{type: "error", message}`, plus `{type: "progress", text}` while loading.
  - Then `{id, type: "api", method, path, query, body}` → `{id, status, body}`, and `{id, type: "odds", job}` → `{id, result}`.
  - The game worker builds `Session()` and `SnapshotStore("eloworld.json")` (fetched into the Pyodide FS) and calls `dispatch`.
  - The tables are written to `MAHJONG_PLAYGROUND_CACHE=/cache` before the first import.
- **`site/web.js`:**
  - defines `window.PlaygroundWeb.api(path, body) -> Promise<json>`;
  - `app.js`'s `api()` uses it when `window.PLAYGROUND_WEB` is set, and keeps `fetch` otherwise;
  - `/api/odds` becomes `/api/odds_position`, then one `odds` job per odds worker, merged with the same rule as `merge_odds`, ported to JS;
  - answers for a `key` other than the latest requested one are dropped;
  - `/api/analyze` goes to an odds worker, so the game worker stays free;
  - shows a loading overlay with progress, and an error panel naming what failed;
  - adds the slim header "Mahjong Playground in your browser · Full version on GitHub" with an About note on what the full version adds (Mortal, training, tournaments, head-to-head results).
- **`site/smoke.mjs`:** loads Pyodide 0.29.5 from `node_modules`, installs the built wheels from `_site/`, and runs a Python script. The script:
  - sets the tables cache;
  - plays a full game with `dispatch` (`/api/new` with four heuristic seats, `/api/step` until over);
  - runs one `odds_job`;
  - runs `analyze` on `tests/data/mjlog/2026122000gm-00a9-0000-40448f13.xml` (complete walls, `known == 136`);
  - checks `/api/eloworld?mode=global` from the snapshot.
  - It exits non-zero on any failure.
- **JS unit test** (`site/web.test.mjs`, run with `node --test`), with fake workers:
  - odds merge;
  - a stale key is dropped;
  - analyze goes to the odds pool;
  - a worker error shows in the error panel's text.

- [ ] **Step 1: Failing tests.**
  - `tests/test_site_build.py::test_build_layout(tmp_path)`, with dummy wheel and tables files: `index.html` has `PLAYGROUND_WEB` before `app.js`, and all listed files exist with a `.nojekyll`.
  - `site/web.test.mjs` as above.
- [ ] **Step 2:** Run `pytest -q tests/test_site_build.py` and `node --test site/`. Expected: FAIL.
- [ ] **Step 3:** Implement `build.py`, `worker.js`, `web.js`, `smoke.mjs` and the `app.js` hook.
- [ ] **Step 4:** Both tests pass.
- [ ] **Step 5: Real build and smoke test locally.**
  - Build the core wheel with the spike toolchain (`docs/agents/workflows.md`), the package wheel with `uv build --wheel`, and `mahjong==2.3.0` with `uv pip download`-equivalent (`pip download mahjong==2.3.0 --no-deps -d …`).
  - Build the tables with `MAHJONG_PLAYGROUND_CACHE=… python -c "import mahjong_playground.tables"`.
  - Run `python site/build.py …`, then `node site/smoke.mjs _site`. Expected: "smoke ok" with the timings printed.
- [ ] **Step 6:** Commit: `Website: browser runtime, build script, smoke test (#129)`.

### Task 5: Publish on GitHub Pages, docs

**Files:**
- Create: `.github/workflows/pages.yml`
- Modify: `.github/workflows/ci.yml` (run `node --test site/`)
- Modify: `README.md` (a "Website" section: what runs there, what needs the app, how it is built), `AGENTS.md` (Front ends row, a commands line), `docs/agents/codebase-map.md` (`site/`), `docs/agents/workflows.md` (the snapshot refresh)

**`pages.yml`:**
- runs on push to `main` and `workflow_dispatch`, with `permissions: pages: write, id-token: write, contents: read` and `concurrency: pages`;
- one build job on ubuntu with Python 3.13, which:
  - caches `~/.cache/pyodide-build`;
  - runs `pip install pyodide-build==0.39.4`, `pyodide xbuildenv install 0.29.5`, `pyodide xbuildenv install-emscripten`;
  - sources `emsdk_env.sh`, then runs `pyodide build -o dist cpp`;
  - builds the package wheel, downloads the `mahjong` wheel and builds the tables;
  - runs `site/build.py`;
  - sets up Node 22, runs `npm i pyodide@0.29.5` in a temp dir, and runs `node site/smoke.mjs _site`;
  - uploads with `actions/upload-pages-artifact`;
- a deploy job runs `actions/deploy-pages`.

- [ ] **Step 1:** Write the workflow and docs. Check: `python -c "import yaml; yaml.safe_load(open('.github/workflows/pages.yml'))"` passes, and `pytest -q` and the ruff checks are green.
- [ ] **Step 2:** Commit: `Website: publish on GitHub Pages (#129)`.
- [ ] **Step 3:** After merge, check:
  - the Pages run is green (`gh run list --workflow pages.yml`);
  - `curl -sI https://nielsendias.github.io/Mahjong-Python-Playground/` returns 200, and the page contains `PLAYGROUND_WEB`.

## Self-review notes

- **Spec coverage:**
  - Shape (game and odds workers, merged odds): Tasks 3–4.
  - What ships (wheels, tables, snapshot, CDN pin): Tasks 2 and 4.
  - Seats on the website (no ckpt or Mortal): Task 2.
  - Repository link and About: Task 4.
  - Publishing and CI smoke: Task 5.
  - Import by game ID on the website (Tenhou direct, CityLogs guide, Mahjong Soul help): Task 2.
- **Deferred by the spec's order:** the BC network seat (step 4), rooms (step 5), cheat flagging (step 6), and the precomputed fair-deal null. The spec leaves that last one to the builder; the null computes once per page in an odds worker, ~2 s.
