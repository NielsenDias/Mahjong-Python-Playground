"""A cheating teacher: the Houou network, overruled by hidden information (#92).

Design: ``docs/superpowers/specs/2026-12-23-cheating-networks-design.md``. The teacher
plays the packaged Houou network (``bc_houou.npz``) and, on a share ``rate`` of its
decisions, reads what nobody may see through ``obs._s`` (the live game state):

1. a win is always taken;
2. discards (and kans) never deal into an opponent's actual wait when another move
   doesn't; among discards the network rates close to its top one it keeps the one whose
   shape this seat's real next draws improve soonest;
3. it skips a call when one of its next two draws (without the call) would win.

It is ground truth for cheat flagging and the teacher of the cheater network
(``mahjong-bc fabricate cheater``). Every choice is seeded.
"""

from __future__ import annotations

import random

import numpy as np

from ..actions import CHI_LOW, DAIMINKAN, DISCARD_AKA, FIVES, PASS, RON, TSUMO
from ..agents import Agent
from ..config import DEFAULT_RULES, RuleConfig
from ..encode import own_draws
from ..engine import CALL, SELF, GameState
from ..hand import is_agari, shanten, suit_keys

#: discards rated at least this share of the network's top discard are "close"
CLOSE = 0.2
#: how many of its own next draws the wall peek looks at, and their decay
PEEK, DECAY = 6, 0.8
CALLS = range(CHI_LOW, DAIMINKAN + 1)


def tile_of(action: int) -> int:
    """Tile type discarded by a discard action (``0..36``)."""
    return action if action < DISCARD_AKA else FIVES[action - DISCARD_AKA]


def deals_in(st: GameState, p: int, action: int) -> bool:
    """Would ``action`` by seat ``p`` let another seat ron right now? (A clone is
    stepped; ``st`` is untouched.) A riichi declaration deals in when every discard it
    allows does."""
    c = st.clone()
    c.step(p, action, False)
    if c.phase == SELF and c.turn == p:  # riichi declared or a kan: a discard comes next
        follow = c.legal_actions(p)
        return all(deals_in(c, p, a) for a in range(DISCARD_AKA + 3) if follow >> a & 1)
    if c.phase != CALL:
        return False
    return any(c.call_masks[q] >> RON & 1 for q in range(4) if q != p)


def peek(st: GameState, p: int, action: int) -> float:
    """How soon this seat's real next draws improve its hand after discarding."""
    counts = list(st.counts[p])
    counts[tile_of(action)] -= 1
    need = 4 - len(st.melds[p])
    base = shanten(counts, None, need)
    score = 0.0
    for i, tid in enumerate(own_draws(st, p, PEEK)):
        t = tid >> 2
        counts[t] += 1
        if shanten(counts, None, need) < base:
            score += DECAY**i
        counts[t] -= 1
    return score


def wins_soon(st: GameState, p: int, k: int = 2) -> bool:
    """Would one of this seat's next ``k`` draws (nobody calling) complete its hand?"""
    counts = list(st.counts[p])
    closed = not st.melds[p]
    for tid in own_draws(st, p, k):
        counts[tid >> 2] += 1
        win = is_agari(counts, suit_keys(counts), closed)
        counts[tid >> 2] -= 1
        if win:
            return True
    return False


class CheatTeacher(Agent):
    """The Houou network that cheats on a share ``rate`` of its decisions."""

    name = "cheat-houou"

    def __init__(self, rate: float = 1.0, seed: int = 0, net=None) -> None:
        from .numpy_net import NumpyPolicyAgent

        self.rate = rate
        self.seed = seed
        self.honest = NumpyPolicyAgent(net, seed)
        self.rng = random.Random(seed)
        self.last_info = None

    def reset(self, seat: int, rules: RuleConfig = DEFAULT_RULES) -> None:
        super().reset(seat, rules)
        self.honest.reset(seat, rules)

    def act(self, obs, mask: int) -> int:
        if not mask & (mask - 1):
            return mask.bit_length() - 1
        probs, value, _ = self.honest.evaluate(obs, mask)
        honest = int(np.argmax(probs))
        roll = self.rng.random() < self.rate  # rolled on every choice: stable seeding
        move = honest
        for win in (TSUMO, RON):
            if mask >> win & 1:
                move = win
                break
        else:
            if roll:
                move = self._cheat(obs._s, obs.player, mask, probs, honest)
        top = np.argsort(-probs)[:3]
        cheated = roll and move != honest and move not in (TSUMO, RON)  # wins are public
        self.last_info = {"value": round(value, 3), "cheated": cheated,
                          "policy": [[int(i), round(float(probs[i]), 3)] for i in top]}  # fmt: skip
        return move

    def _cheat(self, st: GameState, p: int, mask: int, probs: np.ndarray, honest: int) -> int:
        if st.phase == CALL:
            if honest in CALLS and wins_soon(st, p):
                return PASS
            return honest
        discards = [a for a in range(DISCARD_AKA + 3) if mask >> a & 1]
        if not discards:
            return honest
        if honest not in discards and not deals_in(st, p, honest):
            return honest  # riichi, kan, kyuushu ... that deal into nobody
        top = max(probs[a] for a in discards)
        safe = [a for a in discards if not deals_in(st, p, a)]
        close = [a for a in safe if probs[a] >= CLOSE * top] or safe
        if not close:
            return honest  # every move deals in
        return max(close, key=lambda a: (peek(st, p, a) + 0.1 * probs[a] / top, probs[a]))
