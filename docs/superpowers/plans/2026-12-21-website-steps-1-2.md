# Website steps 1–2: browser-safe core and import by game ID — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the code ready to run in the browser (with the local app unchanged), and let
Analyze and the replay loader take a Tenhou, Riichi City or Mahjong Soul link or ID
directly. Tenhou games get complete walls from Tenhou's shuffle seed.

**Architecture:**
- Step 1 makes four changes:
  - The C++ core builds under Emscripten: no `Threads`, and `threads` is clamped to 1.
  - `favour` gets a serial path.
  - The HTTP routing moves into `web/api.py: dispatch()`, so a browser worker can call the same code.
  - `Session.view()` takes a viewer seat.
- Step 2 does three things:
  - Adds a Tenhou mjlog XML importer. It converts to a tenhou.net/6 dict, reuses `import_tenhou6`, and swaps in the seed-built walls.
  - Adds a game-reference parser and fetcher: Tenhou direct, Riichi City through CityLogs, Mahjong Soul through the helper bookmark.
  - Wires both into Analyze, the replay loader and `mahjong-import`.

**Tech Stack:** Python 3.11+, stdlib `urllib`, `xml.etree`, `hashlib`; C++20 / CMake; vanilla JS GUI.

**Spec:** `docs/superpowers/specs/2026-12-21-website-design.md` (sections "Design", "Import by game ID", "Order of work" 1–2).

## Global Constraints

- **Python ↔ C++ parity:** `tests/test_native.py` passes. The local app's behaviour is unchanged.
- **Network use in tests:**
  - Tests never touch the network; fetchers are injected or monkeypatched.
  - Fixtures are saved files under `tests/data/mjlog/`.
- **Data sent out:** only the game ID goes to the game's own site or to CityLogs (`https://rc.honk.li/api/log`, form field `log_id`). Use `--form-string` style encoding, and no user details in headers (the User-Agent is `mahjong-playground`).
- **Riichi City IDs** are 20 chars; drop a trailing `@N`.
- **Tenhou URL** is `https://tenhou.net/0/log/?<id>`.
- **Mahjong Soul IDs:** the replay ID is the part of `paipu=` before `_`.
- **Tenhou seed algorithm:** exactly as in the spec. MT19937 `init_by_array` over the 624 seed words. Per round, 288 outputs and SHA-512 over 9 blocks of 32 little-endian words give `rnd` (144 words). Then:
  - `yama = 0..135`, and for `i < 135` swap `yama[i]` with `yama[i + rnd[i] % (136-i)]`.
  - Dice are `rnd[135] % 6`, `rnd[136] % 6`.
  - Deal from `yama[135]` downwards, 4-4-4-1, starting with the dealer.
  - The first dora indicator is `yama[5]`.
- **Tile ids:** Tenhou tile ids are the engine's tile ids (`id // 4` = type, red fives 16/52/88).
- **Lint:** ruff (line length 100). Module docstrings cite `(#129)`.
- **Commits:** messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Pasted references:**
   - A Tenhou link with extra query parts (`&tw=2`, `#…`) or a bare ID must import the game. Test in Task 7.
   - A Mahjong Soul link pasted where the local app can't fetch it must show the bookmark instructions, not "could not detect the format". Test in Task 7.
2. **Network failure** (offline, timeout, HTTP 404/500, a CityLogs error body): Analyze must show a clear message naming the site, not a 500 or a traceback. Test in Task 7.
3. **A seed that doesn't match the record:** reject with a clear message. This happens when Tenhou changes the algorithm, or with a tampered file. Never silently analyze a wrong wall. Test in Task 6.
4. **Old Tenhou logs without `<SHUFFLE>`** (2009 era) still import, with partly known walls. Test in Task 6.
5. **Rounds with kans:** the rinshan and extra dora positions from the seed wall must match what the record shows. Test in Task 6 with a kan fixture.

---

## Step 1: browser-safe core and API split

### Task 1: C++ core builds for the browser

**Files:**
- Modify: `cpp/CMakeLists.txt`
- Modify: `cpp/src/odds.cpp` (the `threads = std::max(...)` line, ~111)
- Modify: `docs/agents/workflows.md` (a short "build the core for the browser" note)

