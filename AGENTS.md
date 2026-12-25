# Agent guide: Mahjong Playground

Start here. This file orients a coding agent in a few minutes; the linked docs go deeper.
Keep it current: when you change something it describes, update it in the same PR.

## What this project is

A fast **4-player Riichi mahjong engine** for training neural networks by self-play and
adversarial play, also playable by humans in a local web GUI. Owner: NielsenDias
(GitHub `NielsenDias/mahjong-playground`).

**Speed is the top requirement** (the engine feeds RL training). Every engine change is
benchmarked. The Python engine is the readable reference; a C++ core (`cpp/`, nanobind)
reproduces it **bit for bit** and is what training runs on.

Main pieces:

| Area | Where | One line |
|---|---|---|
| Engine | `engine.py`, `game.py`, `hand.py`, `tables.py`, `actions.py`, `config.py`, `rng.py` | one round as a phase state machine; full hanchan on top |
| C++ core | `cpp/src/` + `native.py` | line-by-line port: engine, scorer, vector env, native heuristic, Monte Carlo odds |
| Agents & logs | `agents.py`, `observation.py`, `runner.py`, `log.py` | `Agent.act(obs, mask)`, deterministic replays from seed + actions |
| RL interface | `encode.py`, `env.py`, `pz.py`, `rewards.py`, `evaluate.py` | 1697-float observations, vector envs, PettingZoo |
| Training | `train/` | policy net, PPO (`mahjong-train`), league PPO (`mahjong-league`), behaviour cloning (`mahjong-bc`), network ladder (teachers, styles; `scripts/networks*.sh`), cheating networks (`cheater.py`, oracle planes; `scripts/cheaters.sh`) |
| Elo World | `arena/` | ~100 personality and plus bots, duplicate tournaments, Bradley-Terry Elo, reports, PDF profiles |
| Interop | `importers/`, `exporters/`, `mjai.py`, `mjai_bots.py` | tenhou.net/6, Tenhou mjlog (complete walls from the shuffle seed) + mjai import and export, fetch by link/ID, Mortal as a bot |
| Front ends | `web/` (GUI), `site/` (website), `tui.py` | play-testing any bot or network, replays, win odds, Elo World results tab, Analyze tab (wall favour of pasted walls and logs), move review (blunder / mistake / brilliant marks), multiplayer rooms (peer to peer, `room.js`); the same GUI on GitHub Pages in Pyodide |
| Analytics | `stats.py`, `wall_analysis.py`, `favour.py` | rates per agent, wall fairness, favour of partly known walls |

Paths above are under `src/mahjong_playground/` unless shown otherwise.

## Docs map

| Doc | Read it when |
|---|---|
| `README.md` | user-facing usage of every feature, ruleset, tile encoding, roadmap |
| `docs/agents/codebase-map.md` | you need to know which file does what and how modules connect |
| `docs/agents/workflows.md` | you're about to do a common task (add a bot, change a rule, run a tournament, train, touch the GUI) |
| `docs/architecture.md` | touching engine internals: state layout, phases, action space, PRNG, wall layout |
| `docs/performance.md` | touching hot paths; profile history and why C++ over Cython/PyPy |
| `docs/superpowers/specs/` | design docs for in-flight features (newest first by date) |

## Commands

```bash
. .venv/bin/activate                    # local venv already has dev + train extras, torch CPU, C++ core
pytest -q                               # fast suite (slow fuzz excluded by default)
pytest -q -m slow                       # bounded fuzz runs
ruff check . && ruff format --check .   # CI lint, line length 100
pip install ./cpp                       # rebuild the C++ core after editing cpp/ (needed for parity tests)
pytest -q tests/test_native.py tests/test_scorer.py   # Python <-> C++ parity
python bench/bench_random_play.py --rounds 2000 --seed 0   # engine throughput
mahjong-gui                             # web GUI at http://127.0.0.1:8765
node --test site/web.test.mjs site/room.test.mjs   # website transport + rooms tests (site/README.md builds the site)
mahjong-eloworld --list                 # registered bots
```

CI (`.github/workflows/ci.yml`): ruff; the website's JS tests; pytest + slow + bench smoke on Python 3.11–3.13;
a native job that builds the C++ wheel, runs parity, slow parity, and `tests/test_train.py`
with CPU torch. `.github/workflows/pages.yml` builds the website (core wheel for Pyodide,
Node smoke test) and publishes it to https://nielsendias.github.io/mahjong-playground/ on every push to `main`.
`.github/workflows/wheels.yml` (cibuildwheel) builds and parity-tests the core's wheels on
Linux, Windows (MSVC) and macOS when `cpp/` changes. MSVC has no `__int128`: the action mask
falls back to a struct in `mj.hpp`, testable on Linux with `-C cmake.define.MJ_PORTABLE_MASK=ON`.

## Invariants (do not break)

