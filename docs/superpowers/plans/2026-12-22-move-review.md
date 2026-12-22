# Move Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mark clearly bad moves (mistake, blunder) and unexpectedly strong ones (brilliant)
for one seat, live and in replays, in the app and on the website, and put the behaviour
cloning network on the website.

**Architecture:** A numpy copy of the BC policy net screens every decision of the judged
seat. Decisions that differ from the network's top move become jobs: the C++ odds engine
plays out each candidate (your move + the net's top 2) from the judged seat's point of view
(hidden tiles redrawn, riichi opponents kept tenpai), with paired seeds, and returns each
playout's placement. The label comes from the paired cost, only when clear of noise.
The app runs the jobs on a background thread; the website runs them on the odds workers.

**Tech Stack:** Python 3.11+, numpy, C++17 / nanobind core, Pyodide 0.29.5 workers, plain JS.

**Spec:** `docs/superpowers/specs/2026-12-22-move-review-design.md`

## Global Constraints

- Labels: `brilliant` (your move beats the net's top move clear of noise, net gave it < 10 %),
  `mistake` (cost 0.10–0.25 places, clear of noise), `blunder` (cost > 0.25, clear of noise),
  otherwise no mark. Clear of noise = |difference| > 2 × paired standard error.
- Fixed budget: 192 playouts per candidate on the website, 512 in the app. No adaptive
  sampling.
- "Judge moves" toggle: off by default while playing, on by default in replays; two
  separate `localStorage` settings.
- A mark is never shown for a decision the human has not made yet.
- Playouts never see the judged seat's hidden information: viewer-mode redraw (riichi
  opponents tenpai and not furiten on their own discards; open melds kept).
- Existing odds modes keep their exact numbers (`reshuffle` and wall favour untouched).
- `review.py` is a front-end module; the engine never imports it (invariant 6).
- Website workers are single-threaded; no torch on the website.
- The network seat label on the website: "Network: Houou behaviour cloning".

## Review Focus

1. A candidate that ends the round or game (tsumo, ron, passing on ron, kyuushu): the
   review still gives a sensible value, never an exception (Task 3 test).
2. Late in a hand with few unseen tiles, the riichi tenpai sampler must stop (attempt cap,
   fallback) and never loop forever (Task 2 test).
3. Loading another replay or switching seat while a review runs: results of the old
   game/seat never show on the new one (Task 4 test, keyed by game key + seat).
4. On the website, review jobs must not starve the win-odds panel: odds requests go first
   (Task 4 JS test).
5. Imported games (tenhou6, mjai, partial walls) review like playground games; decisions
   with one legal action are skipped (Task 3 test on a fixture from `tests/data/mjlog/`).

---

### Task 1: Numpy network, packaged weights, the network seat

**Files:**
- Create: `src/mahjong_playground/train/numpy_net.py`, `src/mahjong_playground/train/export_npz.py`
- Create (generated, committed): `src/mahjong_playground/train/bc_houou.npz`
- Modify: `src/mahjong_playground/web/server.py` (`make_agent`), `src/mahjong_playground/web/seats.py` (catalog entry)
- Test: `tests/test_numpy_net.py`

**Interfaces:**
- Produces: `NumpyPolicy.load(path: str | Path | None = None) -> NumpyPolicy` (None = the
  packaged `bc_houou.npz`); `NumpyPolicy.forward(x: np.ndarray (B, obs_size) float32,
  mask: np.ndarray (B, 81) bool) -> tuple[np.ndarray (B, 81) logits, np.ndarray (B,) value]`;
  `NumpyPolicy.probs(x: np.ndarray (obs_size,), mask: int) -> np.ndarray (81,)` (softmax over
  legal actions, 0 elsewhere); `NumpyPolicyAgent(net, greedy=True)` (an `Agent`, sets
  `last_info` like `PolicyAgent`); seat kind `"bc-houou"`.
- `numpy_net.py` never imports torch. `export_npz.py` (torch) CLI:
  `python -m mahjong_playground.train.export_npz runs/bc1/best.pt src/mahjong_playground/train/bc_houou.npz`;
  the npz stores every `state_dict` tensor as float32 plus `cfg_channels`, `cfg_blocks`,
  `cfg_hidden`, `cfg_oracle`.

- [ ] **Step 1: Write the failing tests** (`tests/test_numpy_net.py`)
  - `test_numpy_matches_torch`: skip without torch or without `runs/bc1/best.pt`; encode 64
    observations from a seeded random game; `np.abs(logits_np - logits_torch).max() < 1e-4`
    on legal actions and values within 1e-4.
  - `test_packaged_weights_load_without_torch`: `NumpyPolicy.load()` works and
    `probs(x, mask)` sums to 1 with zeros outside the mask.
  - `test_bc_seat_plays_legal_game`: `make_agent("bc-houou", 0)` plays a full hanchan via
    `Table` with legal moves, and `normalise_info(agent.last_info)["kind"] == "policy"`.
- [ ] **Step 2:** `pytest -q tests/test_numpy_net.py` → FAIL (module missing).
- [ ] **Step 3:** Implement `numpy_net.py` (conv1d k=3 pad=1 via stacked shifted matmuls,
  ReLU, residual blocks, 1×1 squeeze, fc, pi/v heads; masked logits = -1e9) and
  `export_npz.py`; run the export; add `"bc-houou"` to `make_agent` and the seat catalog
  (group Networks, label "Network: Houou behaviour cloning"; available on the website
  because it needs no torch).
- [ ] **Step 4:** `pytest -q tests/test_numpy_net.py tests/test_web.py tests/test_site_python.py` → PASS.
- [ ] **Step 5:** Commit `Review: numpy BC network and the Houou network seat (#129)`.

### Task 2: Viewer-mode playouts in the C++ core

**Files:**
- Modify: `cpp/src/odds.cpp`, `cpp/src/odds.hpp`, `cpp/src/bindings.cpp`, `src/mahjong_playground/odds.py`
- Test: `tests/test_odds_viewer.py`

**Interfaces:**
- `mj::odds(..., int viewer = -1, std::vector<uint8_t>* ranks = nullptr)`:
  - `viewer` in 0..3: before each playout, `redraw_hidden(state, viewer, rng)` replaces
    `reshuffle_unseen`; each playout's RNG is seeded from `(seed, playout index)` only, so
    candidate positions with the same seed are paired. `viewer == 4`: nobody's view (every
    concealed hand redrawn; used for a fresh round).
  - `ranks`: when not null and `full_game`, the viewer's final placement (1–4) per
    playout, in playout order.
  - `viewer == -1`: today's behaviour, bit for bit.