**Interfaces:** Produces the CMake option and clamp that Task 3 of the website plan relies on. No Python API change.

- [ ] **Step 1:** In `CMakeLists.txt`:
  - Add `set(CMAKE_CXX_SCAN_FOR_MODULES OFF)` after `CMAKE_CXX_STANDARD_REQUIRED`.
  - Wrap `find_package(Threads)` and `target_link_libraries(... Threads::Threads)` in `if(NOT EMSCRIPTEN) … endif()`.
- [ ] **Step 2:** In `odds()`, add `#ifdef __EMSCRIPTEN__ threads = 1; #endif` before the clamp line.
- [ ] **Step 3:** Rebuild and run parity:
  - Run `pip install ./cpp && pytest -q tests/test_native.py tests/test_odds.py tests/test_favour.py`.
  - Expected: all pass.
- [ ] **Step 4:** Check the browser build with the spike toolchain:
  - Run `cd ~/Documents/git/wasm-spike && . .venv/bin/activate && source ~/.cache/pyodide-build/.pyodide-xbuildenv-*/0.29.5/emsdk/emsdk_env.sh && pyodide build -o dist /home/dias/Documents/git/Mahjong-Python-Playground/cpp`.
  - Expected: a `*pyemscripten_2025_0_wasm32.whl` in `dist/`.
  - Then run `node run.mjs t4.py`. Expected: `threads 1/2/4` all succeed with identical numbers. Point `run.mjs` at the new wheel if its name changed.
- [ ] **Step 5:** Add the workflows note, then commit: `Core: build under Emscripten (no threads) (#129)`.

### Task 2: `favour` without a thread pool when `threads == 1`

**Files:**
- Modify: `src/mahjong_playground/favour.py` (`round_favour`)
- Test: `tests/test_favour.py`

- [ ] **Step 1: Failing test.**

```python
def test_round_favour_single_thread_needs_no_pool(monkeypatch):
    # Pyodide can't start threads; threads=1 must not create an executor
    setup, known = _partial_round()  # existing helper or a tenhou6 fixture round
    want = favour.round_favour(setup, RuleConfig(), known, seed=3, threads=4)

    def boom(*a, **k):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(favour, "ThreadPoolExecutor", boom)
    got = favour.round_favour(setup, RuleConfig(), known, seed=3, threads=1)
    assert got == want
```

Skip with `native.available()` like the other favour tests.

- [ ] **Step 2:** Run `pytest -q tests/test_favour.py -k single_thread`. Expected: FAIL with RuntimeError.
- [ ] **Step 3:** When `threads <= 1`, use `results = [one(i) for i in range(FILLS)]`.
- [ ] **Step 4:** The test passes, then commit `Favour: serial path for one thread (#129)`.

### Task 3: `web/api.py dispatch` and `Session.view(viewer)`

**Files:**
- Create: `src/mahjong_playground/web/api.py`
- Modify: `src/mahjong_playground/web/server.py` (`Handler.do_GET/do_POST` call `dispatch`; `Session.view`)
- Test: `tests/test_web.py`

**Interfaces:**
- Produces `dispatch(session: Session, store: ResultsStore | None, method: str, path: str, query: dict[str, list[str]], body: dict | None) -> tuple[int, object]`.
  - It returns `(status, json-able)` for every `/api/*` route now in `Handler`.
  - It returns `(404, {"error": "unknown endpoint"})` otherwise.
  - Static files stay in `Handler`.
  - Locking stays the caller's job for HTTP: `dispatch` takes the session's locks exactly as `Handler` does now.
- Produces `Session.view(viewer: int | None = None) -> dict`. `None` means today's behaviour (first human). `"viewer"` and `state_view` use the given seat.

- [ ] **Step 1: Failing tests.**
  - `test_dispatch_matches_http`: run the same sequence through `dispatch` and through the HTTP server: `new`, `step` ×3, `state`, `bots`, `eloworld`, `analyze` with an engine wall, and an unknown path. Assert the same status codes and JSON for all.
  - `test_view_for_a_given_seat`: a table with seats `["human","human","heuristic","heuristic"]`. `view(1)["viewer"] == 1`, and seat 0's concealed hand is hidden in `view(1)["state"]` when `reveal` is False.