1. **Python ↔ C++ parity.** Any change to engine behaviour, rules, scoring, encoding,
   rewards or the heuristic bot must be made in **both** `src/mahjong_playground/*.py`
   and `cpp/src/*.cpp`, with `tests/test_native.py` passing. New `RuleConfig` fields must
   be plumbed through `native.make_rules` and `bindings.cpp`.
2. **Determinism.** Same seed → same wall (own splitmix64 PRNG in `rng.py`, never
   Python's `random` in the engine). Logs store only seed + rules + actions; replays must
   reproduce every state.
3. **No information leaks.** Observations use only public info + the player's own hand;
   `tests/test_rl.py` scrambles hidden info and checks encodings don't change.
4. **Action space is fixed at 81** (see `docs/architecture.md`); masks are 81-bit ints.
5. **Speed.** Hot paths use flat lists of ints and `__slots__`; no numpy per step, no
   dicts in state, no `deepcopy`. Benchmark before/after engine changes and note numbers
   in the PR.
6. **Front ends never touch engine internals**; the engine never imports front ends.
7. **Rules changes invalidate tournament caches.** Arena cache keys include
   `rules_key(RuleConfig)`, so changing a rules default makes every cached Elo World game
   stale (they are replayed, not mixed). Expect a full re-run.

## Conventions

- Python ≥ 3.11, ruff (`E,F,W,I,B,UP,SIM,PERF`), line length 100. Module docstrings cite
  the issue they implement, e.g. `(#47)`.
- Work on a branch, open a PR against `main`, merge with a merge commit
  (`Merge pull request #N from NielsenDias/<branch>`). PR bodies: what changed, measured
  numbers (benchmarks, win/deal-in rates, Elo), test plan; reference the issue with
  `(#N)` / `Closes #N`.
- **`main` is protected** (owner decision 2026-12-23): no direct pushes or force-pushes;
  every PR needs green CI (lint, web, test 3.11–3.13, native) and the owner's approval
  (`.github/CODEOWNERS`; other collaborators' approvals don't count). The owner's own PRs
  merge with the admin override once CI is green: `gh pr merge N --merge --admin`.
- Issues are organised by milestone (M0–M9; README roadmap). Open work lives in
  M7 Backlog, M8 Training Pipeline, M9 Elo World.
- **Never redistribute Tenhou logs** (files or index) and don't bulk-download them; work
  from the Houou dataset already on disk. Networks trained on them are ours and ship
  everywhere, website included (owner decision 2026-12-22: not a competitor, no Tenhou
  data distributed; confirmation asked of Tenhou).
- Tests: rule scenarios on hand-built walls (`testing.py` helpers, `tests/test_rules.py`);
  differential checks against the `mahjong` library; every registered bot is checked to
  play legal deterministic games (`tests/test_bots.py`).

## Local artefacts (git-ignored, machine-specific)

| Path | What |
|---|---|
| `.venv/` | dev venv with torch CPU and the C++ core installed |
| `data/houou0.npz`, `data/houou/` | prepared Tenhou Houou BC dataset (+ raw parquet shard) |
| `runs/bc1/` | behaviour-cloning run; `best.pt` = step 38k, 74.2% val accuracy |
| `data/fab/`, `data/styles/`, `runs/ladder/`, `runs/fade/`, `runs/styles/` | network ladder datasets and checkpoints (packaged results go to `train/nets/`) |
| `data/riichicity/`, `data/you.npz`, `runs/you/` | the owner's own Riichi City games and "plays like you" network: private, never commit |
| `eloworld/full/` | main Elo World results: `games.jsonl` cache, `summary.json`, `report.html` |
| `eloworld/profiles/` | bot profile PDF + cache |
| `~/Documents/git/ext/Mortal/` | Mortal source with built `mortal/libriichi.so` (set `MORTAL_DIR` to `.../Mortal/mortal`) |
| `~/Documents/git/ext/weights/` | Mortal checkpoints: `mortal_582500.pth` (v4), `mortal3.pth` (v3) |

Current Elo World (2026-12-24, 134 bots with the network ladder, the cheaters and Mortal,
1.12M games): a four-way tie on top, cheaters `net:cheater` 1799 and `cheat-houou` 1797
(deal-in 0.04 %), Mortal v4 1794 and v3 1791; then the style nets (`net:style-riichi`
1749), occasional cheaters 1726, BC `runs/bc1/best.pt` 1721, heuristic-plus 1689; the
teacher ladder spans 1638 (`net:steady`) to 1272 (`net:beginner`); PPO 1233.

## Operating notes

- The machine is a laptop with limited free RAM (~1–3 GB while a browser is open). Mortal
  takes ~400–550 MB per worker process; use `--workers 4` or fewer for runs with Mortal.
- **Never change the power profile** (`powerprofilesctl`). If training is throttled,
  report it and let the owner decide.
- Long runs (training, tournaments) go in the background with output to a log file; tell
  the owner where it is and how long it should take.
