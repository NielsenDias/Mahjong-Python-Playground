# Analysis tab: wall favourability and cheat spotting

Date: 2026-12-21. Owner: NielsenDias. Status: draft for approval.

## Intent

A third GUI tab, **Analyze**, next to Play and Results. The owner plays on Tenhou,
Mahjong Soul and Riichi City and wants to check, for any game there:

1. **Was the wall fair?** Paste a wall (or a game log) and see which seat the deal and
   the draws favoured.
2. **Did anyone cheat?** Paste one or more game logs and see whether any player's moves
   suggest they knew things they shouldn't: the wall's upcoming tiles, or tiles in
   other players' hands.

It must be **plug and play**: paste (or drop a file), get the answer; no settings needed.
The win-odds panel on the Play tab stays where it is (it shows at all times since #131).

## Goals

- Paste a wall string → per-seat favourability for that hand.
- Paste one or more logs → favourability for every round, plus a per-player integrity
  report: an overall evidence level, what each detector found, and the flagged moves,
  each one click away from the replay at that move.
- Evidence that **compounds**: several detectors, each adding to one per-player score, so
  that one or two games can already give strong evidence against a blatant cheater.
- Explain the numbers on the tab itself (what "wall favours" and each detector measure).

## Non-goals

- Not an anti-cheat service and not proof. Wording says "unusual" and "how likely by
  chance", never "cheater".
- No scraping or downloading from the clients; the owner exports the logs.
- No three-player (sanma) support.

## Anti-goals (a failure even if it works)

- **Flagging strong honest players.** Good reads and lucky streaks must not look like
  cheating. Every detector is calibrated on honest human games (Tenhou Houou, already in
  `data/houou/`) so that honest players are flagged rarely and at a known rate.
- Opaque output: a score with no moves to look at.

## Inputs (auto-detected from the pasted text)

| Input | Where it comes from | What we learn |
|---|---|---|
| tenhou.net/6 JSON (one game, or several pasted together / a JSON array / several files) | Tenhou; Mahjong Soul via tensoul or the log-download userscript; Riichi City via CityLogs | every round: starting hands, every draw, dora; the undrawn tiles are unknown |
| mjai JSON lines | Mortal tooling, our own export | same |
| Mahjong Soul wall string (`paishan`, 136 tiles as `1m5p0s7z…`) | Mahjong Soul game records | one hand's complete wall |
| Our own wall (136 tile ids) or a GUI log | this project | complete walls |

Both importers already exist (`importers/tenhou6.py`, `importers/mjai.py`). The importer
fills undrawn wall tiles in a fixed order; it must start returning **which wall positions
are known**, so favourability can treat the rest as unknown.

**Mahjong Soul wall order** differs from ours: tiles are dealt in 4-4-4-1 chunks starting
with the dealer, then the live wall, then the dead wall read from the end (kan
replacement tiles last, first dora indicator before them). The converter to our layout
(`docs/architecture.md`, "Wall layout") must be **verified on a real record** (wall string
plus the matching log); the owner will export some. Until then the tab shows the dealt
hands it decoded so the user can check them against the game. Whether Riichi City
exposes its wall is unknown; logs work either way.

A bare wall needs the round context; defaults are East 1, dealer = seat 0, 25,000 each,
no honba, with optional fields to change them.

## Output 1: seat favourability

Per round, per seat (as on the Play tab's Wall panel and odds panel):

- starting shanten, ukeire, dora held, draws to tenpai playing alone on its own draws
  (`wall_analysis.analyze_wall`);
- **Wall favours**: win / draw share when the native heuristic bots replay the hand on
  this wall with slightly random play (`odds.compute(reshuffle=False, eps=0.1)`).
  When part of the wall is unknown (logs), *(my call)* Python fills the unknown
  positions randomly many times (e.g. 32 fills × 8 playouts) and averages, so no new C++
  mode is needed. The tab says how many tiles were known: after an early ron most of the
  wall is unknown and the number mostly reflects the starting hands.
- For a whole game: totals across rounds, and which seat the walls favoured overall.
- **Across games** *(my call)*: when several logs are pasted, per account (see
  "Players" below) the total wall favour with a p-value against fair shuffles (the
  same favourability on random walls), to check whether the client deals one account
  better or worse walls.

## Output 2: integrity report

Per player: an **evidence level** (none / weak / moderate / strong) from a combined
p-value ("this pattern would happen by chance in 1 of N honest games"), one line per
detector, and the flagged moves (round, turn, what they did, what the hidden info was,
link to the replay at that move).

Detectors are built in three layers, easiest first, as the owner asked. Each returns,
per player, a list of scored decisions; the combiner turns them into evidence.

### Layer 1: rule checks (quick, explainable, noisy)

Events that are odd under public information and line up with hidden information.
Each event records the hidden fact it lines up with.

- **Silent-tenpai dodge**: with no riichi and no open threat on the table, the player
  breaks a good hand (raises shanten or leaves tenpai) and avoids the one tile that would
  deal into an opponent's silent (dama) tenpai.
- **Deal-in avoidance streak**: while any opponent is tenpai (riichi or dama), the player
  keeps throwing tiles that are dangerous by public reading but not in anyone's actual
  wait, while holding tiles that are.
- **Wall-peek waits**: the player picks a wait (riichi or tanki switch) that is worse by
  public count but completes on the very next draws of the real wall.
- **Draw-shifting calls**: a chi or pon, not needed for its own hand, that changes the
  draw order so that the player gets a winning tile, or an opponent misses a tsumo they
  would have drawn.
- **Kan foresight**: a kan whose replacement tile wins or whose new dora lands in the
  player's hand, when the kan is poor by public info.

### Layer 2: tie-break test (the main statistic)

At each decision, take the moves that are about equally good by public information:
same shanten, acceptance within a margin, similar public danger (the native heuristic's
and `Kabe` danger reading; the exact margins are tuned during calibration). An honest
player picks among those without knowing hidden info. For each candidate compute its
**hidden value**: does it deal in to an actual wait now; how fast does it reach tenpai /
a win on the real upcoming draws for that seat; does a call shift a winning tile.
Count how often the player picked the candidate that hidden info favours, versus the
chance expectation (uniform among the candidates, or weighted by the behaviour-cloning
net's probabilities when that is loaded). Combine across decisions with an exact
Poisson-binomial tail. This controls for skill, since only ties by public info count.

### Layer 3: honest vs cheating network

*(my call)* Imitating honest human games can't teach a network to cheat, so the cheating
network is made by **reinforcement learning with hidden information**: start from the
honest BC net (`runs/bc1/best.pt`), add the oracle planes (`encode.Encoder(oracle=True)`:
other hands, ura dora, remaining wall; the C++ vector env needs them too), and fine-tune
with PPO in our own engine, where the wall is real. A KL anchor to the honest net keeps
it human-like, so the two differ mainly where hidden information changes the best move.
Per decision, log-likelihood ratio `log p_cheat(move) − log p_honest(move)`, summed per
player. Training runs in the background for hours.

### Players

*(my call)* Evidence is pooled per **account name** across the pasted games (tenhou.net/6
records carry names). Logs without names (mjai) count per seat per game. The tab lists
the accounts found and lets the user merge or rename them.

### Combining (compounding evidence)

Detectors are not independent (they look at the same moves), so naive multiplication
overstates evidence. The combiner sums per-decision scores into one statistic per player
and turns it into a p-value **by simulation on honest games**: run the same analysis on
many Houou games (players assumed honest), and report where the player falls in that
null distribution. Every new detector joins the sum and is re-calibrated the same way.

*(my call)* Calibration uses the Houou shard **not** used to train `runs/bc1/best.pt`
(`tenhou-release-00005`; bc1 trained on shard 00000), so honest moves don't look more
expected than they are. The null is built per number of games (1, 2, 5, …) by drawing
that many games of one Houou player. Mahjong Soul and Riichi City differ in rules and
player pool; once the owner's own exports arrive they become a second honest baseline,
and the tab says which baseline a result used.

### Testing the detectors: cheater bots

Synthetic cheaters give ground truth: arena bots that read hidden state (only possible
offline, through the engine state they are handed in tests; they are **not** registered
in Elo World's `all` and never used for training):

- `peek-hands`: the heuristic, but never throws into an actual wait;
- `peek-wall`: the heuristic, but breaks ties by the real upcoming draws;
- `slider`: calls to shift draws toward itself;
- mild versions that cheat on only 20–30% of decisions.

Success measure: **detection rate on 1 and 2 games** for each cheater at a false alarm
rate of 1% on honest Houou games. Numbers go in each PR. *(my call)* Targets: a blatant
cheater (peeks on every decision) caught in at least 90% of single games; a mild one
(20–30% of decisions) in at least half of two-game sets. All three layers get built
either way (owner's request); the numbers show what each layer adds.

## Where things go (builder may adjust)

- `integrity/` package: `detectors.py` (one function per detector), `combine.py`,
  `calibrate.py` (Houou null runs), CLI `mahjong-integrity <logs…>`.
- `importers/paishan.py` (Mahjong Soul wall), known-position mask from both importers.
- `web/analyze.py` + `/api/analyze`, `static/analyze.js`, an Analyze tab in `index.html`.
- Analyses read the full engine state from replayed logs; this is offline analysis, not
  an agent, so invariant 3 (no leaks into observations) is untouched.

## Phases (each its own PR)

1. Analyze tab: paste wall / logs → favourability; known-tile mask; Mahjong Soul wall
   converter (verified once sample logs arrive); explanation text.
2. Cheater bots + Houou calibration harness + layer 1 rule checks, shown in the tab.
3. Layer 2 tie-break test + the combiner; detection-rate numbers.
4. Layer 3 oracle network (background training) joins the combiner.
5. More detectors as they prove useful (each with its detection-rate gain).

## Left to the builder

Exact margins for "about equally good", the event thresholds, the evidence-level cut
points (from calibration), page layout and wording, file names.