- [ ] **Step 2:** Run them. Expected: ImportError / TypeError.
- [ ] **Step 3:** Move the routing out of `Handler` into `dispatch`. Keep error mapping identical: ValueError/KeyError/TypeError give 400, and analyze runs outside the session lock. `Handler` becomes parse request → `dispatch` → `_json`.
- [ ] **Step 4:** Add the `viewer` parameter to `Session.view`.
- [ ] **Step 5:** Run `pytest -q tests/test_web.py tests/test_analyze.py tests/test_odds.py`. Expected: all pass.
- [ ] **Step 6:** Update the GUI row in `docs/agents/codebase-map.md`, then commit `GUI: API routing as a plain function (#129)`.

## Step 2: import by game ID

### Task 4: Tenhou fixtures

**Files:** Create `tests/data/mjlog/` with 3–4 saved mjlogs (`<id>.xml`) and a `README.md` naming their source.

- [ ] **Step 1:** Fetch recent Houou IDs from the public list:
  - `https://tenhou.net/sc/raw/list.cgi` names files; `scc<YYYYMMDDHH>.html.gz` holds `log=<id>` lines.
  - Download each mjlog with `curl https://tenhou.net/0/log/?<id>`.
- [ ] **Step 2:** Keep logs that between them have:
  - a chi, a pon, a daiminkan or ankan, and a kakan;
  - a riichi;
  - a ron and a tsumo;
  - an exhaustive draw;
  - one round with a double ron, if one turns up within ~30 logs (else note its absence in the README).
  - Also keep `2009022011gm-00a9-0000-d7935c6d` (no `<SHUFFLE>`).
- [ ] **Step 3:** Commit `Tests: Tenhou mjlog fixtures (#129)`.

### Task 5: Tenhou walls from the shuffle seed

**Files:**
- Create: `src/mahjong_playground/importers/tenhou_wall.py`
- Test: `tests/test_tenhou_wall.py`

**Interfaces:**
- Produces `seed_walls(seed: str, n: int) -> list[tuple[list[int], tuple[int, int]]]`.
  - `seed` is the text after `mt19937ar-sha512-n288-base64,`.
  - Returns `(yama, dice)` per round; dice are 0-based, as in INIT's seed field.
- Produces `yama_to_engine(yama: list[int], dealer: int, rinshan: tuple[int, ...] = RINSHAN_ORDER) -> list[int]`. It maps to engine layout:
  - Seat `p` (absolute) gets its 13 dealt tiles at `13p…`, in deal order.
  - `wall[52+i] = yama[83-i]` for the live wall.
  - Dora indicators `yama[5], yama[7], …` at `DORA_INDICATORS`; ura `yama[4], yama[6], …` at `URA_INDICATORS`.
  - Rinshan `yama[RINSHAN_ORDER[k]]` at `RINSHAN[k]`.
- `RINSHAN_ORDER` is a module constant of four indices into `yama[0:4]`, found in Step 4.

- [ ] **Step 1: Failing tests.**
  - `test_seed_rebuilds_every_dealt_hand`: for each fixture with SHUFFLE and each INIT, the `sorted(hai{p})` values equal the sorted 13 tiles `yama_to_engine` puts at seat p. The `INIT seed` dice fields equal `dice`, and its dora field equals `yama[5]`.
  - `test_mt19937_reference`: `MT([0x123, 0x234, 0x345, 0x456])` gives first output `1067595299` (the mt19937ar.c reference vector).
- [ ] **Step 2:** Run. Expected: ImportError.
- [ ] **Step 3:** Implement a pure-Python MT19937 with `init_by_array` (it may stay a private class), plus `seed_walls` and `yama_to_engine`. The working spike is in `~/Documents/git/wasm-spike/tenhou/wall.py`.
- [ ] **Step 4:** Pin `RINSHAN_ORDER`. In the kan fixture, the tile drawn right after the kan (the T/U/V/W after the N element) must equal `yama[RINSHAN_ORDER[0]]`. Try `(0,1,2,3)`, `(1,0,3,2)` and their variants until every kan in the fixtures matches. Write `test_rinshan_order_matches_recorded_kans`.
- [ ] **Step 5:** Tests pass, then commit `Import: Tenhou walls from the shuffle seed (#129)`.