- `redraw_hidden(GameState&, int viewer, SplitMix64&)`: pool = tile ids of every concealed
  hand except the viewer's (rebuilt from `counts`/`aka`; red five = copy 0) + the unseen
  wall positions `reshuffle_unseen` uses. Shuffle; deal riichi opponents first, each a tenpai
  hand not furiten on `discarded_types` (constructive: draw a complete 14-tile shape from the
  pool, drop one tile; at most 64 attempts, then keep the last tenpai draw, else a random
  draw); then other hands at random with their current sizes; refill the wall positions.
  Recompute every derived field (`keys`, `present`, `aka`, cached waits/furiten) through the
  existing helpers used by `new_round`.
- Binding: `core.odds(..., viewer=-1, want_ranks=False)` adds `"ranks": [int]` when asked;
  `core.redraw_sample(rules, wall, round_wind, dealer, scores, honba, sticks, actions,
  viewer, seed) -> {"counts": [[34]*4], "wall": [136]}` (for tests).
- Python: `odds.compute(pos, ..., viewer: int = -1, want_ranks: bool = False)`.

- [ ] **Step 1: Write the failing tests** (`tests/test_odds_viewer.py`, skip without the core)
  - `test_viewer_hand_and_melds_kept`: on a position with an open pon, the viewer's counts
    and every meld are unchanged across 20 seeds.
  - `test_hidden_tiles_conserved`: multiset of (other concealed hands + unseen wall) equals
    the original multiset; hand sizes unchanged.
  - `test_riichi_opponent_stays_tenpai_not_furiten`: a hand-built position (testing.py
    walls) where seat 1 is in riichi: for 50 seeds `shanten(counts[1]) == 0` and no wait is
    in seat 1's discarded types.
  - `test_sampler_terminates_late`: same with 3 tiles left in the wall; finishes, hands valid.
  - `test_default_mode_unchanged`: `compute(pos, n=64, seed=3)` equals the value recorded
    before the change (store it in the test).
  - `test_paired_ranks`: `want_ranks=True` returns n ranks in 1..4; same seed + same position
    gives identical ranks; two candidate positions differing only in the viewer's discard
    share the same redraw (`redraw_sample` equal walls/opponent hands).
