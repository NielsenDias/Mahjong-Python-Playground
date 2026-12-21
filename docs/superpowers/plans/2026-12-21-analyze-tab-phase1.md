# Analyze tab, phase 1 (favourability) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A third GUI tab, **Analyze**: paste a wall or one or more game logs, see per-round,
per-seat favourability, per-game totals and a per-account fair-deal test.

**Architecture:** Importers return which wall positions the log really shows (a known-mask).
A pure-Python `favour.py` turns a (possibly partial) wall into "wall favours" numbers by
filling unknown positions randomly and running the existing native playouts
(`odds.compute(reshuffle=False, eps=0.1, full_game=False)`). `web/analyze.py` detects the
pasted format, runs the analysis and returns one JSON; `/api/analyze` serves it and
`static/analyze.js` draws it. Phases 2–5 (cheat detection) get their own plans.

**Tech Stack:** Python 3.11+, the C++ core via `native`/`odds` (already built), vanilla JS
in the existing static GUI, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-21-analysis-tab-design.md`

## Global Constraints

- Work in `/home/dias/Documents/git/mpp-analyze` (branch `analyze-tab`, stacked on
  `gui-odds-always`, PR #131). The venv's editable install points at the main checkout,
  so run everything with `PYTHONPATH=src` (e.g. `PYTHONPATH=src ../Mahjong-Python-Playground/.venv/bin/pytest -q tests/test_x.py`).
- No engine, C++ or `RuleConfig` change in this phase (spec: "no new C++ mode is needed").
- Analyses read full engine state offline; observations and agents are untouched.
- ruff `E,F,W,I,B,UP,SIM,PERF`, line length 100; module docstrings cite `(#132)` (the
  phase-1 issue, filed in Task 1).