### Task 6: mjlog importer

**Files:**
- Create: `src/mahjong_playground/importers/mjlog.py`
- Modify: `src/mahjong_playground/importers/tenhou6.py` (`import_tenhou6` gains `walls`)
- Modify: `src/mahjong_playground/importers/__init__.py` (export), `importers/__main__.py` (accept `.xml` / mjlog)
- Test: `tests/test_mjlog.py`

**Interfaces:**
- Consumes `seed_walls`, `yama_to_engine` (Task 5).
- Produces `mjlog_to_tenhou6(xml: str) -> tuple[dict, str | None]`. Returns the tenhou.net/6 record (`log`, `name`, `rule`, `title`, `ref`) and the seed text, or `None` when there's no SHUFFLE.
- Produces `import_mjlog(xml: str, rules: RuleConfig | None = None) -> ImportResult`.
  - With a seed, `known` is all True and `log.source["wall"] == "tenhou-seed"`.
  - Without a seed, it behaves exactly like `import_tenhou6` on the converted record.
- Produces `import_tenhou6(record, rules=None, walls: list[list[int]] | None = None)`. When given, `walls[i]` replaces round i's built wall. Every position the record shows must hold the same tile type and red flag in both walls, else `ImportError_("round E1-0: the shuffle seed does not match the record")`.

- [ ] **Step 1: Failing tests.**
  - `test_every_fixture_imports_without_warnings`.
  - `test_seed_walls_are_complete`: `all(all(k) for k in r.known)`.
  - `test_mjlog_matches_its_tenhou6_conversion`: the same actions as `import_tenhou6(mjlog_to_tenhou6(x)[0])`.
  - `test_seed_mismatch_is_refused`: swap two tiles in a fixture's first `hai0` and expect `ImportError_` with "shuffle seed".
  - `test_old_log_without_shuffle_imports_partly_known`.
  - `test_result_deltas_match`: no score warnings on any fixture.
- [ ] **Step 2:** Run. Expected: ImportError.
- [ ] **Step 3:** Implement the converter. Read with `xml.etree.ElementTree`; names in `UN` are URL-encoded (`urllib.parse.unquote`).
  - **Tile codes:** tenhou6 codes come from ids: `type = id // 4`; suits m/p/s map to 11–19, 21–29, 31–39; honors to 41–47; red ids 16/52/88 become 51/52/53.
  - **Draws and discards:** `T/U/V/W<id>` are draws of seats 0–3, `D/E/F/G<id>` are discards. A discard equal to the last draw is tsumogiri (60).
  - **Riichi:** `REACH step=1` marks the next discard `r`. `step=2` (stick paid) needs no output.
  - **Calls:** decode `N m=` with Tenhou's standard meld bit layout:
    - chi: bit 2;
    - pon: bit 3;
    - kakan: bit 4;
    - otherwise kan: daiminkan when called from another seat, ankan when from self;
    - the source seat is `m & 3`.
    - Emit the tenhou6 call strings `parse_take_call` / `parse_discard_str` expect (see `tenhou6.py` docstring).
  - **Results:** `AGARI` gives `who`, `fromWho`, and `sc` pairs (score, delta ×100); it becomes `["和了", deltas, [who, from, who, ""]]` per winner. `RYUUKYOKU` gives `["流局", deltas]` (or its `type` name).
  - **Dora:** `DORA hai=` adds an indicator. Ura comes from `AGARI doraHaiUra`.
  - **Rule:** `GO type` bit flags give the hanchan/tonpuu and aka settings that `infer_rules` reads from `rule.disp` / `rule.aka`.
  - **Walls:** `import_mjlog` builds walls with `yama_to_engine(yama, dealer)` per INIT and calls `import_tenhou6(..., walls=...)`.