- [ ] **Step 2:** `pip install ./cpp && pytest -q tests/test_odds_viewer.py` → FAIL.
- [ ] **Step 3:** Implement in C++, bind, plumb through `odds.compute`; update the
  module docstrings of `odds.cpp`/`odds.py` (three modes).
- [ ] **Step 4:** `pip install ./cpp && pytest -q tests/test_odds_viewer.py tests/test_native.py tests/test_site_python.py` → PASS; `bench/bench_random_play.py` unchanged (no engine change).
- [ ] **Step 5:** Commit `Review: viewer-mode playouts with paired seeds in the core`.

### Task 3: The judge (`review.py`)

**Files:**
- Create: `src/mahjong_playground/web/review.py`
- Test: `tests/test_review.py`

**Interfaces:**
- Consumes: `NumpyPolicy` (Task 1), `odds.compute(..., viewer, want_ranks)` (Task 2).
- Produces:
  - `screen(gl: GameLog, seat: int, net: NumpyPolicy, upto: int | None = None) -> list[dict]`:
    one entry per decision of `seat` (more than one legal action) among `gl.actions[:upto]`:
    `{"index": i, "round": r, "action": a, "kind": "discard"|"call"|"riichi"|"win"|"pass"|"other",
    "slot": n, "probs": {action: p} (top 3 + yours), "top": a_top, "job": job | None}`,
    where `slot` is the seat's pond index of the discard (for calls: the meld index) and
    `job` is None when `a == a_top`.
  - `job = {"key": game_key, "seat", "index", "pos": position_json, "candidates": [a, top1, top2]
    deduplicated, "probs": {...}, "n": 512|192, "seed": index}`.
  - `review_job(job: dict, threads: int = 1) -> dict`:
    `{"index", "label": "brilliant"|"mistake"|"blunder"|None, "cost": float, "se": float,
    "better": action|None, "values": {action: {"rank", "win", "deal_in"}}}`.
  - `game_key(gl: GameLog) -> str` (stable hash of seed, rules, first actions and rounds).
  - Constants `MISTAKE = 0.10`, `BLUNDER = 0.25`, `BRILLIANT_P = 0.10`, `NOISE_Z = 2.0`,
    `N_APP = 512`, `N_WEB = 192`.
- Candidate value: apply the candidate to a replayed `Game`. Round continues → playouts
  `compute(pos + [pack(seat, cand)], viewer=seat, want_ranks=True, full_game=True)`. Round
  ends, game continues → playouts of the next round's start with `viewer=4` and a wall from
  `native` `shuffle_wall(seed)`. Game over → exact rank, standard error 0.

- [ ] **Step 1: Write the failing tests** (`tests/test_review.py`)
  - `test_screen_skips_forced_and_matches_net`: on a bot game log, every entry has >1 legal
    action, `job is None` exactly when the action is the net's argmax.
  - `test_labels_from_cost`: `label_from(cost, se, your_p, best_is_yours)` (helper) gives
    blunder at cost 0.30/se 0.05, mistake at 0.15/0.05, None at 0.15/0.10 (noise),
    brilliant when yours beats top by 0.12/se 0.05 with p 0.05, None with p 0.20.
  - `test_terminal_candidates`: a hand-built position where the seat can ron: `review_job`
    with candidates [pass, ron] returns finite values for both, no exception; a game-ending
    win gives se 0.
  - `test_screen_imported_mjlog`: `import_mjlog` fixture 40448f13, seat 0: screen runs, every
    `slot` points at the right pond tile in the replayed state.
  - `test_no_mark_before_the_move`: `screen(gl, seat, net, upto=k)` only returns decisions
    with `index < k`.
- [ ] **Step 2:** `pytest -q tests/test_review.py` → FAIL.
- [ ] **Step 3:** Implement `review.py`.
- [ ] **Step 4:** Tune: run `review_job` over the decisions of 5 heuristic-vs-heuristic
  hanchan (seat 0) and print the label counts; adjust `MISTAKE`/`BLUNDER` only if almost
  nothing or almost everything is marked; record the counts in the ledger.
  `pytest -q tests/test_review.py` → PASS.
