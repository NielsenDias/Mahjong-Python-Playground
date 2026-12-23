# Cheating networks

Date: 2026-12-23. Owner: NielsenDias. Status: draft for approval.
Implements phase 4 ("honest vs cheating network") of
`2026-12-21-analysis-tab-design.md`, toward cheat flagging (#92).

## Intent

Networks that play like the strong Houou network but secretly see what nobody should:
the other three hands, the remaining wall, the ura dora. Two styles:

- **Full cheater**: uses the hidden information on every decision.
- **Occasional cheater**: uses it on about a quarter of decisions and otherwise plays
  honestly, as a careful human cheater would.

Why: cheat flagging (next) needs a ground-truth cheater that plays like a strong human
and differs from an honest one only where hidden information pays. The owner also wants
to see them in Elo World and play against them: they should be **definitely better than
everyone**, Mortal included.

## Goals

- A cheater network (numpy, `net:` seat) trained from a cheating teacher, and an
  occasional-cheater seat built on it.
- Both rated in Elo World; the full cheater above every bot, the occasional one above
  the Houou BC network (1735).
- Seats in the app and on the website, labelled as cheaters.
- The cheating teachers themselves usable as bots (ground truth for the flagging work).

## Non-goals

- No detection yet (next project).
- No reinforcement learning yet: approach B below is the later upgrade.

## Anti-goals

- A cheater that plays obviously badly or strangely: then detection would only learn to
  catch weak or weird players. Outside the decisions where it cheats, it plays the Houou
  network's moves.
- Leaking hidden information to honest agents or to the observation encoding. Invariant 3
  stays: honest observations never see hidden state. Cheaters read it on purpose, through
  the game state, and are labelled.

## Approaches

- **A (chosen): rules over the Houou network, then cloned.** A teacher plays the Houou
  network's moves and replaces one only where hidden information makes another move
  clearly better. Small networks with the extra hidden-information inputs learn to copy
  the teacher from fabricated games (the network-ladder pipeline). Fast, controllable,
  human-like.
- **B (later upgrade): PPO with hidden information**, starting from the cloned cheater.
  Could find cheats the rules miss; days of CPU and unproven on this laptop.
- C (dropped): cheating rules over the heuristic bot. Too weak to be a convincing cheater.

## How it works

### Reading hidden information

`Agent.act(obs, mask)` receives an `Observation`, a live view over the `GameState`
(`obs._s`). A cheater reads `obs._s` directly: other seats' `counts`, the wall from
`live_pos`, `ura_indicators`. No engine or table changes, so cheaters work everywhere
bots work (arena, GUI, website). The oracle encoding already exists
(`Encoder(oracle=True)`, 6 extra planes: the three other hands, ura dora, the remaining
live wall, the next draw); it is used only by cheater networks.

### Teacher rules (on top of the Houou network's probabilities)

Per decision, with the honest move = the Houou network's top move:

1. **Never deal in**: if the honest discard is a winning tile for an opponent who could
   ron it now (actual waits, furiten respected), play the most likely discard (by the
   network) that deals into nobody. Riichi declarations follow the same rule.
2. **Wall peek, own hand**: among discards the network rates close to the top one
   (within a margin), prefer the one whose hand wins or reaches tenpai soonest on this
   seat's real upcoming draws.
3. **Draw-shifting calls**: take a call the network rates as plausible if it moves a
   winning tile to this seat, or skip one when calling would hand an opponent a winning
   draw; otherwise follow the network.
4. **Push or fold by truth**: against riichi, push when no opponent's wait is among the
   tiles it will need to discard on the way, fold when they are (rules 1–2 do most of
   this; a fold threshold is the builder's call).

The full cheater applies the rules on every decision; the occasional one on each
decision with probability 0.25 (seeded, reproducible). Wins are never declined.

### What the cheater network sees *(my call)*

The existing 6 oracle planes give the other hands, ura dora, the live wall as unordered
counts and the single next draw. That is not enough to learn rules 2 and 3, which depend
on this seat's own draws in order. The oracle encoding grows to add:

- this seat's next 4 draws if nobody calls (4 one-hot planes, in order);
- each opponent's current winning tiles (3 planes, empty when not tenpai).

`ORACLE_PLANES` goes from 6 to 13, in Python and in the C++ vector env (parity,
invariant 1), so approach B can train on the vector env later. Nothing trained so far
uses the oracle planes, so nothing else changes.

### Networks

- Fabricated games: the teacher in one seat (learn mask = its seat) against a mix of
  ladder and heuristic bots, and teacher-vs-teacher tables, through `mahjong-bc
  fabricate` extended with oracle observations.
- Network: the Houou BC architecture (48 channels, 3 blocks, 256 hidden) with the 6
  oracle planes, initialised from `runs/bc1/best.pt` (new input weights start at zero, so
  it begins as the honest network), then trained on the teacher's moves. Exported with
  `cfg_oracle`; `NumpyPolicyAgent` encodes with `Encoder(oracle=True)` over `obs._s`
  when the network is an oracle one.
- `net:cheater` is cloned from the full teacher only. *(my call)* The occasional cheater is
  not a second clone: copying a 25 % coin flip would teach a blurred mix of honest and
  cheating moves that it would almost never play at its top move (or play strangely when
  sampling). Instead `net:cheater-sometimes` is a seat that flips a seeded coin per
  decision and plays either the honest Houou network or `net:cheater`, and records which
  (ground truth for the flagging work). A packaged network can name a partner network
  and a mix rate for this (stored in the `.npz`).
- Labels "Cheater: sees everything" and "Cheater: peeks sometimes"; descriptions say what
  they see and how often.
- The teachers are registered bots too (`cheat-houou`, `cheat-houou-sometimes`), in their
  own tier, so the flagging work can use them.

### Elo World and seats

- Placed in `eloworld/full` like the ladder (cached games stay valid; only new pairs
  play). Leaderboard rows carry a "cheater" mark on the website and the app.
- The teachers are rated too *(my call)*: they are the purest cheaters and the clone's
  ceiling. Success: `net:cheater` rated above every honest bot (the teachers may sit
  above it); `net:cheater-sometimes` above BC 1735.
  The Mortal comparison comes with the Mortal re-run (already scheduled next in the
  owner's list); if the full cheater is not above Mortal v4 then, approach B is the
  upgrade.
- On the website and in the GUI, a cheater's "Last moves" panel (value, top three moves)
  is computed from hidden information. It shows the human a hint of hidden state: an
  honest label says so ("this bot sees everything; its move hints reveal it").

## Constraints

- Memory: training and fabrication with 4 workers or fewer; detached `systemd-run`
  units, resumable, memory watchdog, as in `scripts/networks-houou.sh`.
- Determinism: all cheating choices from seeded generators.
- Never change the power profile.

## Left to the builder

Margins for "close to the top move", the fold threshold, game counts and training steps,
the opponent mix in fabricated games, how the leaderboard marks cheaters.