- [ ] **Step 4:** Tests pass, then run the whole importer suite: `pytest -q tests/test_import.py tests/test_mjlog.py`.
- [ ] **Step 5:** Commit `Import: Tenhou mjlog XML with complete walls (#129)`.

### Task 7: Game references and fetching

**Files:**
- Create: `src/mahjong_playground/importers/fetch.py`
- Test: `tests/test_fetch.py`

**Interfaces:**
- Produces `GameRef = NamedTuple(client: str, id: str)` with client in `"tenhou" | "riichicity" | "majsoul"`.
- Produces `parse_ref(text: str) -> GameRef | None`. It accepts a URL or a bare ID, and is `None` for anything else, including pasted JSON. Patterns:
  - Tenhou: `\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{8}`, found anywhere in the text (`log=` URLs).
  - Riichi City: exactly 20 chars `[0-9a-v]`, optionally followed by `@\d+`.
  - Mahjong Soul: `paipu=` URLs, or bare `\d{6}-[0-9a-f-]{36}(_a\d+)?`.
- Produces `fetch_record(ref: GameRef, get: Callable[[str, bytes | None], bytes] = http_get, timeout: float = 20) -> tuple[str, str]`.
  - Returns `(format, text)`: Tenhou gives `("mjlog", xml)`, Riichi City gives `("tenhou6", json)`.
  - Mahjong Soul raises `ImportError_(MAJSOUL_HELP)`.
  - Network or HTTP errors and CityLogs `{"errors": …}` bodies raise `ImportError_("could not get the game from <site>: <reason>")`.
- Produces `MAJSOUL_HELP`: the copy telling the user to open the replay in Mahjong Soul (logged in), click the "Send to Mahjong Playground" bookmark (see the Analyze tab), and paste the saved file.
- `http_get(url, data)`: a urllib POST when `data` is given, else GET. `User-Agent: mahjong-playground`.

- [ ] **Step 1: Failing tests.**
  - `test_parse_ref` is parametrized:
    - `https://tenhou.net/0/?log=2026122000gm-00a9-0000-40448f13&tw=2` → tenhou;
    - the bare Tenhou ID → tenhou;
    - `d1qevh46mcid4gc9cop0@1` → `("riichicity","d1qevh46mcid4gc9cop0")`;
    - `https://mahjongsoul.game.yo-star.com/?paipu=240917-b1185045-5828-4dc1-92ae-b7389efc18eb_a829350868` → `("majsoul","240917-b1185045-5828-4dc1-92ae-b7389efc18eb")`;
    - `{"log": []}` → None;
    - `[1,2,3]` → None.
  - `test_fetch_tenhou_uses_log_url`: a fake `get` records the URL `https://tenhou.net/0/log/?2026122000gm-00a9-0000-40448f13` and returns fixture bytes.
  - `test_fetch_riichicity_posts_log_id`: URL `https://rc.honk.li/api/log`, body `log_id=d1qevh46mcid4gc9cop0`.
  - `test_fetch_errors_name_the_site`: the fake raises `URLError` → message contains "tenhou.net". A CityLogs `{"errors":{"log_id":["…"]}}` body → message contains "CityLogs".
  - `test_majsoul_explains_the_bookmark`: `ImportError_` whose text contains "bookmark".
- [ ] **Step 2:** Run. Expected: ImportError.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests pass, then commit `Import: fetch games by link or ID (#129)`.

### Task 8: Analyze, replay loader and CLI take links and mjlogs

**Files:**
- Modify: `src/mahjong_playground/web/analyze.py` (`_detect`, `_load`)
- Modify: `src/mahjong_playground/web/server.py` (`Session.load_replay`)
- Modify: `src/mahjong_playground/importers/__main__.py`
- Modify: `src/mahjong_playground/web/static/analyze.js`, `index.html`, `style.css`
- Test: `tests/test_analyze.py`, `tests/test_web.py`
- Docs: `README.md` (Analyze bullet + "Importing games" section), `AGENTS.md` Interop row, `docs/agents/codebase-map.md`

