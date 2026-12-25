"""Elo World tier 5 (#89): bots that search instead of following rules.

``ukeire-max`` searches the hand only: the stock heuristic with two-step tile efficiency
and no defence at all (the issue's "Ukeire Maximizer"). ``ev-bot`` and ``monte-carlo``
play out their candidate moves with the C++ core's Monte Carlo playouts
(:func:`~mahjong_playground.odds.compute` with ``viewer``), the same machinery as the GUI's
move review. A playout only knows what the bot's seat can see: the other concealed hands
and the wall are redealt for every playout (riichi hands stay tenpai), and every candidate
gets the same seeds, so their playouts are paired.

Playouts run to the end of the hand (a whole game per playout is ~10x the cost):

- ``ev-bot`` keeps the move with the best expected points: win chance x hand value minus
  deal-in chance x loss, in one number.
- ``monte-carlo`` keeps the move with the best expected placement (Tenhou rank points):
  the scores at the end of each playout become placement odds, exact in the last hand,
  else averaged over sampled score swings in the hands still to come
  (:func:`placement_values`).

Candidates come from ``heuristic-plus`` (its own choice), the most efficient discards, the
safest tile when someone threatens, riichi or not, and call or pass. A bot only leaves
``heuristic-plus``'s choice when another candidate is better beyond the playout noise.

The core replays the hand from its wall and every action so far, so the bots keep the
hand's action list from :meth:`Agent.observe` events. Pass decisions in call windows
are not events; a shadow copy of the hand fills them in (it reads only who had a call
choice, never a hidden tile, and decides nothing). The real wall goes to the core only
to replay the hand; with ``viewer`` set the core redeals everything this seat can't see.
"""

from __future__ import annotations

import math

from ...actions import CHI_HIGH, CHI_LOW, CHI_MID, DAIMINKAN, PASS, PON, RIICHI, RON, TSUMO
from ...engine import CALL
from ...log import pack
from ...rewards import TENHOU_PLACEMENT
from ..registry import register
from .base import discard_options
from .plus import HeuristicPlus, Lookahead, _discard_eval
from .tier2 import FullPush

CALLS = (CHI_LOW, CHI_MID, CHI_HIGH, PON, DAIMINKAN)


class _Search(HeuristicPlus):
    """heuristic-plus whose discard, riichi and call choices are checked by playouts."""

    needs_core = True
    n = 64  # playouts per candidate
    top = 2  # most efficient discards added as candidates
    z = 1.0  # a candidate replaces the base move beyond z paired standard errors
    threads = 1

    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self._seed = seed
        self._shadow = None
        self._start: dict | None = None
        self._acts: list[int] = []
        self._window: dict[int, int] = {}
        self._decisions = 0
        self.searched = 0  # decisions that ran playouts (stats)

    # -- the hand's action list ------------------------------------------------------

    def observe(self, obs, event) -> None:
        kind, p, a = event
        if kind == "round_start":
            st = obs._s
            self._shadow = st.clone()
            self._start = {"rules": st.rules, "wall": list(st.wall),
                           "round_wind": st.round_wind, "dealer": st.dealer,
                           "scores": list(st.scores), "honba": st.honba,
                           "sticks": st.sticks}  # fmt: skip
            self._acts = []
            self._window = {}
        elif self._shadow is None:
            return
        elif kind == "action":
            self._flush()
            self._feed(p, a)
        elif kind == "call":
            self._window[p] = a
        elif kind == "round_end":
            self._shadow = None

    def _feed(self, p: int, a: int) -> None:
        self._shadow.step(p, a, validate=False)
        self._acts.append(pack(p, a))

    def _flush(self) -> None:
        """Close a call window the events left open: the callers' calls, passes for the
        rest."""
        sh = self._shadow
        if sh is not None and sh.phase == CALL and sh.result is None:
            for q in sh.to_act():
                self._feed(q, self._window.get(q, PASS))
        self._window = {}

    def _in_sync(self, obs) -> bool:
        sh, st = self._shadow, obs._s
        return (sh is not None and sh.result is None and sh.phase == st.phase
                and sh.turn == st.turn and sh.tiles_left == st.tiles_left
                and sh.discards == st.discards)  # fmt: skip

    # -- search ------------------------------------------------------------------------

    unit = ""  # what a playout value measures (shown in the GUI)

    def act(self, obs, mask: int) -> int:
        self.last_info = None
        base = super().act(obs, mask)
        if base in (TSUMO, RON) or not mask & (mask - 1) or _discard_eval is None:
            return base
        if obs.phase != CALL:
            self._flush()
        if not self._in_sync(obs):
            return base
        cands = self._candidates(obs, mask, base)
        if len(cands) < 2:
            return base
        return self._best(obs, cands, base)

    def _candidates(self, obs, mask: int, base: int) -> list[int]:
        out = [base]
        if obs.phase == CALL:
            out += [a for a in (PASS, *CALLS) if mask >> a & 1]
        else:
            if mask >> RIICHI & 1:
                out.append(RIICHI)
            options = discard_options(mask)
            if len(options) > 1:
                p = obs.player
                needed = 4 - len(obs.melds[p])
                closed = not obs.melds[p] or all(m[0] == 3 for m in obs.melds[p])
                unseen = self._unseen(obs)
                sh, uk = _discard_eval(obs.counts[:], needed, unseen, closed, -1)
                eff = sorted(options, key=lambda t: (sh[t], -uk[t]))
                out += [options[t] for t in eff[: self.top]]
                threats = self._threats(obs)
                if threats and not obs.riichi[p]:
                    safe = min(options, key=lambda t: (self._danger(obs, t, threats, unseen),
                                                        sh[t], -uk[t]))  # fmt: skip
                    out.append(options[safe])
        seen: set[int] = set()
        return [a for a in out if not (a in seen or seen.add(a))]

    def _playout(self, obs, a: int, seed: int):
        """Per-playout values of playing ``a`` (a list), or None if ``a`` ends the hand."""
        from ... import odds

        me = obs.player
        s2 = self._shadow.clone()
        s2.step(me, a, validate=False)
        if s2.result is not None:
            return None
        pos = dict(self._start, actions=[*self._acts, pack(me, a)])
        r = odds.compute(pos, n=self.n, seed=seed, viewer=me, full_game=False,
                         want_scores=True, threads=self.threads)  # fmt: skip
        return self._values(r["scores"], me, hands_left(self._start, self.rules))

    def _values(self, scores, me: int, left: int) -> list[float]:
        raise NotImplementedError

    def _best(self, obs, cands: list[int], base: int) -> int:
        self._decisions += 1
        seed = (self._seed * 1_000_003 + self._decisions * 7919) & 0xFFFFFFFF
        vals = {}
        for a in cands:
            v = self._playout(obs, a, seed)
            if v is None:
                return base
            vals[a] = v
        self.searched += 1
        best, gain = base, 0.0
        for a, v in vals.items():
            if a == base:
                continue
            g, se = _gain(v, vals[base])
            if g > self.z * se and g > gain:
                best, gain = a, g
        ranked = sorted(vals.items(), key=lambda av: -_mean(av[1]))
        self.last_info = {"search": [[a, _mean(v)] for a, v in ranked], "unit": self.unit,
                          "n": self.n}  # fmt: skip
        return best


