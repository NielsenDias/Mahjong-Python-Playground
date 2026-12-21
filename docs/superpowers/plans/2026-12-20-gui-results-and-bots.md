# GUI results page, every bot at the table, GUI backlog — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An Elo World Results tab in the GUI (global vs head-to-head, pick bots and
stats), every bot and network seatable with long rule descriptions, network reasoning in
"Last moves", sounds (#70), a click-to-place scenario editor, tenhou.net/6 export (#71)
and log export/open in three formats (#72).

**Architecture:** Python owns all numbers: a cached `ResultsStore` reuses
`arena.report.summarize`; a seat catalog merges the registry, `--bot` flags and networks
found in the results file. The frontend stays plain JS with no build step, split into
focused files (`app.js` play, `results.js`, `sound.js`, `scenario.js`) loaded by
`index.html`.

**Tech Stack:** Python ≥ 3.11 stdlib `http.server`, numpy, optional torch / Mortal
(`MORTAL_DIR`), plain JS + SVG/CSS, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-20-gui-results-and-bots-design.md`

## Global Constraints

- Branch `gui-results-bots`; ruff (`E,F,W,I,B,UP,SIM,PERF`, line length 100) and `pytest -q` green after every task.
- No frontend framework, chart library or build step; no audio files (WebAudio synth only).
- The GUI must start and play when torch, the C++ core, `MORTAL_DIR` or the results folder are missing; dependent features hide or show a short message.
- Results numbers for the global field must equal `summarize(current-rules records, all bots in them)` (same code as `mahjong-eloworld`).
- Only games whose cache key ends with the current `rules_key(DEFAULT_RULES)` count.
- Results folder default `eloworld/full` (CLI `--eloworld DIR`), relative to CWD.
- Long descriptions: every registry bot, ≥ 60 words, describing discards, calls, riichi, defence/folding and win-taking as the code does them.
- Network seats: `ckpt:PATH` (PPO/BC) and `mortal:PATH`; Mortal only when `MORTAL_DIR` is set. Labels: "Mortal v4 (582k)" for `mortal_582500.pth`, "Mortal v3" for `mortal3.pth`, otherwise "Mortal (<file stem>)"; `ckpt:` → "Network <parent dir>/<file>" (e.g. "Network bc1/best.pt").
- Mortal decision info is labelled as Q-values, never as probabilities.
- Defaults unchanged: seats human + 3 × heuristic.

## Review Focus

1. Results folder missing, empty or containing only stale-rules games → Results tab says "No Elo World results in <dir>", GUI otherwise normal. (Task 1)
2. Head-to-head pick where some bots never met, or a single bot → rows with `games: 0` and `null` matrix cells, HTTP 200, no exception. (Task 1)
3. `games.jsonl` grows while the GUI runs (tournament in progress), last line torn → next request reloads by mtime and skips the torn line. (Task 1)
4. Choosing a Mortal / `ckpt:` seat that can't load (no `MORTAL_DIR`, no torch, file deleted) → `/api/new` returns 400 with the reason and the current game is untouched. (Task 2)
5. Exporting a game that is not finished → tenhou.net/6 contains only completed rounds; mjai and playground formats include everything so far; all three download without error. (Tasks 5, 6)

---

### Task 1: Results store and `tsumo_rate`

**Files:**
- Create: `src/mahjong_playground/web/results.py`
- Modify: `src/mahjong_playground/arena/report.py` (`summarize` rows)
- Test: `tests/test_results.py`

**Interfaces:**
- Consumes: `arena.match.rules_key`, `arena.report.summarize`, `config.DEFAULT_RULES`.
- Produces:
  - `summarize` rows gain `"tsumo_rate": tsumo / rounds` (4 decimals).
  - `class ResultsStore(path: str)` (path = folder containing `games.jsonl`):
    - `available() -> bool`
    - `bots() -> list[str]` (every bot in current-rules records, sorted by global Elo)
    - `view(bots: list[str], mode: Literal["global", "h2h"]) -> dict` returning
      `{"mode", "bots", "rows", "matrix", "games", "dir"}`; rows are `summarize` rows;
      `matrix` is restricted to `bots` in both modes; `games` = records used.
    - Unknown bot names raise `ValueError`.

- [ ] **Step 1: Write failing tests** in `tests/test_results.py`, building a temp folder by
  running `arena.match.run(pair_jobs(["random","tsumogiri","heuristic"], range(2)), DEFAULT_RULES, 1, path)`:
  - `test_global_matches_summarize`: `store.view(["heuristic","random"], "global")["rows"]` equal the rows for those bots in `summarize(all_records, all_bots)` (same elo/lo/hi).
  - `test_h2h_uses_only_games_among_picks`: `view(["heuristic","random"], "h2h")["games"]` == number of records whose seats ⊆ the two bots (4).
  - `test_stale_rules_ignored`: a record with key suffix `#0000000000` appended → not counted.
  - `test_missing_dir_unavailable`: `ResultsStore(tmp/"nope").available() is False`, `bots() == []`.
  - `test_h2h_never_met`: picks `["random"]` alone → `rows[0]["games"] == 0`; picks with a bot absent from h2h games return `None` matrix cells.
  - `test_reload_on_mtime_and_torn_line`: append a valid record plus a torn line `'{"seats": ['`, bump mtime → `games` grows by 1, no exception.
  - `test_unknown_bot_raises`: `pytest.raises(ValueError)`.
  - `test_summarize_has_tsumo_rate`.
- [ ] **Step 2:** `pytest tests/test_results.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement.** Load with `arena.match.iter_records`/`load_records` semantics (skip torn lines), filter on `key.endswith("#" + rules_key(DEFAULT_RULES))`, cache by `(mtime, size)`; cache the global summary (bootstrap 100) per load; h2h uses `bootstrap=50`. Add `tsumo_rate` to `summarize`.
- [ ] **Step 4:** `pytest tests/test_results.py tests/test_arena.py -q` → PASS. Time `view(<5 bots>, "h2h")` on `eloworld/full` if present: < 1 s.
- [ ] **Step 5: Commit** `Results store for the GUI: global and head-to-head Elo World views`.

### Task 2: Seat catalog, network seats, new endpoints, launcher

**Files:**
- Create: `src/mahjong_playground/web/seats.py`, `scripts/gui.sh`
- Modify: `src/mahjong_playground/web/server.py` (`make_agent`, `Session.new`, `Handler.do_GET`, `serve`, `main`)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `arena.registry.BOTS/make`, `ResultsStore` (Task 1), `arena.descriptions.describe` (Task 4; until then `seats.py` falls back to `BotSpec.desc`).
- Produces:
  - `network_label(name: str) -> str` (labels per Global Constraints).
  - `network_description(name: str) -> str` (hand-written text for Mortal / `ckpt:`, plus the path).
  - `seat_catalog(extra: list[str], results_bots: list[str]) -> list[dict]`: entries `{"name", "label", "tier", "group", "desc", "long", "available", "reason"}`; groups `"Tier 1"…"Tier 4"`, `"Book"` if applicable, `"Networks"`; network entries deduplicated, `available=False` with `reason` when the file is missing, `MORTAL_DIR` unset or torch absent.
  - `make_agent(kind, seed)`: `human`, `heuristic` (explaining `HeuristicAgent(explain=True)`), legacy `random`/`rule:*` unchanged; everything else via `registry.make`. Errors become `ValueError` with a readable message.
  - `GET /api/bots` → `{"bots": seat_catalog(...)}`.
  - `GET /api/eloworld?bots=a,b&mode=global|h2h` → `ResultsStore.view(...)`; no `bots` → all; unavailable → `{"available": false, "dir": ...}`; bad names → 400.
  - CLI: `--eloworld DIR` (default `eloworld/full`), `--bot NAME` (repeatable). `serve(..., eloworld: str, extra_bots: list[str])`.
  - `scripts/gui.sh`: sets `MORTAL_DIR=${MORTAL_DIR:-$HOME/Documents/git/ext/Mortal/mortal}`, passes `--bot mortal:` for each `*.pth` in `${MORTAL_WEIGHTS:-$HOME/Documents/git/ext/weights}` and `--bot ckpt:` for each `runs/*/best.pt`, then `exec mahjong-gui "$@"`.

- [ ] **Step 1: Failing tests** in `tests/test_web.py`:
  - `test_catalog_has_every_registry_bot`: names ⊇ `BOTS`; every entry has non-empty `label`, `group`, `desc`.
  - `test_network_labels`: `network_label("mortal:/x/mortal_582500.pth") == "Mortal v4 (582k)"`, `"mortal:/x/mortal3.pth" → "Mortal v3"`, `"ckpt:runs/bc1/best.pt" → "Network bc1/best.pt"`.
  - `test_mortal_unavailable_without_env` (monkeypatch `MORTAL_DIR` unset) → `available is False`, `reason` mentions `MORTAL_DIR`.
  - `test_new_with_registry_bots_plays`: `Session.new({"seats": ["riichi-book-one","tanyao-only","coward","random"]})` then `play_out` finishes.
  - `test_new_with_bad_seat_keeps_game`: `pytest.raises(ValueError)` for `"mortal:/nope.pth"`; `s.game` is the previous game object.
  - `test_http_bots_and_eloworld`: HTTP smoke on `/api/bots` and `/api/eloworld` with a temp results folder (reuse Task 1 helper) and with a missing folder (`available: false`).
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement.** In `Session.new`, build all agents before replacing `self.table` so a failure leaves the game untouched.
- [ ] **Step 4:** `pytest tests/test_web.py -q` → PASS; `bash -n scripts/gui.sh`.
- [ ] **Step 5: Commit** `GUI: every bot and network seatable; /api/bots and /api/eloworld`.

### Task 3: Network reasoning in "Last moves" (#83)

**Files:**
- Modify: `src/mahjong_playground/web/server.py` (`Session.step_bot` info normalisation), `src/mahjong_playground/mjai.py` (`MjaiAgent.act` sets `last_info`)
- Test: `tests/test_web.py`, `tests/test_mjai.py`

**Interfaces:**
- Produces: bot info objects sent to the browser in `last[p]["info"]` take one of three shapes:
  - heuristic (unchanged): `{"shanten", "defending", "candidates": [{"action","name",...}]}`
  - policy: `{"kind": "policy", "value": float, "top": [{"action","name","p"}]}` (from `PolicyAgent.last_info` `{"value","policy":[[a,p],...]}`)
  - mortal: `{"kind": "q", "top": [{"action","name","q"}]}` (top 3 by Q).
- `mortal_action(idx: int, mask: int, phase_is_call: bool) -> int | None` in `mjai.py`: Mortal's 46 actions → ours: 0–36 same; 37 riichi; 38–40 chi low/mid/high; 41 pon; 42 kan → 42 (daiminkan) in a call window, else the single legal self-kan in `mask` (None if several); 43 hora → 78 in a call window else 77; 44 ryukyoku → 79; 45 none → 80. Verify against Mortal's `libriichi` action table before relying on it.
- `MjaiAgent.act` reads `reaction["meta"]["q_values"]` + `meta["mask_bits"]` (q-values listed in ascending order of set mask bits) when present and sets `self.last_info = {"q": [(our_action, q), ...]}`; absent meta → `last_info = None`.

- [ ] **Step 1: Failing tests:**
  - `test_mortal_action_mapping`: table cases (discard 5, red 34, riichi 37, chi 39, kan in call → 42, kan on own turn with one legal self-kan of type 9 → 52, hora call → 78, hora own turn → 77, 44 → 79, 45 → 80).
  - `test_mjai_agent_reports_q_values`: fake backend returning `{"type":"dahai",...,"meta":{"q_values":[0.1,0.9],"mask_bits":(1<<3)|(1<<7)}}` → `last_info["q"]` contains `(7, 0.9)`.
  - `test_step_bot_normalises_policy_info`: a stub agent whose `last_info={"value":0.2,"policy":[[3,0.5],[80,0.3]]}` → `last[p]["info"] == {"kind":"policy","value":0.2,"top":[{"action":3,"name":action_name(3),"p":0.5}, ...]}`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement** mapping, meta parsing and normalisation (`_normalise_info(info) -> dict | None` in `server.py`).
- [ ] **Step 4:** `pytest tests/test_mjai.py tests/test_web.py -q` → PASS. If `MORTAL_DIR` is set locally, play one GUI-session game with a Mortal seat and confirm Q info appears for ≥ 90% of its multi-option decisions.
- [ ] **Step 5: Commit** `GUI: show network value/policy and Mortal Q-values in Last moves (#83)`.

### Task 4: Long bot descriptions

**Files:**
- Create: `src/mahjong_playground/arena/descriptions.py`
- Test: `tests/test_descriptions.py`

**Interfaces:**
- Produces: `DESCRIPTIONS: dict[str, str]` (Markdown-free plain paragraphs separated by `\n\n`), `describe(name: str) -> str` (long text, falling back to `BOTS[name].desc`). Registry bots only: `arena` must not import `web`, so network descriptions stay in `web/seats.py`.

Write each description by reading the bot's code (`arena/bots/tier*.py`, `book.py`, `registry.py`, `agents.py` for heuristic/random/rule bots). Cover, in this order: how it picks discards; when it calls (chi/pon/kan); riichi policy; defence/folding; when it takes or refuses wins; quirks. Do it in sub-steps by file so each can be checked against its code.

- [ ] **Step 1: Failing test** `test_every_bot_described[tier]` parametrised over tiers present in `BOTS`: each bot of that tier has `DESCRIPTIONS[name]` with ≥ 60 words; plus `test_no_unknown_names` (every key in `DESCRIPTIONS` is in `BOTS`).
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** registry built-ins + tier 1 (`registry.py`, `tier1.py`).
- [ ] **Step 4:** tier 2 + `book.py`.
- [ ] **Step 5:** tier 3.
- [ ] **Step 6:** tier 4.
- [ ] **Step 7:** `pytest tests/test_descriptions.py -q` → PASS; wire `seats.seat_catalog` `long` field to `describe`; `pytest tests/test_web.py -q` → PASS.
- [ ] **Step 8: Commit** `Long rule descriptions for every Elo World bot`.

### Task 5: tenhou.net/6 export (#71)

**Files:**
- Create: `src/mahjong_playground/exporters/__init__.py`, `src/mahjong_playground/exporters/tenhou6.py`
- Test: `tests/test_export.py`

**Interfaces:**
- Consumes: `GameLog`, `Game`, importer format notes in `importers/tenhou6.py` docstring (tile codes 11–47, 51–53 red, 60 tsumogiri; `c`/`p`/`m` in takes, `r`/`a`/`k` in discards; letter position = source seat; daiminkan leaves a 0 in discards).
- Produces: `export_tenhou6(log: GameLog) -> dict` with `title`, `name` (log agents), `rule` (`disp` with 東/南 and red-five flag `aka`), `log`: one 17-entry list per **completed** round (`[kyoku, honba, sticks]`, start scores, dora indicators revealed, ura (winners in riichi only), per seat haipai/takes/discards, result `["和了", deltas..., [winner, from, pao, "<cost string>", yaku...]]` or `["流局"|abort name, deltas]`).

- [ ] **Step 1: Failing tests:**
  - `test_roundtrip_fixtures[file]` over every `tests/data/tenhou6/*.json`: `import_tenhou6(export_tenhou6(import_tenhou6(rec).log)).log.actions == import_tenhou6(rec).log.actions` and per-round deltas equal.
  - `test_roundtrip_played_games[seed]` seeds 0–7 with four `HeuristicAgent`s plus seed 8 with `RandomAgent`s (calls, kans): import of the export reproduces the same actions, scores and `final_points`, no warnings.
  - `test_unfinished_game_exports_completed_rounds`: a log cut mid-round 2 → export has exactly the completed rounds.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement** by replaying the log through `Game` and recording per-seat haipai/takes/discards with the call letters at the right positions; results from `RoundResult` (deltas, winners, loser, hands' han/fu/yaku).
- [ ] **Step 4:** `pytest tests/test_export.py tests/test_import.py -q` → PASS.
- [ ] **Step 5: Commit** `Export games as tenhou.net/6 JSON (#71)`.

### Task 6: Log export/open formats in the backend (#72)

**Files:**
- Modify: `src/mahjong_playground/web/server.py` (`/api/log`, `Session.load_replay`)
- Test: `tests/test_web.py`

**Interfaces:**
- `GET /api/log?format=playground|tenhou6|mjai` → JSON (playground dict, tenhou6 dict, mjai event list); default playground; unknown → 400.
- `POST /api/replay/load` accepts: playground dict; tenhou6 dict; mjai as a JSON list of events or `{"mjai": "<jsonl text>"}` → `importers.mjai.import_mjai`.

- [ ] **Step 1: Failing tests:** `test_log_formats_download` (mid-game session: all three formats return 200 and parse; tenhou6 round count == completed rounds); `test_replay_loads_mjai` (export a finished session as mjai, load it back, `length` == original action count).
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** `pytest tests/test_web.py -q` → PASS.
- [ ] **Step 5: Commit** `GUI backend: download logs as playground/tenhou.net/6/mjai, open mjai (#72)`.

### Task 7: Frontend — tabs and Results page

**Files:**
- Create: `src/mahjong_playground/web/static/results.js`
- Modify: `index.html` (Play | Results tab bar; `<section id="results-view" hidden>`; script tags), `style.css`, `app.js` (tab switching only)

Behaviour (all data from `/api/eloworld`, `/api/bots`):
- Picker: tier groups with checkboxes, group "all/none" links, search filter, global "All / None / Top 10"; default selection = top 10 by global Elo.
- Mode toggle Global | Head-to-head (radio buttons); stat chooser checkboxes for: Elo (with CI), avg rank, 1st/2nd/3rd/4th %, win %, tsumo %, deal-in %, riichi %, call %, points/game, points/win, games. Default visible: Elo, avg rank, win %, deal-in %, games.
- Sortable table (click header; numeric sort), bar chart (inline SVG) of the stat chosen in a "Chart" select, head-to-head grid (cells coloured crimson→paper→jade like `report._cell_color`, tooltip with share, games and point margin).
- Bot name click opens a side panel with label, group, one-liner and long description.
- Selection, mode and columns persist in `localStorage` (`mjp.results.*`); requests debounced 250 ms; a "computing…" state; message when unavailable or when h2h has < 12 games per pair on average ("few games: wide intervals").

- [ ] **Step 1:** implement; `node --check` on every static JS file → no output.
- [ ] **Step 2:** `pytest tests/test_web.py -q` → PASS (add `test_static_files_served` for `results.js`).
- [ ] **Step 3:** manual check: `scripts/gui.sh --no-browser`, `curl -s localhost:8765/api/eloworld?mode=h2h\&bots=heuristic,random | head -c 300`; owner reviews the page.
- [ ] **Step 4: Commit** `GUI: Results tab with global and head-to-head Elo World stats`.

### Task 8: Frontend — seat selector, descriptions, network info, log menu

**Files:** Modify `app.js`, `index.html`, `style.css`.

- Seat `<select>` built from `/api/bots`: `<optgroup>` per group; unavailable networks disabled with `reason` as title; under each seat a collapsible "How it plays" with the long description. Remove the hard-coded `SEAT_KINDS` list except `human`.
- "Last moves" renders `info.kind == "policy"` as "value +0.20 · discard 5m 50% · pass 30% …" and `info.kind == "q"` as "Q: discard 5m 0.91 · …".
- "Download log" becomes a small menu: Playground JSON, tenhou.net/6, mjai (`.mjson`, one event per line); "Open log…" accepts `.json,.mjson,.jsonl` and sends mjai text as `{"mjai": text}`.
- [ ] **Step 1:** implement; `node --check` → clean. **Step 2:** `pytest tests/test_web.py -q`. **Step 3: Commit** `GUI: seat any bot or network, show how it plays, export/open logs in 3 formats`.

### Task 9: Frontend — sounds (#70)

**Files:** Create `static/sound.js`; modify `index.html`, `app.js`, `style.css`. Sounds are synthesised in code, so there are no audio licences; Task 11 says so in the README.

- `Sound.play(name)` with names `discard`, `call` (chi/pon/kan), `riichi`, `win` (ron/tsumo), `roundEnd`, `yourTurn`; WebAudio oscillators/noise envelopes; `AudioContext` created on first user gesture.
- Triggers from successive `/api/state` views in `render()`: new action count → `discard`/`call`/`riichi` by `last[p].name`; `round_end` appears → `win` if tsumo/ron else `roundEnd`; viewer gains a waiting decision → `yourTurn`. Replay seeking by more than one action → no sounds.
- Throttle: at most one sound per 120 ms; skip all but `win`/`roundEnd`/`yourTurn` when bot speed < 150 ms.
- Controls: mute checkbox + volume slider in `#controls`, persisted as `mjp.sound.muted` / `mjp.sound.volume`.
- [ ] **Step 1:** implement; `node --check`. **Step 2: Commit** `GUI: synthesised sound effects with mute and volume (#70)`.

### Task 10: Frontend — scenario tile editor

**Files:** Create `static/scenario.js`; modify `index.html`, `style.css`.

- Inside "Set up the first hand": a 34-tile palette (+ three red fives) rendered with `tileEl`; clicking a field (seat hand / draws / dora) makes it the target; clicking a palette tile appends its code to the field's text; placed tiles render under the field and remove on click; counter "n/13" for hands, red border when > 13 or when any tile is used more than 4 times across all fields (red five counts toward its five, max 1 each).
- Text inputs remain the source of truth (`parse`/`format` between `123m0p` strings and tile types in JS).
- [ ] **Step 1:** implement; `node --check`. **Step 2:** start a scenario game built only with the palette; `pytest tests/test_web.py -q`. **Step 3: Commit** `GUI: click-to-place tile editor for scenario hands`.

### Task 11: Docs, issues, final verification

**Files:** `README.md` (GUI section: Results tab, seats, sounds, exports, `scripts/gui.sh`; `--eloworld`, `--bot`), `AGENTS.md` / `docs/agents/codebase-map.md` / `docs/agents/workflows.md` (new modules `web/results.py`, `web/seats.py`, `arena/descriptions.py`, `exporters/`; adding a bot now also needs a long description).

- [ ] **Step 1:** docs updates.
- [ ] **Step 2:** `ruff check . && ruff format --check . && pytest -q && pytest -q -m slow` → all pass; `pytest -q tests/test_native.py` → pass.
- [ ] **Step 3:** whole-branch review (fresh reviewer), fix findings.
- [ ] **Step 4: Commit**, push, PR against `main` with `Closes #70, #71, #72, #83`, test plan and screenshots described in text.
