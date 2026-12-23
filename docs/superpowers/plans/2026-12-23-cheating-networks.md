# Cheating Networks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A cheating teacher over the Houou network, a cloned cheater network that sees
hidden information, an occasional-cheater seat, all rated in Elo World and seated in the
app and website.

**Architecture:** Cheaters read the full `GameState` through `obs._s`. The teacher
(`train/cheater.py`) plays the numpy Houou network and overrides it by rules that use
hidden state; its games become a BC dataset (`mahjong-bc fabricate cheater`); a network
with oracle inputs (13 planes) is widened from `runs/bc1/best.pt` and trained on them;
numpy seats encode oracle planes when the network has them; a "mix" npz makes the
occasional seat.

**Tech Stack:** Python 3.11+, numpy, torch (training only), C++ core (nanobind).

**Spec:** `docs/superpowers/specs/2026-12-23-cheating-networks-design.md`

## Global Constraints

- Python ↔ C++ parity for the encoding: `ORACLE_PLANES` 6 → 13 in `encode.py` and `cpp/src/mj.{hpp,cpp}`; `tests/test_native.py` passes after `pip install ./cpp`.
- Honest observations unchanged (`Encoder(oracle=False)` output identical; `tests/test_rl.py` leak test passes).
- Every cheating choice comes from a seeded generator (`random.Random(seed)` / `np.random.default_rng(seed)`); the same seed gives the same game.
- Cheaters never decline a win (TSUMO / RON always taken when legal).
- Occasional rate 0.25.
- Labels: "Cheater: sees everything" (`net:cheater`), "Cheater: peeks sometimes" (`net:cheater-sometimes`); teacher bots `cheat-houou`, `cheat-houou-sometimes`, tier 5.
- Long jobs: `systemd-run --user` unit, resumable, ≤ 4 workers, memory watchdog, log in `logs/cheaters.log`. Never touch `powerprofilesctl`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A cheater seat at the GUI table while a human plays: it must not crash when the human's seat has hidden state the cheater reads (any seat order) — covered by the GUI session test in Task 4.
2. Oracle network on the website (Pyodide): numpy-only path, no torch import — Task 4 test loads it with torch hidden.
3. End of wall: own-draw planes when fewer than 4 live tiles remain must not index past `live_end` — Task 1 test.
4. Call windows after a kan (chankan) and riichi declarations: the deal-in check must step a clone, never the live state — Task 2 test asserts the live state is untouched.
5. Old oracle checkpoints: none exist; loading a 6-plane oracle `.npz` must fail loudly, not silently mis-shape — Task 4 test.

---

### Task 1: Oracle planes 6 → 13 (Python and C++)

**Files:**
- Modify: `src/mahjong_playground/encode.py` (docstring table, `ORACLE_PLANES`, oracle block)
- Modify: `cpp/src/mj.hpp:251`, `cpp/src/mj.cpp` (oracle block in `encode`, ~line 1477)
- Test: `tests/test_rl.py`, `tests/test_native.py` (existing parity covers it)

**Interfaces:**
- Produces: `ORACLE_PLANES = 13`; planes (relative to `o = NUM_PLANES*34`): 0–2 other hands (as now), 3 ura indicators, 4 live wall counts, 5 next draw (as now), **6–9 this seat's next 4 draws if nobody calls (one-hot each, in order)**, **10–12 relative seat r=1..3: its winning tiles (1.0 per wait type), only when its closed tile count ≡ 1 (mod 3)**.
- Produces: `own_draws(st, p, k=4) -> list[int]` in `encode.py` (wall tile ids).

Own-draw order: the next drawer is `(st.turn + 1) % 4` (in a CALL window `st.turn` is the discarder; in SELF phase the turn player already drew). Seat `p` draws `wall[live_pos + ((p - next) % 4) + 4*i]` for i = 0.., while the index `< live_end`. Waits: `hand.waits(counts, keys, closed)` with `closed` = no open melds; C++ `waits()` (mj.hpp:93).

