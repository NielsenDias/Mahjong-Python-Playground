# Workflows

Step-by-step recipes for the common tasks. Each ends with what to verify before opening
a PR. Commands assume the repo root and an activated `.venv`.

## Before any PR

```bash
ruff check . && ruff format --check .
pytest -q
pytest -q tests/test_native.py tests/test_scorer.py   # if you touched engine/rules/scoring/encoding/heuristic
```

Branch from `main`, open the PR against `main`, put measured numbers in the body
(benchmarks, rates, Elo), and reference the issue (`Closes #N`). Update `README.md`,
`AGENTS.md` and these docs if behaviour or layout changed.

## Change engine behaviour or a rule

1. Write the failing scenario first in `tests/test_rules.py` (or a focused test file)
   using `testing.py` wall builders; document the hands in the test.
2. Change `engine.py` / `game.py` / `scoring.py`.
3. Mirror the change in `cpp/src/mj.cpp` (and `score.cpp` if scoring), rebuild with
   `pip install ./cpp`, and run the parity tests, including `-m slow`.
4. New `RuleConfig` option: add it to `config.py` (validated in `__post_init__`),
   `native.make_rules`, the C++ rules struct and `bindings.cpp`. Default it to Tenhou
   behaviour.
5. Benchmark: `python bench/bench_random_play.py --rounds 2000 --seed 0` before and
   after; report both.
6. Remember: a changed rules default changes `rules_key`, so every cached Elo World game
   becomes stale (the next run replays all of them).

## Add an Elo World bot

1. Pick the tier file in `arena/bots/` (`extra.py` holds newer personalities of any tier,
   `book.py` textbook players, `plus.py` rule mixins and their variants). Subclass
   `SimpleBot` / `Agent` and decorate the factory:
   ```python
   @register("my-bot", 2, "One-line description")
   def _my_bot(seed: int) -> Agent: ...
   ```
2. Add a 3-line note to `arena/blurbs.py` (idea, why it could work, why not) and a long
   description to `arena/descriptions.py` (the rules it follows, in plain words, at least
   60 words; the GUI seat picker shows it).
3. `tests/test_bots.py` checks every registered bot automatically (legal, deterministic);
   `tests/test_descriptions.py` fails until the description exists.