**Interfaces:**
- Consumes `parse_ref`, `fetch_record`, `MAJSOUL_HELP` (Task 7) and `import_mjlog` (Task 6).
- `analyze(text, opts)` works in this order:
  - If `parse_ref(text)` matches, call `analyze._fetch(ref)`, a module-level alias of `fetch_record` that tests monkeypatch.
  - Text starting with `<mjloggm` is format `"mjlog"`.
  - Otherwise detection is as today.
  - Rounds from a seed wall report `known == 136` and get full-wall favour.
  - The result gains `"source": {"client": ..., "id": ...}` when fetched.
- `Session.load_replay` accepts the same three inputs: a ref, mjlog XML (`{"mjlog": "<xml>"}` or the raw string), or today's formats.

- [ ] **Step 1: Failing tests.**
  - `test_analyze_tenhou_link_fetches_and_uses_seed_walls`: monkeypatch `_fetch` to return a fixture. Every round has `known == 136`, and `favour["n"] == 256` (the full-wall path).
  - `test_analyze_pasted_mjlog_xml`.
  - `test_analyze_majsoul_link_explains_bookmark`: ValueError with "bookmark".
  - `test_analyze_fetch_failure_is_a_400`: through `dispatch`, status 400 with "tenhou.net" in the error.
  - `test_replay_loads_a_tenhou_link` (monkeypatched).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the Python side.
- [ ] **Step 4: GUI.**
  - The Analyze input label becomes "Paste a game link or ID (Tenhou, Riichi City, Mahjong Soul), a log, or a wall".
  - Add a "Mahjong Soul" help box. It holds a draggable link "Send to Mahjong Playground", whose `href` is built at load time as `"javascript:" + encodeURIComponent(<majsoul-helper.js text without comment lines>)`. It also has three lines of instructions:
    1. Drag the link to the bookmarks bar.
    2. Open the replay in Mahjong Soul, logged in, and click it.
    3. Paste or drop the saved file here.
  - The textarea accepts a dropped `.json` / `.xml` file (read as text).
  - Rounds with `known == 136` from a Tenhou seed show "complete wall (Tenhou shuffle seed)".
  - The replay-load box gets the same link/ID support (it posts the text; the server decides).
- [ ] **Step 5:**
  - Run `pytest -q`. Expected: all pass.
  - Run `ruff check . && ruff format --check .` and `node --check` on the changed JS.
- [ ] **Step 6: Manual check** in `mahjong-gui`:
  - Paste `https://tenhou.net/0/?log=2026122000gm-00a9-0000-40448f13`, then `d1qevh46mcid4gc9cop0@1`, then the Mahjong Soul link.
  - Expected: two analyses and the bookmark instructions.
- [ ] **Step 7:** Update the docs, then commit `Analyze: paste a game link or ID (#129)`.

### Task 9 (blocked on the owner's first record): Mahjong Soul record importer

Starts when the owner sends a `majsoul-<uuid>.json` saved by the bookmark. Plan this task
then, against the real record:
- `importers/majsoul.py` reads `rounds[]` (`RecordNewRound`, `RecordDiscardTile`, `RecordDealTile`, `RecordChiPengGang`, `RecordAnGangAddGang`, `RecordHule`, `RecordNoTile`, `RecordLiuJu`).
- The full wall comes from `RecordNewRound.paishan` via `importers/paishan.py`.
- `importers/paishan.py`'s order gets verified, flipping `MAJSOUL_VERIFIED`.
- A test checks that the md5 of `paishan` equals `RecordNewRound.md5`.
- Analyze detects `"format": "majsoul-record"`.

---

## Self-review notes

- Spec coverage:
  - "Import by game ID": Tenhou (Tasks 4–6, 8), Riichi City (7–8), Mahjong Soul bookmark (8, plus the helper already committed), record importer (9, blocked).
  - "One input box": Task 8. The website guide for clients the browser can't fetch lands with the website plan (step 3), as the spec says.
  - Step 1 of the spec: Tasks 1–3.
- Out of scope here, by the spec's order of work: room visibility rules (odds toggle, hidden seed for guests). They go to the rooms plan; `view(viewer)` is their hook.
