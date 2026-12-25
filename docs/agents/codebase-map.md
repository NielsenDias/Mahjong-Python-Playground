# Codebase map

File-by-file guide to `src/mahjong_playground/`, `cpp/`, `tests/` and `bench/`, plus how
the pieces connect. For engine internals (state layout, phases, action ids) read
`docs/architecture.md`; for usage read `README.md`.

## Layers

```
            web/ (GUI)   tui.py   arena/ (Elo World)   train/ (PPO, BC)   stats / wall_analysis
                 \          |          |                    |                    /
                  agents.py + observation.py + runner.py + log.py   env.py / encode.py / rewards.py
                                       |                               |
                         game.py (full game)  <---- native.py ---->  cpp/ (mahjong_core)
                                       |
                    engine.py (one round)  hand.py  tables.py  scoring.py
                    actions.py  config.py  rng.py  tiles.py
```

Arrows point down only: lower layers never import upper ones.

## Engine core

| File | Role | Notes |
|---|---|---|
| `tiles.py` | tile ids 0–135, types 0–33, `parse_tiles` / `tiles_to_string` | red fives are ids 16, 52, 88 (`0m/0p/0s`) |
| `config.py` | `RuleConfig` (frozen dataclass), `DEFAULT_RULES` | Tenhou-style defaults; fields include aka, kuitan, game_length, uma, multiple_ron, abortive_draws, pao, renhou |
| `rng.py` | splitmix64 PRNG + Fisher–Yates | shared bit for bit with C++; never use `random` in the engine |
| `tables.py` | per-suit base-5 lookup tables for agari/shanten | generated once, cached in `~/.cache/mahjong_playground/` |
| `hand.py` | agari, shanten, waits on 34-count arrays | ~1 µs shanten, ~0.15 µs agari |
| `actions.py` | the 81-action space, `mask_to_list`, `action_name` | 0–36 discards, 37 riichi, 38–40 chi, 41 pon, 42 daiminkan, 43–76 self-kan, 77 tsumo, 78 ron, 79 kyuushu, 80 pass |
| `engine.py` | `GameState`: one round as a phase state machine; `step(player, action)` | biggest file (~900 lines); call windows collect all decisions before resolving |
| `scoring.py` | bridge from engine state to the `mahjong` library's calculator | Python path only; C++ has a native port (`cpp/src/score.cpp`) |
| `game.py` | `Game`: hanchan/tonpuusen, dealer rotation, honba, end conditions, uma/oka ranking | `Game.to_act()`, `legal_actions(p)`, `step(p, a)` |
| `testing.py` | build deterministic walls for tests/benchmarks | used heavily by `tests/test_rules.py` |

## Agents, logs, replays

| File | Role |
|---|---|
| `observation.py` | `Observation`: zero-copy per-player view (own hand + public info only) |
| `agents.py` | `Agent` base (`act(obs, mask) -> action`), `RandomAgent`, `RuleBasedAgent`, `HeuristicAgent` (efficiency + push/fold, `explain=True` gives reasoning for the GUI) |
| `runner.py` | `Table` drives four agents and records a log; `play_game(agents, seed)` |
| `log.py` | `GameLog`: seed + rules + packed `seat << 7 \| action` list; `replay()` rebuilds every state |
| `stats.py` | `StatsTracker`, per-agent win/deal-in/riichi/call rates, CSV/parquet; `python -m mahjong_playground.stats` |
| `wall_analysis.py` | per-seat wall favourability, shuffle uniformity chi-square |
| `favour.py` | `round_favour`: starting stats + wall favour of a full or partly known wall (random fills, native playouts in a thread pool); `fair_deal_test`: starting shanten vs fair shuffles (exact) |
| `evaluate.py` | average rank etc. of an agent vs fixed opponents over fixed seeds |
| `odds.py` | GUI win odds: Monte Carlo playouts in the C++ core (`cpp/src/odds.cpp`); `viewer=seat` mode (move review): hidden tiles redealt from that seat's view (`GameState::redraw_hidden`, riichi hands kept tenpai), playouts paired by seed, per-playout `ranks` |

## RL interface and C++ core

