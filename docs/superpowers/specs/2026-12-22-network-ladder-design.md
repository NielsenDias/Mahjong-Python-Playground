# Network ladder, style networks and "plays like you" (design)

Approved by the owner 2026-12-22 (chat). Issue: Elo World / training backlog.

## Why

Elo means most when every player has opponents a little stronger and a little weaker.
Today Elo World has 35 bots packed at 1700–1750, the BC network alone at 1788 and PPO
isolated at 1302. The owner wants a spread of small networks that play in the middle of
the field "like they belong there" and some that fade into the Houou-strength ones,
plus about a dozen style networks (not many more Houou-strength bots), and a network
fine-tuned on the owner's own Riichi City games.

## Goals

- **Mid-field ladder (about 8 networks, 1450–1740):** small networks behaviour-cloned
  from *fabricated games*: rule bots ("teachers") that play a set share of their
  decisions badly in believable ways. Owner: "fabricate a bunch of games with some rules
  for the discards with some percentage of good and bad play to have the network try and
  copy".
- **Fade (about 6 networks, 1740–1790):** Houou-trained networks of growing size and
  training time, plus smaller copies of the BC network (pending the Tenhou-terms
  question below).
- **Style networks (about 12):** grouped by playing style, not named players.
- **"You" network:** the BC network fine-tuned on the owner's 20 Riichi City games
  (96 rounds), held close to the original.
- Every network is exported to numpy so it can be played on the website too.
- Long jobs survive Se-Guru closing: they run as `systemd-run --user` units, and every
  step skips work whose output already exists, so a rerun after a reboot resumes.

## Non-goals and anti-goals

- No more than about a dozen Houou-strength style networks.
- Mid-field networks must not be randomly broken (uniform-random noise); their errors
  are the kind a weaker human makes.
- No player names or raw Riichi City / Mahjong Soul records are committed or shipped.

## Approaches considered

1. **Dilution** (the BC network plus random moves, as suckerpinch diluted Stockfish):
   cheap, but random moves look broken, not mid-field.
2. **Early checkpoints / tiny networks on Houou data:** natural for the fade, but
   under-trained networks are erratic in odd ways rather than plausibly weaker.
3. **Fabricated teacher games (chosen for the mid field):** error rates and kinds are
   controlled, so the ladder can be tuned; the network learns a coherent weaker player.
   The fade uses (2) with capacity, not training time, as the dial.

## Design

### Teachers (`train/teacher.py`)

`TeacherAgent(base, flaws, seed)` wraps a registered bot. At a decision with more than
one legal action it plays the base's action, except with these chances (`Flaws`):

- `shape`: a discard ranked 2nd–4th by (shanten, acceptance) instead of the best;
- `push`: against riichi, the most efficient discard regardless of danger;
- `fold`: against riichi while one or two away from tenpai, the safest discard;
- `calls`: flip a call decision (call when the base passes, pass when it calls);
- `riichi`: flip a riichi decision (stay quiet in tenpai / declare when allowed).

Danger and acceptance come from `web/review_rules.py` (`danger`, `evaluate`). Choices are
seeded (`random.Random(seed)`), so games are reproducible.

`fabricate(profile, games, out, seed, workers)` plays games with four teachers of one
profile and writes the round dataset format of `mahjong-bc prepare` (walls, round
setup, actions, final scores, ranks), so `mahjong-bc train` needs no change. CLI:
`mahjong-bc fabricate PROFILE --games N -o data/fab/PROFILE.npz`.

### Seat filter

Style and "you" networks learn from some seats only: the dataset gets an optional
`learn` array (per round, 4-bit mask of seats whose decisions are training targets).
`Replayer.round` skips other seats. Absent = all seats (current behaviour).

### Pipeline (`scripts/networks.sh`)

A resumable bash queue: fabricate → train (one job at a time, 2 loader workers) →
export npz. Run as `systemd-run --user --unit=mj-networks scripts/networks.sh`, log in
`logs/networks.log`. A short Elo World run places the networks; the ones that fill gaps
(about 30 Elo apart) are kept and packaged.

### Website

Packaged numpy networks live in `train/nets/NAME.npz` and appear as seats `net:NAME`
(available on the website, unlike `ckpt:` torch networks).

## Open question (owner)

Tenhou's log page forbids using its logs for services that don't require playing on
Tenhou, products that compete with it, and redistribution. That affects downloading an
older Tenhou year for the style networks, and arguably the Houou-trained networks on the
public website. Pending the owner's call; the mid-field ladder does not depend on it.

## Left to the builder

Network sizes, the exact flaw mixes, game counts, training steps, the seeds of the
placement tournament.