- Wording on the tab: "favours", "unusual", "by chance"; never "cheater" (spec, Non-goals).
- Default bare-wall context: East 1, dealer seat 0, 25,000 each, honba 0, sticks 0.
- Random fills: 32 fills × 8 playouts per round when the wall is partial; a complete wall
  uses one call with 256 playouts (same as the Play tab's Wall favours).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisions this plan adds (beyond the spec)

- **Fair-deal test uses starting hands.** The spec's cross-game p-value compared total wall
  favour against random walls. For logs most of the wall is unknown, and the null would
  need the same fill procedure per round (thousands of playouts per round). Starting
  hands are fully known in every log, so the per-account test is on **starting shanten**
  (lower is better) against fair shuffles: exact enough, cheap, and it is exactly where a
  rigged deal would show. Mean wall favour is shown next to it without a p-value.
- **Mahjong Soul wall order** is coded as a physical-wall reading, isolated in one table
  in `importers/paishan.py`, and marked unverified in the UI until a real record checks it:
  `paishan[0:52]` dealt 4-4-4 then 1 each starting with the dealer, `paishan[52:122]`
  the live wall in draw order, `paishan[122:136]` the dead wall as 7 stacks (top, bottom)
  from the far end: rinshan draws are `dead[12], dead[13], dead[10], dead[11]`, dora
  indicator *i* is `dead[8 - 2i]`, ura *i* is `dead[9 - 2i]`. A second order,
  "this engine", takes the string in our layout as-is.
- **Format detection** (in order): JSON list of 136 ints → our wall; JSON object with a
  `log` list → tenhou.net/6; JSON list of such objects, or several JSON objects pasted
  one after another → several tenhou.net/6 games; JSON object with `actions`+`rounds`
  → playground log; JSON lines / list of dicts with `type` → mjai; otherwise a tile
  string of exactly 136 tiles → wall in the chosen order (default Mahjong Soul).

## Review Focus

1. **Pasting garbage or a truncated log** → a readable error line on the tab, HTTP 400,
   never a 500 or a hung request. (Task 4 test `test_analyze_rejects_garbage`.)
2. **A tile string that is not a full wall** (135 tiles, a fifth copy, `0z`) → error that
   says what is wrong and how many tiles were read. (Task 2 test.)
3. **A game that ends in an early ron** (few draws known) → favourability still computed,
   with the known-tile count shown low. (Task 3 test `test_partial_wall_mostly_unknown`.)
4. **Native core missing** → the tab still shows the starting-hand table; the favour
   column says "needs the C++ core". (Task 4 test.)
5. **Huge paste** (many games) → bounded: at most 20 games per request, error beyond it.
   (Task 4 test.)

---

### Task 1: Issue + known-position mask from both importers

**Files:**
- Modify: `src/mahjong_playground/importers/tenhou6.py` (`_build_wall`, `ImportResult`, `import_tenhou6`)
- Modify: `src/mahjong_playground/importers/mjai.py` (`MjaiResult`, `import_mjai`)
- Test: `tests/test_import.py`, `tests/test_mjai.py`

**Interfaces:**
- Produces: `_build_wall(...) -> tuple[list[int], list[bool]]` (wall, known; known[i] is
  True when the record shows the tile at position i: starting hands, drawn tiles,
  rinshan draws, dora and ura indicators). `ImportResult.known: list[list[bool]]` and
  `MjaiResult.known: list[list[bool]]`, one 136-entry list per round.

- [ ] **Step 1:** File the phase-1 issue with `gh issue create` (title "Analyze tab:
  wall favourability from pasted walls and logs", milestone M7 Backlog, body linking the
  spec). Use its number wherever this plan says `#132`.
- [ ] **Step 2: Failing tests**

```python
# tests/test_import.py
@pytest.mark.parametrize("path", RECORDS, ids=[p.stem for p in RECORDS])
def test_known_mask_matches_what_the_record_shows(path):
    record = _load(path)
    res = import_tenhou6(record)
    assert len(res.known) == len(record["log"])
    for known, rnd, setup in zip(res.known, record["log"], res.log.rounds, strict=True):
        assert len(known) == 136 and all(known[:52])          # starting hands
        assert known[126]                                     # first dora indicator
        n_draws = sum(isinstance(t, int) for p in range(4) for t in rnd[5 + 3 * p])
        assert sum(known[52:126]) == n_draws                  # live + rinshan draws
        assert sum(known[127::2]) == len(rnd[3])              # ura indicators shown

# tests/test_mjai.py
def test_mjai_known_mask_counts_draws():
    g, log = play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, 0)
    res = import_mjai(export_log(log), DEFAULT_RULES)
    assert len(res.known) == len(res.log.rounds)
    assert all(all(k[:52]) and k[126] for k in res.known)
```

- [ ] **Step 3:** Run `pytest -q tests/test_import.py tests/test_mjai.py` → FAIL (`known` missing).
- [ ] **Step 4:** Implement: `_build_wall` records `known[i] = True` wherever it places a
  record tile, returns `(wall, known)`; both importers collect `known` per round into the
  result. `train/bc.py` uses only `.log`/`.bounds`, so it needs no change.
- [ ] **Step 5:** Run `pytest -q tests/test_import.py tests/test_mjai.py tests/test_export.py tests/test_bc.py` → PASS.
- [ ] **Step 6:** Commit `Importers: known-position mask per round (#132)`.

### Task 2: Mahjong Soul wall string → engine wall

**Files:**
- Create: `src/mahjong_playground/importers/paishan.py`
- Test: `tests/test_paishan.py`

**Interfaces:**
- Produces:
  - `parse_wall_text(text: str, order: str = "majsoul", dealer: int = 0) -> tuple[list[int], bool]`
    → (engine-layout wall of 136 tile ids, aka) where `aka` is True iff the text has a
    `0m/0p/0s`. `order` is `"majsoul"` or `"engine"`. Raises `ValueError` with the count
    read when the text is not exactly one full set of 136 tiles.
  - `to_paishan(wall: list[int], dealer: int = 0) -> str` (inverse, Mahjong Soul order,
    2 chars per tile, red fives as `0`; used by tests and later phases).
  - `MAJSOUL_VERIFIED = False` (the UI shows "order not yet checked on a real record").

- [ ] **Step 1: Failing tests**

```python
def test_round_trip_every_dealer():
    from mahjong_playground.wall_analysis import wall_for_seed
    for dealer in range(4):
        wall = wall_for_seed(dealer)
        got, aka = parse_wall_text(to_paishan(wall, dealer), "majsoul", dealer)
        assert [t >> 2 for t in got] == [t >> 2 for t in wall] and aka

def test_deal_order_is_4_4_4_1_from_the_dealer():
    s = to_paishan(wall_for_seed(3), dealer=1)
    wall, _ = parse_wall_text(s, "majsoul", dealer=1)
    tiles = [s[i:i + 2] for i in range(0, 272, 2)]
    hand1 = parse_tiles("".join(tiles[0:4] + tiles[16:20] + tiles[32:36] + tiles[48:49]))
    assert sorted(t >> 2 for t in wall[13:26]) == sorted(t >> 2 for t in hand1)

def test_dead_wall_positions():
    s = to_paishan(wall_for_seed(5), 0)
    tiles = [s[i:i + 2] for i in range(0, 272, 2)]
    wall, _ = parse_wall_text(s, "majsoul", 0)
    dead = tiles[122:]
    assert wall[126] >> 2 == parse_tiles(dead[8])[0] >> 2      # first dora indicator
    assert wall[122] >> 2 == parse_tiles(dead[12])[0] >> 2     # first rinshan

def test_engine_order_is_taken_as_is():
    wall = wall_for_seed(1)
    text = "".join(f"{(t >> 2) % 9 + 1}{'mpsz'[(t >> 2) // 9]}" for t in wall)
    assert [t >> 2 for t in parse_wall_text(text, "engine")[0]] == [t >> 2 for t in wall]

@pytest.mark.parametrize("bad", ["1m" * 4, "1m2m3m4m5m6m7m8m9m" * 15, "0z" + "1m" * 135])
def test_rejects_non_walls(bad):
    with pytest.raises(ValueError):
        parse_wall_text(bad)
```

- [ ] **Step 2:** Run `pytest -q tests/test_paishan.py` → FAIL (module missing).
- [ ] **Step 3:** Implement with `tiles.parse_tiles` (it already takes `0m` as the red
  copy and enforces four copies). The paishan ↔ engine index mapping is one module-level
  tuple `_MAJSOUL_TO_ENGINE` built from the decision above, used by both functions.
  A string without `0` still yields ids 16/52/88 for the fourth five; that is harmless
  because the caller runs it with `aka=False` rules, where those ids are plain fives.
- [ ] **Step 4:** Run `pytest -q tests/test_paishan.py` → PASS.
- [ ] **Step 5:** Commit `Mahjong Soul wall strings to the engine layout (unverified order) (#132)`.

### Task 3: Favourability of a full or partial wall

**Files:**
- Create: `src/mahjong_playground/favour.py`
- Test: `tests/test_favour.py`

**Interfaces:**
- Consumes: `odds.compute(pos, n, seed, reshuffle, eps, full_game, threads)`,
  `odds.available()`, `wall_analysis.analyze_wall(wall, True, dealer)`.
- Produces:
  - `round_favour(setup: dict, rules: RuleConfig, known: list[bool] | None = None, seed: int = 0, threads: int = 4) -> dict`
    where `setup` has `wall, dealer, round_wind, scores, honba, sticks` (the shape of
    `GameLog.rounds[i]`). Returns `{"seats": analyze_wall rows, "known": int,
    "favour": {"win": [4 floats], "draw": float, "n": int} | None}`; `favour` is None
    when the native core is missing.
  - `fill_unknown(wall: list[int], known: list[bool], rng: random.Random) -> list[int]`
    (permutes the tile ids at unknown positions among those positions).
  - `start_shanten_null(n: int = 4000, seed: int = 0) -> list[int]` (starting shanten of
    seat 0 on `n` fair walls from `wall_analysis.wall_for_seed`; cached at module level).
  - `fair_deal_test(shantens: list[int], sims: int = 20000, seed: int = 0) -> dict`
    → `{"rounds": k, "mean": float, "fair_mean": float, "p_better": float, "p_worse": float}`;
    Monte Carlo: draw k values from the null, `p_better` = share of sums ≤ observed sum.

- [ ] **Step 1: Failing tests**

```python
def test_full_wall_matches_the_play_tab_numbers():          # skip without native core
    setup = dict(wall=wall_for_seed(7), dealer=0, round_wind=0, scores=[25000] * 4,
                 honba=0, sticks=0)
    got = round_favour(setup, DEFAULT_RULES)
    pos = {"rules": DEFAULT_RULES, **setup, "actions": []}
    want = odds.compute(pos, n=256, reshuffle=False, eps=0.1, full_game=False, threads=4)
    assert got["known"] == 136 and got["favour"]["win"] == want["win"]

def test_fill_keeps_known_tiles_and_is_a_permutation():
    wall = wall_for_seed(1); known = [i < 60 for i in range(136)]
    out = fill_unknown(wall, known, random.Random(0))
    assert out[:60] == wall[:60] and sorted(out) == list(range(136)) and out != wall

def test_partial_wall_mostly_unknown():                     # skip without native core
    setup = dict(wall=wall_for_seed(2), dealer=1, round_wind=0, scores=[25000] * 4,
                 honba=0, sticks=0)
    known = [i < 56 or i == 126 for i in range(136)]
    got = round_favour(setup, DEFAULT_RULES, known)
    assert got["known"] == 57 and got["favour"]["n"] == 32 * 8
    assert abs(sum(got["favour"]["win"]) + got["favour"]["draw"] - 1) < 0.05

def test_fair_deal_test_flags_dealt_tenpai_every_time():
    assert fair_deal_test([0] * 12)["p_better"] < 0.001
    r = fair_deal_test(start_shanten_null(200, seed=99)[:40])
    assert r["p_better"] > 0.01 and r["p_worse"] > 0.01
```

(`win` sums with `draw` to about 1 minus double-ron overlap; the tolerance covers it.)

- [ ] **Step 2:** Run `pytest -q tests/test_favour.py` → FAIL.
- [ ] **Step 3:** Implement. Partial wall: 32 fills from `random.Random(seed)`, each
  `odds.compute(..., n=8, seed=i, reshuffle=False, eps=0.1, full_game=False)`, average
  `win`/`draw` weighted by each call's `n`. Full wall: a single call with n=256, seed=0.
- [ ] **Step 4:** Run `pytest -q tests/test_favour.py` → PASS; time one partial round
  (`python -c` with `time.perf_counter`) and note it for the PR.
- [ ] **Step 5:** Commit `Wall favour for partly known walls, fair-deal test (#132)`.

### Task 4: `analyze()` and `/api/analyze`

**Files:**
- Create: `src/mahjong_playground/web/analyze.py`
- Modify: `src/mahjong_playground/web/server.py` (POST `/api/analyze`, outside the session lock)
- Test: `tests/test_analyze.py`

**Interfaces:**
- Consumes: Task 1 `known`, Task 2 `parse_wall_text`, Task 3 `round_favour`, `fair_deal_test`,
  `exporters.export_tenhou6` (tests), `mjai.export_log` (tests).
- Produces: `analyze(text: str, opts: dict | None = None) -> dict`; `opts` keys (all
  optional): `order` ("majsoul"|"engine"), `dealer` (0–3), `round_wind` (0–3),
  `aliases` ({account: merged name}). Raises `ValueError` (message for the user) on bad
  input. `MAX_GAMES = 20`. Result:

```text
{"kind": "wall" | "games", "format": "majsoul-wall" | "engine-wall" | "tenhou6" | "mjai" | "playground",
 "verified_order": bool,                       # wall input only
 "games": [{"title": str, "names": [4 str], "log": <GameLog.to_dict()>,
            "rounds": [{"label": "E1-0", "dealer": int, "start": int,   # action index
                        "known": int, "seats": [analyze_wall rows + "name"],
                        "favour": {...} | None,
                        "result": {"kind", "winners", "loser", "deltas"} | None}],
            "totals": [{"name", "favour": float, "wins": int, "start_shanten": float}]}],
 "accounts": [{"name", "games", "rounds", "favour_mean", "fair_deal": fair_deal_test(...)}],
 "warnings": [str]}
```

Accounts: tenhou.net/6 names (after `aliases`); unnamed logs use `"Game g seat p"`.

- [ ] **Step 1: Failing tests** (`tests/test_analyze.py`)

```python
def test_wall_string_gives_four_seats():
    r = analyze(to_paishan(wall_for_seed(3), 0))
    assert r["kind"] == "wall" and r["format"] == "majsoul-wall" and not r["verified_order"]
    rnd = r["games"][0]["rounds"][0]
    assert rnd["known"] == 136 and len(rnd["seats"]) == 4

def test_tenhou6_games_and_accounts():
    logs = [play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, s)[1] for s in (0, 1)]
    recs = [export_tenhou6(gl) for gl in logs]
    for i, rec in enumerate(recs):
        rec["name"] = ["Ann", "Bo", "Cy", f"Dee{i}"]
    r = analyze("\n".join(json.dumps(x) for x in recs), {"aliases": {"Dee1": "Dee0"}})
    assert r["format"] == "tenhou6" and len(r["games"]) == 2
    assert {a["name"] for a in r["accounts"]} == {"Ann", "Bo", "Cy", "Dee0"}
    rnd = r["games"][0]["rounds"][0]
    assert rnd["start"] == 0 and rnd["known"] < 136 and rnd["result"]["kind"]

def test_mjai_and_playground_and_int_wall():
    _g, gl = play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, 4)
    assert analyze("\n".join(json.dumps(e) for e in export_log(gl)))["format"] == "mjai"
    assert analyze(gl.to_json())["format"] == "playground"
    assert analyze(json.dumps(wall_for_seed(0)))["format"] == "engine-wall"

@pytest.mark.parametrize("bad", ["", "hello", "{}", "[1,2,3]", '{"log": [[1]]}'])
def test_analyze_rejects_garbage(bad):
    with pytest.raises(ValueError):
        analyze(bad)

def test_too_many_games():
    rec = export_tenhou6(play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, 0)[1])
    with pytest.raises(ValueError, match="20"):
        analyze(json.dumps([rec] * 21))

def test_without_native_core(monkeypatch):
    monkeypatch.setattr(odds, "available", lambda: False)
    rnd = analyze(json.dumps(wall_for_seed(0)))["games"][0]["rounds"][0]
    assert rnd["favour"] is None and len(rnd["seats"]) == 4

def test_api_analyze_endpoint():   # serve(port=0) like test_static_files_served
    # POST {"text": <wall json>} -> 200 with kind "wall"; POST {"text": "x"} -> 400 {"error"}
```

- [ ] **Step 2:** Run `pytest -q tests/test_analyze.py` → FAIL.
- [ ] **Step 3:** Implement `analyze` in `web/analyze.py` (detection order from the
  decisions section; every importer error becomes `ValueError`). Round `start` indices
  and `result` come from stepping `log.new_game()` through `log.actions` and noting where
  `step` returns a result. In `server.py`, handle `/api/analyze` in `do_POST` **before**
  taking `s.lock` (it does not touch the session), reply `{"error": msg}` with 400 on
  `ValueError`.
- [ ] **Step 4:** Run `pytest -q tests/test_analyze.py tests/test_web.py` → PASS.
- [ ] **Step 5:** Commit `Analyze: detect pasted walls and logs, favourability per round and account (#132)`.

### Task 5: The Analyze tab

**Files:**
- Create: `src/mahjong_playground/web/static/analyze.js`
- Modify: `web/static/index.html` (tab button `data-view="analyze"`, `<section id="analyze-view" hidden>`, script tag before `app.js`), `web/static/app.js` (`showView` handles three views; `#analyze` hash; key handler ignores keys while Analyze is open), `web/static/style.css` (reuse `#results-view` rules for `#analyze-view`)
- Test: `tests/test_web.py::test_static_files_served` (add `analyze.js`, `id="analyze-view"`, `data-view="analyze"`)

**Interfaces:**
- Consumes: `/api/analyze` result (Task 4), `/api/replay/load` + `/api/replay/seek`, `showView("play")`.
- Produces: global `Analyze` with `show()` (same pattern as `Results`).

Layout (text sketch):

```text
Analyze  ─ paste a wall or game logs, or drop files ─────────────────────────────
[ textarea ........................................................ ] [Analyze]
Wall order: (•) Mahjong Soul ( ) this engine    Dealer [E▾]  Round [East▾]   (wall only)
⚠ Mahjong Soul wall order not yet checked against a real record: check the hands below.

Game 1  "title"   wall favoured: Ann (+6 pts)                         [Open replay]
 Round  known  │ Ann            │ Bo             │ Cy   │ Dee  │ result
 E1-0   58/136 │ 2sh 18uk 1d 31%│ 3sh 9uk  0d 19%│ ...  │ ...  │ Ann tsumo  [replay]
 ...
 Total         │ 27%  2 wins    │ ...

Accounts  (merge: type the same name in two boxes)
 [Ann ] 2 games 16 rounds  favour 26%  start shanten 2.6 vs fair 3.1  p=0.02 better

What the numbers mean  (details/summary with the explanation text)
```

- [ ] **Step 1:** Add the `test_static_files_served` assertions; run → FAIL.
- [ ] **Step 2:** Build the view: textarea + file input (`multiple`; files joined with
  newlines) + drag-and-drop on the textarea; wall-only controls shown only when the last
  result was a wall; table per game; "replay" buttons call `/api/replay/load` with the
  game's `log`, then `/api/replay/seek` to the round's `start`, then `showView("play")`;
  account name boxes send `aliases` and re-run. Explanation text: what each column
  means (shanten, ukeire, dora, draws to tenpai alone, wall favours = win share when four
  heuristic bots replay the hand on this wall with 10% random discards; with a partial
  wall the unknown tiles are filled at random 32 times), what the fair-deal p-value means
  and its limits (one account, many rounds needed; small p is "unusual", not proof).
  Tile glyphs for decoded hands reuse the existing tile images used by `app.js`.
- [ ] **Step 3:** `node --check` on `analyze.js` and `app.js`; run `pytest -q tests/test_web.py` → PASS.
- [ ] **Step 4:** Manual check with `PYTHONPATH=src python -m mahjong_playground.web --no-browser --port 8799`:
  paste an exported tenhou6 record and a wall string; replay button lands on the round.
- [ ] **Step 5:** Commit `GUI: Analyze tab for wall favourability (#132)`.

### Task 6: Docs, full checks, PR

**Files:**
- Modify: `README.md` (an "Analyze tab" section next to the GUI docs: inputs, how to get
  a tenhou.net/6 export from each client, what the numbers mean, the unverified order),
  `AGENTS.md` (Front ends row mentions the Analyze tab; Analytics row adds `favour.py`),
  `docs/agents/codebase-map.md` (rows for `favour.py`, `importers/paishan.py`,
  `web/analyze.py`, `static/analyze.js`).

- [ ] **Step 1:** Write the docs.
- [ ] **Step 2:** Run `ruff check . && ruff format --check .` and `PYTHONPATH=src pytest -q` → all pass.
- [ ] **Step 3:** Commit `Docs: Analyze tab (#132)`; push `analyze-tab`; open a PR with
  base `gui-odds-always` (rebased onto `main` once #131 merges), body: what changed,
  per-round timing from Task 3, test plan, `Closes #132`.
