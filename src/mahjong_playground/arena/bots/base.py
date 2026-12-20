"""Shared plumbing for the Elo World bots.

:class:`SimpleBot` splits a decision into small overridable policies, so most bots
only change how they pick a discard (:meth:`pick`):

- ``wants_win`` (default True), ``wants_riichi`` (True), ``wants_kyuushu`` (False)
- ``call(obs, mask)``: an action from the call window (default PASS)
- ``self_kan(obs, kans)``: a SELF_KAN action or None (default None)
- ``pick(obs, options)``: ``options`` maps tile type -> discard action (red fives are
  only offered when the plain five is not in hand).
"""

from ...actions import DISCARD_AKA, FIVES, KYUUSHU, PASS, RIICHI, RON, SELF_KAN, TSUMO
from ...agents import Agent, _Rng, dora_from_indicator
from ...engine import CALL

ALL_KANS = ((1 << 34) - 1) << SELF_KAN
DISCARDS = (1 << 37) - 1


def discard_options(mask: int) -> dict[int, int]:
    """tile type -> discard action (plain tile preferred over the red five)."""
    out: dict[int, int] = {}
    m = mask & DISCARDS
    while m:
        a = (m & -m).bit_length() - 1
        m &= m - 1
        t = FIVES[a - DISCARD_AKA] if a >= DISCARD_AKA else a
        if t not in out:
            out[t] = a
    return out


def dora_types(obs) -> set[int]:
    return {dora_from_indicator(i >> 2) for i in obs.dora_indicators}


def pond_counts(obs) -> list[int]:
    """How many of each tile type sit in all ponds."""
    c = [0] * 34
    for ds in obs.discards:
        for d in ds:
            c[d & 63] += 1
    return c


class SimpleBot(Agent):
    wants_win = True
    wants_riichi = True
    wants_kyuushu = False

    def __init__(self, seed: int = 0) -> None:
        self.rng = _Rng(seed)

    def act(self, obs, mask: int) -> int:
        if self.wants_win:
            if mask >> TSUMO & 1:
                return TSUMO
            if mask >> RON & 1:
                return RON
        if obs.phase == CALL:
            a = self.call(obs, mask)
            return a if mask >> a & 1 else PASS
        if mask >> KYUUSHU & 1 and self.wants_kyuushu:
            return KYUUSHU
        if mask >> RIICHI & 1 and self.wants_riichi:
            return RIICHI
        if mask & ALL_KANS:
            kans = [SELF_KAN + t for t in range(34) if mask >> (SELF_KAN + t) & 1]
            a = self.self_kan(obs, kans)
            if a is not None:
                return a
        options = discard_options(mask)
        if not options:  # only non-discard actions left (e.g. tsumo/kyuushu we declined)
            rest = mask & ~((1 << TSUMO) | (1 << RON) | (1 << KYUUSHU))
            return (rest or mask).bit_length() - 1
        return self.pick(obs, options)

    def call(self, obs, mask: int) -> int:
        return PASS

    def self_kan(self, obs, kans: list[int]) -> int | None:
        return None

    def pick(self, obs, options: dict[int, int]) -> int:
        return self.rng.choice(list(options.values()))

    # helpers
    def pick_from(self, options: dict[int, int], types) -> int:
        """Random discard among ``types`` (an iterable of tile types) if any are held,
        else among everything."""
        sel = [options[t] for t in types if t in options]
        return self.rng.choice(sel or list(options.values()))