4. Rate it: `mahjong-eloworld --bots all --seeds 3 --workers 4 -o eloworld/full`
   (only its new games are played if the rules haven't changed). Optionally profile it:
   `mahjong-profile --bots my-bot --seeds 32 -o eloworld/profiles`.
5. Put its placement and win/deal-in rates in the PR body.

## Run a tournament

```bash
mahjong-eloworld --bots all --seeds 3 --workers 4 -o eloworld/full
# add networks / Mortal (Mortal needs MORTAL_DIR, ~500 MB RAM per worker):
W=~/Documents/git/ext/weights
MORTAL_DIR=~/Documents/git/ext/Mortal/mortal mahjong-eloworld \
  --bots "all,mortal:$W/mortal_582500.pth,mortal:$W/mortal3.pth,ckpt:runs/bc1/best.pt" \
  --seeds 3 --workers 4 -o eloworld/full > /tmp/ew.log 2>&1 &
```

Run long ones in the background with a log file. Output: `games.jsonl` (cache, appended),
`summary.json`, `report.html`. Never run two tournaments into the same folder at once
(they append to the same cache file).

## Train

- **Behaviour cloning:** `mahjong-bc prepare <parquet|mjai files> -o data/x.npz --workers 8`,
  then `mahjong-bc train data/x.npz -o runs/bcN --steps 50000 --eval-every 2000`.
  Progress is in `runs/bcN/log.jsonl`; `best.pt` / `last.pt` are saved at each eval.
- **PPO:** `mahjong-train --bots 3 --updates 500 -o runs/ppoN`; warm start with
  `--resume runs/bc1/best.pt`. `mahjong-train -h` lists every option.
- **League PPO:** `mahjong-league --resume runs/bc1/best.pt --opponents runs/bc1/best.pt
  -o runs/leagueN` (learner vs a PFSP pool of frozen checkpoints and its own snapshots).
  Continue a stopped run from one of its checkpoints with `--resume runs/leagueN/uNNNNN.pt
  --anchor runs/bc1/best.pt` (the update count carries over; the KL anchor stays the start).
  Start long runs with `systemd-run --user --unit=NAME ...` (output to a file): a plain
  `nohup ... &` from an agent's shell dies when the agent's session scope ends.
- **Evaluate a checkpoint:** use it as `ckpt:PATH` in `mahjong-eloworld` or
  `python -m mahjong_playground.evaluate`.
- Training is CPU-bound on this laptop. If the power profile throttles it, tell the
  owner; never change the profile yourself.

## Touch the GUI

- Backend: `web/server.py` (`Session` holds state under a lock; seats come from
  `make_agent`), `web/api.py` (`dispatch`: every `/api/*` route, shared by the local HTTP
  server and the website's Pyodide worker, so add endpoints there), the seat menu from
  `web/seats.py`, the Results tab from `web/results.py`. Frontend: plain JS in
  `web/static/` (`app.js` play view, `results.js`, `analyze.js`, `room.js`, `sound.js`,
  `scenario.js`), no build step, no framework; new static files need a `<script>` tag in
  `index.html` and an entry in `test_static_files_served`.
- Run: `scripts/gui.sh` (adds Mortal and checkpoints as seats) or `mahjong-gui`, open
  http://127.0.0.1:8765. Backend tests: `tests/test_web.py`, `tests/test_results.py`,
  `tests/test_rooms.py`.
- JS: pure parts are tested with Node (`node --test site/web.test.mjs site/room.test.mjs`;
  `web.js` and `room.js` export them when loaded in Node). Check other JS with `node
  --check`, and the rendered page with headless Chromium (`chromium --headless=new
  --virtual-time-budget=8000 --screenshot=...`; Firefox's headless screenshot doesn't wait
  for scripts).
- Rooms (#149): what a guest may see or do is decided in Python (`Session.guest_view`,
  `/api/guest/*`), never in `room.js`; the room layer only fills in the guest's seat. To
  try one end to end, open the host page and a guest page (`#room=<id>`) in two separate
  browser profiles (localStorage keeps a guest's seat token); it needs internet access for
  PeerJS's signalling server. Playwright with the cached Chromium can drive both pages.
  Keep room messages small: a data channel silently drops a message that is too big (the
  full `/api/bots` list, ~150 KB, never arrived, so a guest's page hung in `init()`). Guests
  get the slim bot list, the host answers anything over `MAX_MSG` with an error, and guest
  requests time out after `REQUEST_MS`.
- The GUI must still start without torch, the C++ core, Mortal or Elo World results;
  those features hide themselves.

## Port or optimise a hot path

Profile first (`python -m cProfile -s tottime bench/bench_random_play.py --rounds 200`),
compare against `docs/performance.md`, keep flat ints/lists, and prefer moving work into
C++ over micro-optimising Python. Record new numbers in `docs/performance.md`.

## Build the core for the browser

The website (#129) runs the C++ core in Pyodide. Build the wheel with `pyodide-build`
(Pyodide 0.29.5, Python 3.13):

```bash
uv venv --python 3.13 /tmp/pyo && . /tmp/pyo/bin/activate && uv pip install pyodide-build
pyodide xbuildenv install 0.29.5 && pyodide xbuildenv install-emscripten
source ~/.cache/pyodide-build/.pyodide-xbuildenv-*/0.29.5/emsdk/emsdk_env.sh
pyodide build -o dist cpp    # → dist/*pyemscripten_2025_0_wasm32.whl
```

There are no threads in the browser: the CMake file skips `Threads` under Emscripten and
`odds()` runs single-threaded there (same numbers as native with `threads=1`). Never add
a code path that needs threads without a single-threaded fallback, in C++ or in Python
(`ThreadPoolExecutor` can't start threads in Pyodide either).

## Refresh the website's Elo World results

The website reads a snapshot, not `games.jsonl`. After a tournament:

```bash
python -m mahjong_playground.web.snapshot eloworld/full site/data/eloworld.json
```

Commit the JSON (about 200 KB). The next push to `main` republishes the site. Code that
only works in the downloadable app checks `sys.platform == "emscripten"` and says so on the
website (see `seats.network_status`, `fetch.CITYLOGS_GUIDE`, `results.H2H_WEB`). Keep every
website path single-threaded.

## Import games or play Mortal

- `mahjong-import record.json -o imported/` for tenhou.net/6 JSON; mjai logs via
  `importers.mjai.import_mjai`.
- Mortal: build `libriichi` (`cargo build -p libriichi --lib --release`, copy the `.so`
  into `Mortal/mortal/`), set `MORTAL_DIR`, and pass `mortal:/path/model.pth` as a bot name.
  ~75 ms per decision on one thread.
