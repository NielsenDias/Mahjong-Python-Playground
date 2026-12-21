# GUI: Elo World results page, every bot at the table, live-game polish

Date: 2026-12-20. Status: approved 2026-12-20 (with #71 export folded in).

## Intent

The Elo World results (64 bots, ~12k games in `eloworld/full/games.jsonl`) are only
readable as a long terminal table or the static `report.html`. The user wants to explore
them inside the game GUI (`mahjong-gui`): pick which bots to compare, pick which stats to
look at, and switch between the bots' global standing and how they do against each other
only. They also want to play against every bot we have, and to understand what each bot
actually does, in more than one line. While in the GUI code, fold in the GUI work that
earlier PRs/issues deferred, so the live game improves in one pass.

## Goals

1. **Results tab** in the GUI with:
   - bot picker (checkboxes grouped by tier, search box, tier / all / none shortcuts);
   - **Global ↔ Head-to-head** toggle:
     - *Global*: ratings and stats from the whole field, rows filtered to the picked bots
       (numbers match `mahjong-eloworld` / `report.html`);
     - *Head-to-head*: everything re-computed from only the games whose four seats are all
       picked bots;
   - stat chooser selecting visible columns: Elo + 95% CI, average rank, 1st/2nd/3rd/4th
     shares, win %, tsumo %, deal-in %, riichi %, call %, points per game, points per win,
     games;
   - sortable table, a bar chart of the currently chosen stat, and the head-to-head grid
     (pair score matrix, same definition as the report's heatmap) for the picked bots;
   - click a bot name → its long description;
   - visible game counts and CIs, with a note when a head-to-head selection rests on few
     games (3 seeds = 6 games per pair).
2. **Every bot in the seat selector**: all registry bots grouped by tier (`<optgroup>`),
   plus `mortal:` checkpoints and `ckpt:` networks when available. The chosen bot's long
   description shows under the seat. Defaults stay human + 3 × heuristic.
3. **Long bot descriptions**: a multi-paragraph rules write-up per registered bot
   (discard choice, calls, riichi, folding/defence, win-taking, any special quirks),
   written from each bot's actual code, used by both the seat selector and the Results tab.
4. **Deferred GUI work folded in**:
   - **#83 Play against trained checkpoints in the GUI**: `ckpt:PATH` and `mortal:PATH`
     seats; the "Last moves" panel shows a network's value and top-3 actions with
     probabilities (`PolicyAgent.last_info`), the way it already shows heuristic reasoning.
   - **#70 Sound effects**: WebAudio-synthesised sounds (no audio files): discard clack,
     call announcements (chi/pon/kan/riichi/ron/tsumo), win/round-end jingle, your-turn
     cue; mute toggle + volume slider persisted in `localStorage`; audio starts after the
     first user interaction; throttled/skipped at high bot speed and fast replay seeking.
   - **Scenario editor (deferred in #63)**: a click-to-place tile palette for the
     "Set up the first hand" fields (pick a target field, click tiles to append, click a
     placed tile to remove, live count / validity). The text inputs remain and stay in sync.
   - **#71 Export to tenhou.net/6** (added at the owner's request with the rest of the
     GUI backlog): a `GameLog → tenhou.net/6 JSON` exporter, the inverse of
     `importers/tenhou6.py`, so games can be reviewed in Mortal / NAGA / mjai-reviewer.
     Round-trip test: import → export → import gives identical actions and results.
   - **Log export menu in the GUI**: "Download log" offers playground JSON, tenhou.net/6
     JSON and mjai (`mjai.export_log`, already built in #107; closes #72). "Open log…" also
     accepts mjai files (`importers/mjai.py`).

## Non-goals

- No new tournament runs, no change to how Elo World plays or stores games.
- No frontend framework or build step; stays plain JS/CSS served by the stdlib server.
- No TUI changes beyond what falls out for free (it may accept registry names if trivial).
- "Fun stats" from #84 (most dealt-into bot, hitman victims, streaks) are not required.

## Anti-goals

- Results numbers that disagree with `mahjong-eloworld`'s report for the same games.
- Mixing games played under different rules (cache keys carry a rules hash; only the
  current rules' games count).
- Descriptions that paraphrase the old one-liners instead of the code's real behaviour.
- The live game getting slower or the GUI failing to start when torch / Mortal / the
  results folder are absent: those features hide or degrade with a short message.

## Constraints

- GUI is `src/mahjong_playground/web/` (`server.py` stdlib HTTP server, `static/app.js`,
  `index.html`, `style.css`); seats are built by `make_agent` in `server.py`.
- Bots live in `arena/registry.py` (`BOTS`, `make`, `resolve`); one-liners there and
  3-line notes in `arena/blurbs.py` (profile PDF).
- Stats/ratings come from `arena/report.summarize` and `arena/rating`; reuse them.
  Measured: loading 12k games 0.44 s; full 64-bot summary 0.62 s; 5-bot subset 0.07 s.
- Mortal needs `MORTAL_DIR` (Mortal's `mortal/` dir with `libriichi.so`), torch, ~75 ms
  per decision, ~400–550 MB RAM per process. The machine has little free RAM.
- Everything must pass `ruff` and the existing `pytest` suite; add tests for new server
  endpoints and the description coverage.

## Approaches

1. **Server computes on request with the existing report code (chosen).** One source of
   truth for the maths, subsets cost < 1 s.
2. Precompute all subsets: impossible (combinatorial).
3. Ship raw games to the browser and re-implement Bradley-Terry + bootstrap in JS:
   duplicates the rating code and invites drift.

## Decided design

- **Server**
  - `--eloworld DIR` option (default `eloworld/full` relative to CWD); games loaded lazily,
    filtered to the current `rules_key`, cached in memory and reloaded when the file's
    mtime changes.
  - `GET /api/eloworld?bots=a,b,c&mode=global|h2h` → `{mode, bots, rows, matrix, games}`.
    Global: full-field summary cached once, rows filtered. H2H: `summarize` over records
    whose seats ⊆ picked bots (bootstrap kept modest so it stays fast).
  - `GET /api/bots` → every seatable bot: name, tier, one-liner, long description, plus
    available `ckpt:` / `mortal:` entries and whether they can load.
  - Extra seats come from CLI flags (`--bot mortal:PATH`, `--bot ckpt:PATH`, repeatable)
    and/or auto-discovery of `runs/*/best.pt`; Mortal entries only when `MORTAL_DIR` is set.
  - `make_agent` delegates to `registry.make` for registry/`ckpt:`/`mortal:` names, keeping
    `human` and the explaining heuristic as today.
- **Frontend**: Play | Results tabs; Results built as described in Goals; chart and grid
  drawn with plain SVG/CSS (no chart library).
- **Descriptions**: new `arena/descriptions.py` (`DESCRIPTIONS: dict[str, str]`), test
  asserting every registered bot has one.

## Calls made after the builder check (author's calls, open to correction)

- **Global field** = every bot that appears in the current-rules games of the results
  file (registry bots plus any `ckpt:` / `mortal:` entries). Today that matches the last
  `summary.json` exactly; the GUI computes from games, not from `summary.json`, so it stays
  consistent with itself if someone later runs a subset into the same folder. Tsumo % is
  computed alongside `summarize`'s output.
- **Networks group**: `ckpt:` / `mortal:` entries are shown under a "Networks" tier in the
  picker and seat selector with friendly labels derived from the file (e.g. "Mortal v4
  (582k)", "Mortal v3", "BC runs/bc1"), full path in a tooltip. Their descriptions are a
  short hand-written text per kind (Mortal / BC / PPO checkpoint) plus the file path; the
  description-coverage test covers registry bots only.
- **Seat offering**: the GUI offers network seats given by `--bot` flags, plus any
  `ckpt:`/`mortal:` entries found in the results file whose files still exist; Mortal ones
  only when `MORTAL_DIR` is set. A small `scripts/gui.sh` launcher sets `MORTAL_DIR` and
  passes the known weights.
- **Mortal in "Last moves"**: show Mortal's top-3 actions from the Q-values its reaction
  `meta` carries, mapped back to our action ids, labelled as Q-values (not probabilities).
  If the meta is missing or a mapping fails, show only the chosen move.

## Left to the builder

- Exact layout/styling of the Results tab, chart and grid within the existing look.
- Sound synthesis details and the exact speed threshold for skipping sounds.
- Bootstrap count for head-to-head (anything that keeps a request under ~1 s).
- Whether auto-discovery of `runs/*/best.pt` is worth it beyond the `--bot` flag.
