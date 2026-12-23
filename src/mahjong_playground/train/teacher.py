"""Teacher bots and fabricated games for the network ladder (Elo World).

Elo World needs networks spread over the middle of the field, not only Houou-strength
ones. A *teacher* is a registered bot that plays a set share of its decisions badly in
the ways a weaker human does (:class:`Flaws`); small networks behaviour-cloned on
teacher games (``mahjong-bc fabricate`` then ``mahjong-bc train``) learn a coherent,
weaker player instead of a randomly broken one.

Flaws (each a chance per eligible decision; the base bot's move otherwise):

- ``shape``: a discard ranked 2nd-4th by (shanten, acceptance) instead of the best;
- ``push``: against riichi, the most efficient discard whatever its danger;
- ``fold``: against riichi while one or two away from tenpai, the safest discard;
- ``calls``: call when the base passes (chi / pon / open kan), pass when it calls;
- ``riichi``: declare when the base stays quiet in tenpai, stay quiet when it declares.

Wins are never turned down. Danger and acceptance come from the move review's rule
checks (:mod:`..web.review_rules`). Design: docs/superpowers/specs/
2026-12-22-network-ladder-design.md.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, fields

import numpy as np

from ..actions import DISCARD_AKA, PASS, RIICHI, RON, TSUMO
from ..agents import Agent, HeuristicAgent, discard_type
from ..config import DEFAULT_RULES, RuleConfig

_DISCARDS = DISCARD_AKA + 3
_CALLS = (38, 39, 40, 41, 42)  # chi low / mid / high, pon, open kan


@dataclass(frozen=True)
class Flaws:
    shape: float = 0.0
    push: float = 0.0
    fold: float = 0.0
    calls: float = 0.0
    riichi: float = 0.0

    def total(self) -> float:
        return sum(getattr(self, f.name) for f in fields(self))


#: name -> (base bot, flaws). Names become the networks' names (``net:NAME``).
PROFILES: dict[str, tuple[str, Flaws]] = {
    "shape-light": ("heuristic", Flaws(shape=0.10)),
    "shape-mid": ("heuristic", Flaws(shape=0.25)),
    "shape-heavy": ("heuristic", Flaws(shape=0.45)),
    "pusher": ("heuristic", Flaws(shape=0.10, push=0.6)),
    "chicken": ("heuristic", Flaws(shape=0.10, fold=0.6)),
    "call-happy": ("heuristic", Flaws(shape=0.10, calls=0.35)),
    "dama-lover": ("heuristic", Flaws(shape=0.10, riichi=0.6)),
    "steady": ("baseline", Flaws(shape=0.15, fold=0.3)),
    "rookie": ("heuristic", Flaws(shape=0.30, push=0.4, calls=0.2, riichi=0.3)),
    "beginner": ("heuristic", Flaws(shape=0.50, push=0.6, calls=0.35, riichi=0.4)),
    # no flaws: a network copy of the heuristic bot
    "heuristic-clone": ("heuristic", Flaws()),
}


#: name -> what the network that learned from this teacher plays like (GUI seat text).
DESCRIPTIONS: dict[str, str] = {
    "shape-light": "Plays solid efficiency mahjong with the odd sloppy discard (about 1 in 10).",
    "shape-mid": "Knows the basics but often keeps the wrong tiles (about 1 discard in 4).",
    "shape-heavy": "Shaky tile efficiency: nearly half its discards are not the best shape.",
    "pusher": "Rarely folds: against a riichi it usually keeps building its own hand.",
    "chicken": "Folds against a riichi even with a good hand one or two tiles from ready.",
    "call-happy": "Calls chi and pon far more than it should, often into a cheap hand.",
    "dama-lover": "Often stays quiet (no riichi) in tenpai, and sometimes declares a bad wait.",
    "steady": "A cautious reference player: pushes early, folds readily, slightly sloppy.",
    "rookie": "A new player: loose shape, pushes into riichi, odd calls and riichi timing.",
    "beginner": "A beginner: weak shape, pushes into everything, calls and riichis at random.",
    "heuristic-clone": "Learned to play like the heuristic bot (tile efficiency with basic "
    "defence). The website's move review uses it to pick the moves worth checking.",
}


def _closed(melds) -> bool:
    return not melds or all(m[0] == 3 for m in melds)


class TeacherAgent(Agent):
    """``base`` with :class:`Flaws`; seeded, so games are reproducible."""

    def __init__(self, base: Agent, flaws: Flaws, seed: int = 0) -> None:
        self.base = base
        self.flaws = flaws
        self.rng = random.Random(seed)
        self.name = f"teacher:{getattr(base, 'name', 'bot')}"

    def reset(self, seat: int, rules: RuleConfig = DEFAULT_RULES) -> None:
        super().reset(seat, rules)
        self.base.reset(seat, rules)

    def observe(self, obs, event) -> None:
        self.base.observe(obs, event)

    def act(self, obs, mask: int) -> int:
        return self.perturb(obs, mask, self.base.act(obs, mask))

    def _roll(self, p: float) -> bool:
        return p > 0 and self.rng.random() < p

    def perturb(self, obs, mask: int, base: int) -> int:
        """The teacher's action given the base bot's choice ``base``."""
        if not mask & (mask - 1) or base in (TSUMO, RON):
            return base
        f = self.flaws
        if mask >> PASS & 1:  # a call window
            calls = [a for a in _CALLS if mask >> a & 1]
            if calls and self._roll(f.calls):
                return self.rng.choice(calls) if base == PASS else PASS
            return base
        if mask >> RIICHI & 1 and self._roll(f.riichi):
            if base != RIICHI and base < _DISCARDS:
                return RIICHI
            if base == RIICHI and obs is not None:
                quiet = self._discard(obs, mask, tenpai_only=True)
                if quiet is not None:
                    return quiet
            return base
        if base < _DISCARDS and obs is not None:
            alt = self._discard(obs, mask, base=base)
            if alt is not None:
                return alt
        return base

    def _discard(self, obs, mask: int, base: int | None = None, tenpai_only: bool = False):
        from ..web.review_rules import danger, evaluate

        options = sorted({discard_type(a) for a in range(_DISCARDS) if mask >> a & 1})
        if len(options) < 2:
            return None
        counts = list(obs.counts)
        if sum(counts) % 3 != 2:
            return None
        p = self.seat
        melds = obs.melds[p]
        unseen = HeuristicAgent._unseen(obs)
        ev = evaluate(counts, 4 - len(melds), unseen, _closed(melds), options)
        ranked = sorted(options, key=lambda t: (ev[t][0], -ev[t][1], t))
        if tenpai_only:
            keep = [t for t in ranked if ev[t][0] == 0]
            return self._action(mask, keep[0]) if keep else None
        threats = [q for q in range(4) if q != p and obs.riichi[q]]
        f = self.flaws
        if threats and not obs.riichi[p]:
            ponds = []
            for q in threats:
                pond = 0
                for d in obs.discards[q]:
                    pond |= 1 << (d & 63)
                ponds.append(pond)
            if self._roll(f.push):
                return self._action(mask, ranked[0])
            s_best = ev[ranked[0]][0]
            if 1 <= s_best <= 2 and self._roll(f.fold):
                return self._action(mask, min(ranked, key=lambda t: danger(t, ponds, unseen)))
            return None
        if obs.riichi[p] or not self._roll(f.shape):
            return None
        worse = [t for t in ranked[1:4] if t != discard_type(base)]
        return self._action(mask, self.rng.choice(worse)) if worse else None

    @staticmethod
    def _action(mask: int, t: int) -> int:
        if mask >> t & 1:
            return t
        for a in range(DISCARD_AKA, _DISCARDS):
            if mask >> a & 1 and discard_type(a) == t:
                return a
        raise ValueError(f"no discard of type {t} in mask")


def teachers(profile: str, seed: int) -> list[TeacherAgent]:
    from ..arena.registry import make

    base, flaws = PROFILES[profile]
    return [TeacherAgent(make(base, seed * 4 + i), flaws, seed * 4 + i) for i in range(4)]


def game_rounds(log):
    """One finished game's log (played or imported) as ``mahjong-bc prepare`` round
    arrays: ``(walls, meta, fut, rank, lens, acts)``. Replays it to find the rounds."""
    g = log.new_game()
    walls, meta, starts = [], [], []

    def snap(i: int) -> None:
        walls.append(np.asarray(g.state.wall, np.uint8))
        meta.append([g.kyoku, g.round_wind, g.honba, g.sticks, *g.scores])
        starts.append(i)

    snap(0)
    for i, x in enumerate(log.actions):
        p, a = x >> 7, x & 127
        if g.step(p, a, False) is not None and not g.over:
            snap(i + 1)
    if not g.over:
        raise ValueError("the log does not finish its game")
    final = np.asarray(g.scores, np.int32)
    rank = np.zeros(4, np.int8)
    for k, p in enumerate(g.ranking):
        rank[p] = k
    meta_a = np.asarray(meta, np.int32)
    fut = final[None, :] - meta_a[:, 4:8]
    lens = np.diff(np.asarray([*starts, len(log.actions)], np.int64))
    acts = np.asarray(log.actions, np.uint16)
    return (np.stack(walls), meta_a, fut.astype(np.int32),
            np.tile(rank, (len(walls), 1)), lens, acts)  # fmt: skip


#: ``fabricate("cheater")``: the cheating teacher (train/cheater.py) in one seat, rotating
#: with the game, against a seeded mix of honest bots and networks; only its moves are
#: training targets and the dataset carries the hidden-information planes
CHEATER = "cheater"
CHEATER_OPPONENTS = ("heuristic", "heuristic-plus", "net:steady", "net:houou-m",
                     "net:style-caller", "net:style-dama", "bc-houou")  # fmt: skip


def cheater_table(seed: int) -> tuple[list[Agent], int]:
    """(agents, the cheater's seat) for one cheater-dataset game."""
    from ..arena.registry import make
    from .cheater import CheatTeacher
    from .numpy_net import NumpyPolicyAgent

    rng = random.Random(seed)
    seat = seed % 4
    agents: list[Agent] = []
    for i in range(4):
        if i == seat:
            agents.append(CheatTeacher(1.0, seed))
            continue
        name = rng.choice(CHEATER_OPPONENTS)
        s = seed * 4 + i
        agents.append(NumpyPolicyAgent(seed=s) if name == "bc-houou" else make(name, s))
    return agents, seat


def _play(job):
    from ..runner import play_game

    profile, seed, rules = job
    if profile == CHEATER:
        agents, seat = cheater_table(seed)
        res = game_rounds(play_game(agents, rules, seed)[1])
        return res, np.full(len(res[0]), 1 << seat, np.uint8)
    _, log = play_game(teachers(profile, seed), rules, seed)
    return game_rounds(log), None


def fabricate(profile: str, games: int, out: str, seed: int = 0, workers: int = 4,
              rules: RuleConfig = DEFAULT_RULES) -> dict:  # fmt: skip
    """Play ``games`` teacher games of ``profile`` and write a BC round dataset."""
    from multiprocessing import Pool

    from .bc import write_dataset

    if profile not in PROFILES and profile != CHEATER:
        known = ", ".join([*PROFILES, CHEATER])
        raise SystemExit(f"unknown profile {profile!r}; known: {known}")
    t0 = time.perf_counter()
    jobs = [(profile, seed * 1_000_000 + i, rules) for i in range(games)]
    if workers > 1:
        with Pool(workers) as pool:
            played = list(pool.imap(_play, jobs, chunksize=8))
    else:
        played = [_play(j) for j in jobs]
    results = [r for r, _ in played]
    if profile == CHEATER:
        info = write_dataset(results, out, learn=[m for _, m in played], oracle=True)
    else:
        info = write_dataset(results, out)
    info["seconds"] = round(time.perf_counter() - t0, 1)
    return info


def export(profile: str, ckpt: str, out: str) -> None:
    """Export a ladder checkpoint with its seat label and description (needs torch)."""
    from .export_npz import export as export_npz

    base, flaws = PROFILES[profile]
    rates = ", ".join(f"{f.name} {getattr(flaws, f.name):.0%}" for f in fields(flaws)
                      if getattr(flaws, f.name))  # fmt: skip
    how = f"{base} with deliberate flaws ({rates})" if rates else f"{base}, without flaws"
    desc = f"{DESCRIPTIONS[profile]}\n\nBehaviour-cloned from games of a teacher bot: {how}."
    export_npz(ckpt, out, label=f"Network: {profile}", desc=desc)


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="network ladder helpers")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="checkpoint -> packaged numpy network")
    e.add_argument("profile", choices=sorted(PROFILES))
    e.add_argument("ckpt")
    e.add_argument("out")
    a = ap.parse_args(argv)
    export(a.profile, a.ckpt, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CHEATER", "PROFILES", "Flaws", "TeacherAgent", "fabricate", "game_rounds", "teachers"]
