# Move review: highlight blunders, mistakes and brilliant moves

Date: 2026-12-22. Status: draft for the owner's approval (decisions 1a and 2b taken 2026-12-22). Related: #129 (website), the
website design's step 4 (the behaviour-cloning network on the website).

## Intent

Make the playground a **reviewing tool**. A person who has just played a game (or loaded
a replay from Tenhou, Riichi City, Mahjong Soul or the playground) sees, for each of
their decisions, how good it was, what would have been better, and how much the
difference cost, in the style of chess sites, but **only where it matters**: the review
stays silent on ordinary moves and highlights the decisions that are clearly bad
(**mistake**, **blunder**) or unexpectedly strong (**brilliant**). Most discards get no
mark at all (owner's decision: feedback on every tile is too much and not useful).

The labels must tell you **what a decision cost**, not whether a bot agrees with you.
They judge the decision, never the luck that followed: a correct push that deals in is
still a good move.

## Goals

- Every decision of a chosen seat is judged: discards, calls (chi, pon, kan, pass),
  riichi, tsumo/ron/skip, kyuushu ("decision" = a state where the seat had more than one
  legal action). Only notable ones are shown: brilliant, mistake, blunder.
- Works in the local app **and on the website**.
- A toggle **"Judge moves"**: off by default while playing, on by default when reviewing
  a replay. The two defaults are separate settings (remembered in `localStorage`).
- For each highlighted decision: your move, its label, the better move (for errors), and
  the cost in plain numbers (expected placement and the change in win / deal-in chance).
- A game summary: the highlighted decisions of the seat as a short list (brilliant,
  mistakes, blunders), each a link that jumps the replay to that decision.
- The behaviour-cloning network (`runs/bc1/best.pt`) on the website: as the review's
  screener and as a seat ("Network: Houou behaviour cloning"), run in numpy.

## Non-goals

- Mortal as the judge (app only, heavier). Possible later as an optional screener.
- Marks for ordinary moves (best / good / inaccuracy). Judged but not shown.
- Adaptive playouts. Fixed budget; revisit if too few errors are caught.
- Judging the other three seats at once. One seat at a time; switching seats re-reviews.
- Teaching text ("you should have kept the 3-6 pin wait because…"). The review shows
  the numbers and the better move; explanations are a later step.
- Changing the engine, the observation encoding or the action space.

## Anti-goals (failure even if it works)

- **Labels that punish bad luck.** Anything judged on the outcome of the actual game.
- **Noise dressed up as judgement.** A label whose difference is within the playouts'
  noise. Every shown label needs the difference to be clear of the noise.
- **Too much feedback.** Marks on ordinary moves. Silence is the default.
- **A frozen board.** Judging never blocks play or replay stepping; labels fill in as
  they are computed.
- **Leaking information while playing.** Live labels may only use what the judged seat
  could see. (Reviewing a finished game may use the whole game, see below.)

## Approaches considered

- **A. Network only.** Label = how the network ranks your move. Instant, works
  everywhere. But the BC network imitates Houou players: it can say "unusual", not "this
  cost you X". Rejected as the final word; kept as the screener.
- **B. Playouts only.** Play each candidate move out with the Monte Carlo engine and
  compare. Measures real cost, judges defence too. Slow on the website (~1 s per
  candidate) and noisy on close calls if used for every move.
- **C. Both (chosen by the owner).** The network screens every decision instantly and
  gives a provisional label. Where you did not play the network's top move, playouts
  compare your move with the network's top 2 and set the final label from the measured
  cost. "Brilliant" = the playouts rate your move best (clear of noise) while the
  network gave it little chance.

## Design

### The judge (`review.py`, front-end level; the engine does not import it)

1. **Screen** (instant). Encode the judged seat's observation (`encode.py`, its own view
   only), run the policy net, keep the probabilities of the legal actions.
   - Your move is the network's top action → no mark, no playouts.
   - Otherwise the decision is a **suspect**: it goes to the playouts. Nothing is shown
     for a suspect until the playouts finish (a screen-only label would be the
     "unusual, not bad" judgement approach A was rejected for).