- [ ] **Step 1: failing tests** in `tests/test_rl.py`:
  - `test_oracle_planes_count`: `ORACLE_PLANES == 13` and `Encoder(oracle=True).size == (NUM_PLANES + 13) * 34 + NUM_SCALARS`.
  - `test_own_draws_follow_turn_order`: on a fresh round (`Game(DEFAULT_RULES, 3)`, dealer 0 to discard), `own_draws(st, 0) == [wall[lp+3], wall[lp+7], wall[lp+11], wall[lp+15]]` and `own_draws(st, 1)[0] == wall[lp]`; the encoded planes 6–9 for seat 1 are one-hot at those tile types.
  - `test_own_draws_stop_at_wall_end`: set `st.live_pos = st.live_end - 2`; `len(own_draws(st, p)) <= 1` for every p, no exception.
  - `test_opponent_wait_planes`: build a round with `testing.py` helpers where seat 1 is tenpai on 3p/6p; seat 0's planes 10 hold 1.0 at 3p and 6p and nothing else.
- [ ] **Step 2:** `pytest -q tests/test_rl.py -k "oracle or own_draws or wait_planes"` → FAIL (`ORACLE_PLANES` is 6 / `own_draws` missing).
- [ ] **Step 3:** implement in Python; update the docstring plane table.
- [ ] **Step 4:** Python tests PASS.
- [ ] **Step 5:** port to C++ (`ORACLE_PLANES = 13`, same blocks), `pip install ./cpp`, then `pytest -q tests/test_native.py tests/test_rl.py` → PASS (parity includes oracle encoding via `run_parity`).
- [ ] **Step 6:** commit "Oracle planes: own next draws and opponents' waits (Python and C++)".

### Task 2: Cheating teacher

**Files:**
- Create: `src/mahjong_playground/train/cheater.py`
- Create: `src/mahjong_playground/arena/bots/cheaters.py` (register; import in `arena/bots/__init__.py`)
- Test: `tests/test_cheater.py`