def _mean(v: list[float]) -> float:
    return round(sum(v) / len(v), 4)


def _gain(a: list[float], b: list[float]) -> tuple[float, float]:
    """(mean of a - b, its paired standard error)."""
    d = [x - y for x, y in zip(a, b, strict=True)]
    m = sum(d) / len(d)
    var = sum((x - m) ** 2 for x in d) / max(1, len(d) - 1)
    return m, math.sqrt(var / len(d))


@register("monte-carlo", 5, "Plays each candidate move out to the end of the hand many times "
          "(seeing only its own hand) and keeps the best expected placement")  # fmt: skip
class MonteCarlo(_Search):
    unit = "rank points"

    def _values(self, scores, me, left):
        return placement_values(scores, me, left)


@register("ev-bot", 5, "Plays each candidate move out to the end of the hand and keeps the "
          "best expected points: win odds x value minus deal-in risk x loss")  # fmt: skip
class EVBot(_Search):
    unit = "thousand points"

    def _values(self, scores, me, left):
        return [x[me] / 1000.0 for x in scores]


@register("ukeire-max", 5, "Pure tile efficiency: the most tiles that improve the hand, two "
          "draws ahead; never folds")  # fmt: skip
class UkeireMax(Lookahead, FullPush):
    pass


SPREAD = 4500.0  # standard deviation of one seat's score change per hand (points)


def hands_left(start: dict, rules) -> int:
    """Hands after the current one until the scheduled end (renchan not counted)."""
    last_wind = 0 if rules.game_length == "tonpuusen" else 1
    return max(0, (last_wind - start["round_wind"]) * 4 + 3 - start["dealer"])


_SWINGS = None  # fixed normal draws (common random numbers: deterministic, paired)
FUTURES = 64  # futures sampled per playout


def _swings():
    global _SWINGS
    if _SWINGS is None:
        import numpy as np

        _SWINGS = np.random.default_rng(89).standard_normal((FUTURES, 4))
    return _SWINGS


def placement_values(scores, me: int, left: int) -> list[float]:
    """Expected Tenhou rank points of seat ``me`` for each row of ``scores`` (the four
    scores at the end of a playout), with ``left`` hands still to go: exact in the last
    hand, else averaged over ``FUTURES`` futures where every score moves by a normal swing
    of ``SPREAD * sqrt(left)``. Ties go to the lower seat, as in the final ranking."""
    import numpy as np

    pts = np.asarray(TENHOU_PLACEMENT)
    s = np.asarray(scores, dtype=np.float64).reshape(-1, 1, 4)  # (playouts, 1, 4)
    if left > 0:
        s = s + SPREAD * math.sqrt(left) * _swings()[None]  # (playouts, futures, 4)
    s = s - np.arange(4) * 1e-6  # ties: the lower seat ranks first
    above = (s > s[..., me : me + 1]).sum(axis=-1)  # rivals above me
    return pts[above].mean(axis=-1).tolist()


def placement_value(scores, me: int, left: int) -> float:
    return placement_values([scores], me, left)[0]


__all__ = ["EVBot", "MonteCarlo", "UkeireMax", "hands_left", "placement_value", "placement_values"]