2. **Confirm** (playouts), for suspects only:
   - Candidates: your move + the network's top 2 legal actions (deduplicated).
   - For each candidate, apply it and run the existing Monte Carlo odds
     (`odds.compute` / `odds_job`, heuristic bots, reshuffled unseen tiles) from that
     position. **Same seeds for every candidate** (common random numbers), so the
     comparison is paired and far less noisy than the raw odds.
   - Value of a candidate = expected final placement of the judged seat (`avg_rank`);
     also kept for display: win chance, deal-in chance of this hand.
   - Cost = value(your move) − value(best candidate), with a paired standard error. The
     core returns each playout's placement (not only the averages) so the error can be
     computed; candidates share seeds, so the playouts are paired.
   - **Fixed budget** (owner's decision: speed over fine labels): 192 playouts per
     candidate on the website, 512 in the app. No adaptive sampling.
3. **Label**, shown only when the difference is clear of the noise (|difference| > 2 ×
   paired standard error); everything else stays unmarked. Starting thresholds in
   expected placement (builder tunes them on real games and records them in the PR):

   | Label | Rule |
   |---|---|
   | brilliant | your move beats the network's top move, clear of noise, and the network gave it < 10 % |
   | mistake | cost 0.10 – 0.25 places, clear of noise |
   | blunder | cost > 0.25 places, clear of noise |
   | (none) | everything else |

   With the fixed budget, small costs stay unmarked. That is intended: only clear errors
   and clear finds are worth a mark.

4. **Hidden information** (owner's decision 1a). A move is judged on what the player
   could know, never on the real hands or wall: otherwise pushing into someone's real
   wait would be called a blunder although nobody could read it. Today's odds know every
   hand and reshuffle only the wall, so the C++ core gets a **"seat view" redraw mode**
   (`cpp/src/odds.cpp`, binding, Python reference in `odds.py`, parity test):
   - every tile the judged seat cannot see (other concealed hands, wall, dead wall
     unknowns) goes into one pool and is redealt, keeping hand sizes and open melds;
   - an opponent **in riichi** is redealt a **tenpai** hand that is **not furiten** on
     their own discards (constructive sampling: build a complete hand from the pool, remove
     one tile; reject on furiten; cap the attempts and fall back to the last tenpai draw);
   - other closed hands are drawn at random (known bias: quiet tenpai hands are
     under-rated; accepted);
   - the existing modes (every hand known) stay as they are for the win-odds panel.

### Speed

- Screening: one small forward pass (~150 k parameters) per decision; milliseconds.
- Confirming: ~3 candidates × the odds job, suspects only. On the website, ~1 s per
  candidate with three odds workers. Target: a full hanchan review for one seat in about
  a minute on the website, much less in the app (all CPU cores).
- Work is queued per game and runs in the background (odds workers on the website, a
  thread pool in the app). The decision on screen is computed first; the rest follow
  in order. Results are cached by (game, seat, decision index).

### Where it shows

```
 pond:   東 發 二萬 8p 西 4p             only notable moves carry a badge
         白 發[??] 八萬                   (!! brilliant, ? mistake, ?? blunder)

 side panel, "Review" section (when Judge moves is on), on a highlighted move:
   This move: 發  — Blunder  (−0.31 places)
   Better: 4p  · win 31 % → 34 %, deal-in 19 % → 4 %
   network: 4p 62 %, 發 7 %            playouts: 3 candidates, 192 each
 on an unmarked move: nothing (or "reviewing… 12/40" while the queue runs)

   This game (South seat): 1 brilliant · 2 mistakes · 1 blunder
     !! E3 turn 6 riichi    ? E2 turn 9 發    ?? S1 turn 4 pon …   ← click jumps the replay
```

- Calls, riichi and passes are badged on the meld or on the call prompt's log line
  (builder's choice of exact spot, consistent between live play and replay).
- While **playing** with the toggle on, a label appears after you act, never before
  (it must not tell you the answer to the current decision).

### Replays and the judged seat

- Replay review judges one seat: by default the seat the replay is viewed from; a
  selector switches seats.
- Imported games with partly known walls (Riichi City, mjai) work the same: the judge
  only uses the judged seat's view, which the import always has.

### The network on the website

- Export `runs/bc1/best.pt` to an `.npz` (float32; float16 if the forward pass still
  matches) and commit it under `site/data/` (~300–600 KB).
- `train/numpy_net.py`: a numpy forward pass of `PolicyNet` (conv1d stem, residual
  blocks, squeeze, fc, policy and value heads). Must match the torch output on a test
  set of observations (max abs difference < 1e-4 on logits).
- The app keeps using torch when present and falls back to numpy; the website always
  uses numpy. One seat "Network: Houou behaviour cloning" on the website.

## Constraints

- Invariant 3 (no information leaks): the screener sees only the judged seat's
  observation; playouts reshuffle what that seat cannot see.
- Invariant 6: `review.py` is a front-end module; the engine never imports it.
- Website: single-threaded workers; numpy is available in Pyodide; no torch.
- Python ↔ C++ parity: the new seat-view redraw lives in the odds code, in both
  `odds.py` and `cpp/src/odds.cpp`, with a parity test; the engine itself is unchanged.
  The Pyodide core wheel is rebuilt by the Pages workflow.

## Left to the builder

- Exact thresholds (start from the table, tune, record in the PR).
- Exact badge glyphs and colours (match the existing palette in `style.css`).
- The riichi tenpai sampler's details (attempt cap, fallback), within the rules above.
- Where call/riichi/pass badges sit.

## Order of work

1. Numpy forward pass + `.npz` export, BC seat on the website.
2. Seat-view redraw in the odds (Python + C++, parity), per-playout placements.
3. `review.py` judge with tests (screen, confirm, labels, the noise rule).
4. API: review endpoints for live play and replays; background queue and cache.
5. GUI: toggle, badges, Review section, game summary, website wiring.