**Interfaces:**
- Consumes: `own_draws` (Task 1); `numpy_net.shared()`, `NumpyPolicy.forward`.
- Produces:
  - `deals_in(st, p, action) -> bool`: steps `st.clone()` with `action`; True if any other seat then has RON in `legal_actions`.
  - `class CheatTeacher(Agent)`: `__init__(self, rate: float = 1.0, seed: int = 0, net=None)`; `act(obs, mask) -> int`; `last_info["cheated"]: bool` (True when a rule changed the move); `probs(obs, mask) -> np.ndarray` (the honest network's 81 probabilities).
  - Bots `cheat-houou` (rate 1.0) and `cheat-houou-sometimes` (rate 0.25), tier 5, desc says they read hidden state.

Rules, applied when `rng.random() < rate` (the roll happens on every decision with ≥ 2 legal moves, so seeding is stable):
1. Win legal → take it (always, regardless of the roll).
2. Discard decisions (incl. riichi discards): candidates = legal discard actions whose honest prob ≥ 0.2 × the top prob, minus those that `deals_in`; if every candidate deals in, widen to all legal discards that don't; if none, the honest move. Among candidates pick the max of `peek(c) + 0.1 * prob(c)/top`, where `peek(c)` = Σ over own next 6 draws dᵢ (i from 0) of 0.8ⁱ when dᵢ's type lowers the shanten of the hand after discarding c (use `hand.shanten`).
3. Call windows: if the honest move calls and, after passing, one of this seat's next 2 draws would complete its hand (`hand.is_agari` with that draw added), pass instead; else follow the honest move.

- [ ] **Step 1: failing tests** `tests/test_cheater.py`:
  - `test_deals_in_leaves_state_untouched`: round where seat 1 is tenpai on 3p; `deals_in(st, 0, DISCARD+3p)` is True, a safe tile False; `st` snapshot (counts, phase, wall pos) unchanged.
  - `test_full_cheater_never_deals_in`: 20 games `cheat-houou` vs 3 `heuristic` (seeds 0–19): the cheater's seat never appears as `loser` in any ron result while it had a non-dealing alternative (count deal-ins: expect 0).
  - `test_rate_zero_plays_the_houou_network`: `CheatTeacher(rate=0)` and `NumpyPolicyAgent()` give identical action lists over 3 games.
  - `test_cheater_is_deterministic`: two runs, same seeds, identical logs.
  - `test_cheater_beats_the_houou_network`: 40 games, cheater in seat 0 vs 3 `net:` bc-houou seats (`NumpyPolicyAgent`), duplicate seeds; cheater average place < 2.3. Mark `@pytest.mark.slow` if > 30 s.
  - `test_cheat_bots_registered`: both names in `BOTS` with tier 5.
- [ ] **Step 2:** run → FAIL (module missing).
- [ ] **Step 3:** implement.
- [ ] **Step 4:** `pytest -q tests/test_cheater.py tests/test_bots.py` → PASS.
- [ ] **Step 5:** commit "Cheating teacher over the Houou network; cheat-houou bots".

### Task 3: Oracle training (fabricate, widen, replay)

**Files:**
- Modify: `src/mahjong_playground/train/teacher.py` (`PROFILES`-like entry `cheater`: seat 0 = `CheatTeacher(1.0, seed)`, seats 1–3 drawn by a seeded rng from `["heuristic", "heuristic-plus", "net:steady", "net:houou-m", "net:style-caller", "net:style-dama"]` plus `NumpyPolicyAgent`; learn mask = `1 << cheater seat`; the cheater seat rotates `seed % 4`)
- Modify: `src/mahjong_playground/train/bc.py` (`write_dataset(..., oracle=False)` stores `oracle` flag; `Replayer` encodes with `oracle=bool(d.get("oracle", False))`; `train(..., oracle=False)`, CLI `--oracle`)
- Modify: `src/mahjong_playground/train/model.py` (`widen_to_oracle(model) -> PolicyNet`)
- Test: `tests/test_cheater.py`, `tests/test_train.py`

**Interfaces:**
- Produces: `fabricate("cheater", games, out, seed, workers)` writes a dataset with `learn` and `oracle=True`; `widen_to_oracle(model)`: same config with `oracle=True`, stem weights copied for the first `NUM_PLANES` input channels, zeros for the 13 new ones; `train(..., resume=ckpt, oracle=True)` widens a non-oracle resume.

- [ ] **Step 1: failing tests:**
  - `test_widened_net_matches_the_honest_one` (test_train.py, torch): random honest obs `x` (size `obs_size(False)`), oracle obs = `x` planes + random oracle planes + scalars in the right layout; `widen_to_oracle(net)(xo, m)` logits equal `net(x, m)` (atol 1e-5).
  - `test_fabricate_cheater_dataset` (test_cheater.py): 4 games, 1 worker → npz has `oracle` True, `learn` nonzero only at the cheater's seat bit; `Replayer(data).size == obs_size(True)`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** `pytest -q tests/test_cheater.py tests/test_train.py tests/test_teacher.py` → PASS.
- [ ] **Step 5:** commit "Oracle BC: cheater datasets, widened Houou network".

### Task 4: Oracle numpy seats and the occasional seat

**Files:**
- Modify: `src/mahjong_playground/train/numpy_net.py` (`NumpyPolicy.oracle`; `NumpyPolicyAgent` uses `Encoder(oracle=net.oracle)` and `encode(obs._s, obs.player)`; `MixAgent`; `net_agent` returns `MixAgent` for an npz with `cfg_mix`; `make_mix(out, partner: str, rate: float, label, desc)`)
- Modify: `src/mahjong_playground/train/export_npz.py` (oracle checkpoints export `cfg_oracle=True`, already wired; check it)
- Modify: `src/mahjong_playground/web/seats.py` (cheater note appended to descriptions of `net:` seats whose meta label starts with "Cheater")
- Test: `tests/test_numpy_net.py`, `tests/test_web.py`

**Interfaces:**
- Consumes: Task 3 checkpoint format.
- Produces: `MixAgent(honest: NumpyPolicyAgent, cheat: Agent, rate: float, seed: int)`; `last_info["cheated"]`; npz keys `cfg_mix` (partner net name, str) and `cfg_mix_rate` (float32), plus `cfg_label` / `cfg_desc`, no weights.
- Copy: seat description note = "This bot sees everything: other hands and the wall. Its move hints (Last moves) are computed from that, so they reveal hidden tiles."

- [ ] **Step 1: failing tests:**
  - `test_oracle_npz_seat_plays_and_matches_torch`: export a tiny oracle `PolicyNet` (channels 8, blocks 1, hidden 16, oracle=True) to npz; numpy logits = torch logits on an oracle encoding (atol 1e-4); a game with `net:<path>` in seat 0 vs 3 random finishes.
  - `test_six_plane_oracle_npz_fails_loudly`: npz whose stem has `NUM_PLANES + 6` input channels and `cfg_oracle=True` → `NumpyPolicy.load` raises `ValueError` mentioning "oracle planes".
  - `test_mix_seat_cheats_at_its_rate`: mix npz of a tiny oracle net at rate 0.25 over 3 games: share of `last_info["cheated"]` True among multi-choice decisions in [0.15, 0.35]; same seed → same actions.
  - `test_oracle_seat_numpy_only`: with `sys.modules["torch"] = None`, `net_agent(path)` loads and acts.
  - `test_gui_session_with_cheater_seat` (test_web.py): `Session` new game with seats `["human", "net:<oracle path>", "heuristic", "heuristic"]` advances to the human's first decision without error; seat catalog entry for a "Cheater:" label has the cheater note in `long`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** `pytest -q tests/test_numpy_net.py tests/test_web.py tests/test_site_python.py` → PASS.
- [ ] **Step 5:** commit "Oracle numpy seats and the occasional-cheater mix seat".

### Task 5: Pipeline, placement, docs, PR

**Files:**
- Create: `scripts/cheaters.sh` (pattern of `scripts/networks-houou.sh`: resumable steps, `MIN_FREE_MB` wait, watchdog)
- Modify: `README.md` (section "Cheating networks" after the network ladder), `AGENTS.md` (Elo line, training row), `docs/agents/codebase-map.md` (cheater.py, bots/cheaters.py rows), `site/data/eloworld.json`
- Create: `src/mahjong_playground/train/nets/cheater.npz`, `cheater-sometimes.npz`

Steps of the script:
1. Measure: fabricate 50 games, print seconds; pick `GAMES` so fabrication takes ≤ 3 h (cap 40k).
2. `mahjong-bc fabricate cheater -o data/fab/cheater.npz --games $GAMES --workers 4`.
3. `mahjong-bc train data/fab/cheater.npz -o runs/cheater --resume runs/bc1/best.pt --oracle --steps 20000 --lr 3e-4 --workers 2 --threads 4 --eval-every 1000`.
4. Export `runs/cheater/best.pt` → `nets/cheater.npz` (label/desc per Global Constraints); `make_mix(nets/cheater-sometimes.npz, "cheater", 0.25, ...)`.
5. Placement: `mahjong-eloworld --bots "all,nets,ckpt:runs/bc1/best.pt,ckpt:runs/ppo_baseline/last.pt,net:runs/you/you.npz" --seeds 20 --workers 4 -o eloworld/full`.

- [ ] **Step 1:** write the script; `bash -n`; dry check that each step skips when its output exists.
- [ ] **Step 2:** launch `systemd-run --user --unit=mj-cheaters --collect $PWD/scripts/cheaters.sh`; tell the owner the log path and expected hours.
- [ ] **Step 3:** when done: accuracy of the clone vs the teacher (val acc printed), quick check `net:cheater` vs 3 bc-houou avg place; Elo: success = `net:cheater` above every honest bot, `net:cheater-sometimes` above 1735. If not, report honestly (more data / steps, or approach B).
- [ ] **Step 4:** snapshot `python -m mahjong_playground.web.snapshot eloworld/full site/data/eloworld.json --exclude net:runs/you/you.npz`; docs; full `pytest -q`, ruff, `node --test site/web.test.mjs`.
- [ ] **Step 5:** commit, push, PR, merge on green, check Pages deploy.