- [ ] **Step 5:** Commit `Review: the judge (screen, paired playouts, labels)`.

### Task 4: API, background runner, website dispatch

**Files:**
- Modify: `src/mahjong_playground/web/api.py`, `src/mahjong_playground/web/server.py`, `site/web.js`, `site/worker.js`
- Test: `tests/test_web.py`, `tests/test_site_python.py`, `site/web.test.mjs`

**Interfaces:**
- `GET /api/review?seat=N` →
  `{"key", "seat", "done": k, "total": m, "marks": [{"index", "round", "kind", "slot", "label",
  "action", "name", "better", "better_name", "cost", "values"}], "running": bool}`.
  Play mode reviews `table.log` up to now; replay mode the whole loaded log. App: a
  `Reviewer` (one background thread, threads = `max(1, cpu//2)`) works through the jobs,
  cached by `(key, seat, index)`; a new key or seat drops queued jobs of the old one.
- `GET /api/review_jobs?seat=N` (website) → `{"key", "seat", "total", "marks": [], "jobs": [...]}`
  from `screen` only. `web.js` intercepts `/api/review`: fetches `review_jobs` from the game
  worker, runs each job as `{type: "review", job}` on an odds worker (one job per worker at a
  time, odds requests jump the queue), caches results by `key/seat/index`, and answers in the
  same shape as the app. `worker.js` adds `handle_review(job)` → `review.review_job(job)`.

- [ ] **Step 1: Write the failing tests**
  - `test_review_route_play_and_replay` (test_web): after 2 human discards in a seeded game
    the route answers with `total` ≥ 0 and marks only for indices already played; in replay
    mode it reviews the loaded log.
  - `test_review_switching_game_drops_old_results` (test_web): load replay A, request review,
    load replay B: every mark returned carries B's key.
  - `test_review_jobs_route_is_json` (test_site_python): jobs serialise with `json.dumps`.
  - web.test.mjs `"review jobs spread over odds workers, odds first"`: fake workers; an odds
    request made while review jobs are queued is answered before the remaining jobs run;
    results cached (second call runs no jobs).
- [ ] **Step 2:** run them → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `pytest -q tests/test_web.py tests/test_site_python.py && node --test site/web.test.mjs` → PASS.
- [ ] **Step 5:** Commit `Review: API, background reviewer, website job dispatch`.

### Task 5: GUI, docs, end-to-end check

**Files:**
- Modify: `src/mahjong_playground/web/static/{app.js,index.html,style.css}`, `README.md`, `AGENTS.md`, `docs/agents/codebase-map.md`
- Test: `tests/test_web.py` (static checks)

**Behaviour:**
- Side panel: checkbox "Judge moves" (keys `judge.play` default false, `judge.replay`
  default true in `localStorage`), a seat selector in replays (default: the viewed seat),
  a "Review" section: progress (`reviewing… k/m`), the current decision's mark with cost,
  better move and the win / deal-in change, and the game list of marks (click → seek the
  replay to `index`; in play mode, list only).
- Badges: `!!` brilliant, `?` mistake, `??` blunder on the pond tile at `slot` (discards,
  riichi on its sideways tile) or on the meld (calls); colours from the existing palette.
  No badge for anything else.
- Poll `/api/review` while the toggle is on and `running` is true (every 1.5 s) and after
  each human action.

- [ ] **Step 1:** test_web: `index.html` contains the "Judge moves" checkbox and the Review
  section ids; `app.js` reads both `localStorage` keys. Run → FAIL.
- [ ] **Step 2:** Implement the GUI. Run → PASS.
- [ ] **Step 3:** Docs: README "Move review" section (what the marks mean, that they judge
  the decision on what the player could see, the budgets), AGENTS Front ends row, codebase
  map (`review.py`, `numpy_net.py`, the odds viewer mode).
- [ ] **Step 4:** Full check: `pytest -q`, ruff, `node --test site/web.test.mjs`; local
  site build + `node site/smoke.mjs` (extend it: one `review_job`); headless Chromium on the
  built site: load the 40448f13 mjlog replay, review finishes, a badge renders; record
  the review time for one hanchan.
- [ ] **Step 5:** Commit `Review: GUI marks, Review panel, docs`.