| File | Role |
|---|---|
| `encode.py` | `Encoder`: 49 planes × 34 + 31 scalars = 1697 floats; optional oracle planes |
| `rewards.py` | `RewardConfig`: score deltas, final points, Tenhou placement rewards |
| `env.py` | `MahjongEnv` (opponents auto-played), `VectorEnv`, `SubprocVectorEnv` (batch buffers in shared memory, #75), `mask_to_array` |
| `pz.py` | PettingZoo AEC env (`rl` extra) |
| `native.py` | loads `mahjong_core`; `NativeGame`, `NativeVectorEnv` (drop-in), `make_rules`, `use_library_scorer` |
| `cpp/src/mj.hpp`, `mj.cpp` | C++ engine, game, encoder, rewards, `VecEnv` (with native heuristic bot seats), `heuristic_act` |
| `cpp/src/score.cpp` | native port of the `mahjong` library scorer |
| `cpp/src/odds.cpp` | Monte Carlo win odds |
| `cpp/src/bindings.cpp` | nanobind module `mahjong_core` |

Build: `pip install ./cpp` (C++20, nanobind, CMake via scikit-build). Parity tests skip
when the core is not installed.

## Training (`train/`, needs the `train` extra)

| File | Role |
|---|---|
| `model.py` | `NetConfig`, `PolicyNet` (residual 1-D conv over 34 tile columns, policy + value heads), `save_checkpoint` / `load_checkpoint` (`{"net", "state_dict", "meta"}`) |
| `ppo.py` | `PPOConfig`, `Rollout`, `train()`; CLI `mahjong-train` (self-play or `--bots N` native heuristics, `--resume`) |
| `league.py` | league PPO (#127): learner vs PFSP pool of frozen nets + own snapshots, KL anchor to the start checkpoint; CLI `mahjong-league` |
| `bc.py` | behaviour cloning from mjai logs: `prepare` (replay games → compact `.npz`; optional per-round `learn` mask of target seats), `fabricate` (teacher games), `train` (policy = human move, value = return), `evaluate`; CLI `mahjong-bc` |
| `teacher.py` | network ladder: `TeacherAgent` (a bot with believable `Flaws`), `PROFILES`, `fabricate`, `game_rounds(log)`; `python -m ...teacher export` packages a ladder net |
| `cheater.py` | cheating teacher: `CheatTeacher(rate, seed)` over the Houou network, `deals_in`, `peek`, `wins_soon` (reads `obs._s`; ground truth for #92); `teacher.fabricate("cheater")` writes its oracle dataset; `arena/bots/cheaters.py` registers `cheat-houou(-sometimes)` (tier 5) |
| `styles.py` | style groups of Houou seat-games (calls / riichi / push rates), `STYLES`, `subset`, `player_dataset` (one player's own games); CLI `build` / `player` / `export` |
| `numpy_net.py`, `bc_houou.npz`, `nets/` | the policy net's forward pass in numpy (no torch: website, move review); packaged networks are seats `net:NAME` (optional sampling `temperature`, `net_meta` label/desc); `export_npz.py` writes them from a checkpoint; seat `bc-houou`; oracle networks (cheaters) encode hidden planes from `obs._s`; `make_mix` / `MixAgent` = occasional cheater |
| `agent.py` | `PolicyAgent`, `load_agent("PATH[?sample][&rules=defense+riichi+placement]")`: any checkpoint as an `Agent`, optionally wrapped in `RuledAgent` (plus-bot rule overlays); sets `last_info` (value, top-3 policy) |

BC and PPO checkpoints share the format, so `ckpt:runs/bc1/best.pt` works anywhere a
bot name goes, and `mahjong-train --resume` can warm-start from a BC checkpoint.

## Elo World (`arena/`)

| File | Role |
|---|---|
| `registry.py` | `BOTS`, `@register(name, tier, desc)`, `make(name, seed)` (also `ckpt:PATH`, `mortal:PATH`), `resolve("all,tier2,heuristic")` |
| `bots/base.py` | `SimpleBot` and helpers (`discard_options`, `dora_types`, `pond_counts`) |
| `bots/tier1.py` … `tier4.py`, `book.py` | the bots: tier 1 no-brain, tier 2 shanten-based push/fold personalities, tier 3 single-yaku obsessions, tier 4 table politics / impressions, `book.py` textbook players (`riichi-book-one`), `extra.py` more personalities across tiers 1-4 (#124), `plus.py` the rule mixins (`Kabe`, `Mawashi`, `Lookahead`, `Placement`, `kabe_danger`) and the `book-*` / `heuristic-*` variants (#125), `search.py` tier 5 search bots (#89): `ev-bot` / `monte-carlo` play candidates out with `odds.compute(viewer=…, want_scores=True)`, keeping the hand's action list from `observe` events (a shadow `GameState` fills in call-window passes), and `ukeire-max` |
| `games.py` | `Games`: compact numpy table of results (`from_jsonl`, `from_records`, `only`); what ratings and reports compute from (#126) |
| `blurbs.py` | 3-line strategy notes (idea / why it works / why not) for the profile PDF |
| `descriptions.py` | `describe(name)`: long plain-language rules for every bot, shown in the GUI seat picker (tested to be ≥ 60 words each) |
| `match.py` | duplicate jobs (`pair_jobs`: A B A B and B A B A per seed; `table_jobs`), `play_job`, multi-process `run()` with a `games.jsonl` cache keyed `seats#seed#rules_key` |
| `rating.py` | pairwise wins → Bradley-Terry → Elo scale with bootstrap CIs; head-to-head `matrix` |
| `report.py` | `summarize(records, bots)` → leaderboard rows + matrix; text and standalone HTML |
| `profile.py` | each bot vs three `baseline` players → `profiles.pdf` (`mahjong-profile`) |
| `__main__.py` | CLI `mahjong-eloworld` |

Game records in `games.jsonl`: `{"seats", "seed", "ranking", "points", "stats": [per seat:
rounds, wins, tsumo, deal_ins, riichi, called_rounds, win_points], "key"}`.

## Interop

| File | Role |
|---|---|
| `importers/tenhou6.py` | tenhou.net/6 JSON (Tenhou, Mahjong Soul via tensoul, Riichi City) → `GameLog`; rebuilds walls, replays with legality checks |
| `importers/mjlog.py` | Tenhou mjlog XML → tenhou.net/6 record → `import_tenhou6`, with every round's wall from the shuffle seed (`import_tenhou6(walls=)` checks it against the record) |
| `importers/tenhou_wall.py` | Tenhou's shuffle: MT19937 + SHA-512 → `yama` per round (`seed_walls`), `yama_to_engine` layout, `RINSHAN_ORDER` |
| `importers/fetch.py` | `parse_ref` (Tenhou / Riichi City / Mahjong Soul links and IDs), `fetch_record` (tenhou.net mjlog, CityLogs), `MAJSOUL_HELP` (userscript instead) |
| `importers/mjai.py` | mjai event logs → `GameLog` (used by BC) |
| `importers/paishan.py` | 136-tile wall strings (Mahjong Soul `paishan` order, checked on a real record, or engine order) → engine wall; `to_paishan` inverse |
| `importers/majsoul.py` | Mahjong Soul files saved by the userscript (`majsoul-raw`): small protobuf decoder, hash check of each round's wall, conversion to tenhou.net/6 with complete walls |
| `importers/__main__.py` | CLI `mahjong-import` |
| `exporters/tenhou6.py` | `export_tenhou6(log)`: `GameLog` → tenhou.net/6 JSON (completed rounds only); round-trips through `importers/tenhou6.py` |
| `mjai.py` | `MjaiWriter`, `export_log`, `MjaiAgent` (seat any mjai bot: feeds visible events, maps reactions back to actions; `mortal_action` maps Mortal's 46 Q-value slots to our actions for `last_info`) |
| `mjai_bots.py` | `MortalBackend`, `mortal_agent(weights)`, `find_mortal_dir(weights)` (`MORTAL_DIR`, else `Mortal/mortal` beside the weights folder); `MORTAL_THREADS` |

## Front ends

| File | Role |
|---|---|
| `web/api.py` | `dispatch(session, store, method, path, query, body)`: every `/api/*` route as a plain function (the HTTP handler and the website's browser worker both call it, #129); log export formats, bots and Elo World views |
| `web/server.py` | stdlib `http.server` (static files + `api.dispatch`); one `Session` with a lock, `Session.view(viewer)` per seat; `make_agent(kind)` builds seats (any registry name, `mortal:`/`ckpt:` networks); `normalise_info` turns bot `last_info` into heuristic / policy / Q shapes; endpoints `GET /api/state`, `/api/odds`, `/api/log?format=playground\|tenhou6\|mjai`, `/api/bots`, `/api/eloworld?mode=global\|h2h&bots=`; `POST /api/new`, `/api/act`, `/api/step`, `/api/continue`, `/api/reveal`, `/api/replay/{load,seek,close}` (replay load accepts all three log formats); rooms (#149): seat kind `guest`, `Session.guest_view` / `guest_act` / `continue_round` / `bench`, `odds_visible(viewer)` (odds, wall favour and bot reasoning hidden at a shared table), `POST /api/guest/{state,act,continue,log}` (seat set by the host's room layer) and `/api/room/{seat,bench,odds}`, `?viewer=` on the odds routes; CLI `--eloworld DIR`, `--bot NAME` |
| `web/seats.py` | seat catalog for the GUI: sorted by Elo World rating with skill bands (`band`) for the seat menu, tiers + Networks (`group`) for the Results tab, friendly network labels, `network_status` (file / torch / `MORTAL_DIR` checks) |
| `web/hints.py` | `discard_hints(state, seat)`: every discard's shanten, improving tiles (waits once tenpai), unseen counts, furiten — public info + own hand only (`tests/test_hints.py` scrambles other hands) |
| `web/analyze.py` | Analyze tab: fetches pasted game links/IDs, detects pasted walls / mjlog / tenhou.net/6 / mjai / playground logs, per-round favour, per-game totals, per-account fair-deal test; served by POST `/api/analyze` |
| `web/review.py` | move review: `screen` (numpy BC network on every decision of a seat), `review_job` (the move + the net's top 2 played out from the seat's view, paired), `label_from` (blunder / mistake / brilliant, only clear of noise and unexpected for the network), `Reviewer` (app background thread), `review_jobs` (website: jobs for the odds workers); `GET /api/review`, `/api/review_jobs` |
| `web/review_rules.py` | rule checks of the move review: danger against riichi (genbutsu / suji scale), shanten and acceptance of every discard (`mahjong_core.discard_eval`), network vetoes |
| `web/results.py` | `ResultsStore`: reads an Elo World `games.jsonl` (reloads when it changes, skips torn lines, current rules only); global and head-to-head views |
| `web/static/` | `index.html`, `app.js` (play view), `results.js` (Results tab), `analyze.js` (Analyze tab), `room.js` (multiplayer rooms, #149: PeerJS, host and guest protocol, Room panel; pure core tested by `site/room.test.mjs`), `majsoul-capture.user.js` (Mahjong Soul userscript: saves the raw replay answer), `sound.js` (WebAudio effects), `scenario.js` (tile palette editor), `style.css`, `tiles/*.svg` (public-domain art); plain JS, no build step |
| `web/odds_job.py` | website odds split into jobs: `position_json`, `odds_job(job)` (one worker's share of the samples), `merge_odds(parts)` |
| `web/snapshot.py` | CLI: `results.write_snapshot(src, out)` writes the Elo World snapshot the website reads (`results.SnapshotStore`) |
| `site/` | the website (#129): `build.py` assembles `_site/` (static GUI + wheels + gzipped tables + snapshot + config), `web.js` (browser transport: game worker, odds worker pool, loading and failure screens), `worker.js` (Pyodide worker), `smoke.mjs` (Node smoke test), `web.test.mjs`, `room.test.mjs` (rooms), `data/eloworld.json`; see `site/README.md` |
| `scripts/gui.sh` | launcher: sets `MORTAL_DIR`, adds Mortal weights and `runs/*/best.pt` as `--bot` seats |
| `tui.py` | terminal viewer (`--watch`, `--replay`) |

## Tests and benchmarks

| Path | Covers |
|---|---|
| `tests/test_engine.py`, `test_rules.py`, `test_pao_renhou.py` | engine and rule scenarios on hand-built walls |
| `tests/test_hand.py`, `test_tiles.py` | agari/shanten/waits vs the `mahjong` library, tile helpers |
| `tests/test_native.py`, `test_scorer.py` | Python ↔ C++ parity, native scorer vs library |
| `tests/test_agents.py`, `test_bots.py`, `test_arena.py` | agents, logs, every registered bot, tournaments/ratings |
| `tests/test_rl.py`, `test_train.py`, `test_bc.py` | encoding/leaks/envs, PPO, BC |
| `tests/test_import.py`, `test_mjai.py` | importers, mjai bridge (fixtures in `tests/data/`) |
| `tests/test_web.py`, `test_odds.py`, `test_analytics.py` | GUI backend, win odds, stats |
| `tests/test_review.py`, `test_odds_viewer.py`, `test_numpy_net.py` | move review: labels, viewer-mode playouts, numpy network vs torch, `net:` seats |
| `tests/test_cheater.py` | cheating teacher: deal-in check, never deals in, determinism, cheater dataset with oracle planes |
| `tests/test_teacher.py`, `test_styles.py` | network ladder: teachers, fabricated datasets, style features and groups, learn masks |
| `bench/` | `bench_random_play.py`, `bench_env.py` (`--native`), `bench_representation.py`, `test_micro.py` |
| `examples/` | `selfplay_ppo.py` (minimal PPO), `mahjong_lib_examples.py` |
