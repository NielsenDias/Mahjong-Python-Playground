"""Observation encoding for learning agents (#49).

A player's observation is written into a preallocated float32 buffer laid out as
``NUM_PLANES x 34`` tile planes followed by ``NUM_SCALARS`` scalar features. Seats are
relative to the observer (0 = self, 1 = right / next, 2 = across, 3 = left).

Only information the player is allowed to see is read. ``oracle=True`` appends
``ORACLE_PLANES`` planes of hidden information, for oracle-guided training and the
cheater networks (planes after the 49 public ones):

==========  ==============================================================
o+0..2      relative seat 1..3: closed hand (counts)
o+3         ura dora indicators (counts)
o+4         live wall (counts)
o+5         the next tile drawn (one-hot)
o+6..9      this seat's next 4 draws if nobody calls, in order (one-hot each)
o+10..12    relative seat 1..3: its winning tiles when its hand is 3n+1
==========  ==============================================================

Tile planes (34 wide each):

==========  ==============================================================
0-3         own closed hand: count >= 1, >= 2, >= 3, == 4 (drawn tile included)
4           own red fives (at 5m / 5p / 5s)
5           own drawn tile
6           dora indicators (counts)
7           dora tiles (counts, one per indicator)
8           tile offered in the current call window
9 + 10r     seat r: meld tiles (counts)
10 + 10r    seat r: all discards (counts)
11 + 10r    seat r: discards that were called
12 + 10r    seat r: tsumogiri discards
13 + 10r    seat r: riichi declaration tile
14-18 + 10r seat r: last five discards, most recent first (one-hot)
==========  ==============================================================

Scalars: seat wind (4), round wind (4), riichi per relative seat (4), scores per
relative seat / 100000 (4), dealer relative seat (4), call offered by relative seat (4),
honba / 10, riichi sticks / 10, tiles left / 70, kans / 4, phase is own turn, phase is a
call window, riichi declaration pending.
"""

from array import array

import numpy as np

from .engine import CALL, F_CALLED, F_RIICHI, F_TSUMOGIRI, SELF, GameState
from .hand import waits
from .scoring import meld_types

NUM_PLANES = 49
NUM_SCALARS = 31
ORACLE_PLANES = 13
OWN_DRAWS = 4
RECENT = 5


def _dora(i: int) -> int:
    if i < 27:
        return i - i % 9 + (i % 9 + 1) % 9
    return 27 + (i - 26) % 4 if i < 31 else 31 + (i - 30) % 3


_DORA = tuple(_dora(i) for i in range(34))
_MELD_TYPES = {(k, t): tuple(meld_types(k, t)) for k in range(5) for t in range(34)}
# flat plane indices for a hand count: count k sets planes 0..k-1 at column t
_HAND_IDX = tuple(tuple(tuple(j * 34 + t for j in range(k)) for k in range(5)) for t in range(34))


def own_draws(st: GameState, p: int, k: int = OWN_DRAWS) -> list[int]:
    """Wall tile ids seat ``p`` draws next if nobody calls (rinshan draws aside): the
    next drawer is the seat after ``st.turn``, then every fourth live tile."""
    i = st.live_pos + (p - st.turn - 1) % 4
    out = []
    while len(out) < k and i < st.live_end:
        out.append(st.wall[i])
        i += 4
    return out


def obs_size(oracle: bool = False) -> int:
    return (NUM_PLANES + (ORACLE_PLANES if oracle else 0)) * 34 + NUM_SCALARS


class Encoder:
    """Writes observations into numpy buffers. One instance can serve every seat.

    Features are written into a zeroed ``array('f')`` (cheap per-item writes from Python)
    and copied into the numpy buffer in one call.
    """

    __slots__ = ("oracle", "size", "n_planes", "_n", "_zero")

    def __init__(self, oracle: bool = False) -> None:
        self.oracle = oracle
        self.n_planes = NUM_PLANES + (ORACLE_PLANES if oracle else 0)
        self._n = self.n_planes * 34
        self.size = self._n + NUM_SCALARS
        self._zero = bytes(4 * self.size)

    def encode_obs(self, obs, out: np.ndarray | None = None) -> np.ndarray:
        """Encode an agent's :class:`~.observation.Observation` (for learned agents)."""
        return self.encode(obs._s, obs.player, out)

    def encode(self, st: GameState, p: int, out: np.ndarray | None = None) -> np.ndarray:
        """Encode seat ``p``'s view of ``st`` into ``out`` (1-D float32, length ``size``)."""
        if out is None:
            out = np.empty(self.size, np.float32)
        buf = array("f", self._zero)
        c = st.counts[p]
        hidx = _HAND_IDX
        for t in range(34):
            k = c[t]
            if k:
                for i in hidx[t][k]:
                    buf[i] = 1.0
        aka = st.aka[p]
        if aka:
            if aka & 1:
                buf[4 * 34 + 4] = 1.0
            if aka & 2:
                buf[4 * 34 + 13] = 1.0
            if aka & 4:
                buf[4 * 34 + 22] = 1.0
        d = st.drawn[p]
        if d >= 0:
            buf[5 * 34 + (d >> 2)] = 1.0
        for tid in st.dora_indicators:
            t = tid >> 2
            buf[6 * 34 + t] += 1.0
            buf[7 * 34 + _DORA[t]] += 1.0
        phase = st.phase
        if phase == CALL:
            buf[8 * 34 + st.window_tile] = 1.0

        mt = _MELD_TYPES
        for r in range(4):
            q = (p + r) % 4
            base = (9 + 10 * r) * 34
            for kind, t, _f, _red in st.melds[q]:
                for x in mt[kind, t]:
                    buf[base + x] += 1.0
            ds = st.discards[q]
            if ds:
                b1 = base + 34
                for x in ds:
                    t = x & 63
                    buf[b1 + t] += 1.0
                    if x & (F_CALLED | F_TSUMOGIRI | F_RIICHI):
                        if x & F_CALLED:
                            buf[b1 + 34 + t] += 1.0
                        if x & F_TSUMOGIRI:
                            buf[b1 + 68 + t] += 1.0
                        if x & F_RIICHI:
                            buf[b1 + 102 + t] = 1.0
                b = base + 5 * 34
                for x in reversed(ds[-RECENT:]):
                    buf[b + (x & 63)] = 1.0
                    b += 34

        if self.oracle:
            o = NUM_PLANES * 34
            for r in (1, 2, 3):
                cq = st.counts[(p + r) % 4]
                b = o + (r - 1) * 34
                for t in range(34):
                    if cq[t]:
                        buf[b + t] = cq[t]
            for tid in st.ura_indicators:
                buf[o + 3 * 34 + (tid >> 2)] += 1.0
            w = st.wall
            b = o + 4 * 34
            lp, le = st.live_pos, st.live_end
            for i in range(lp, le):
                buf[b + (w[i] >> 2)] += 1.0
            if lp < le:
                buf[o + 5 * 34 + (w[lp] >> 2)] = 1.0
            for i, tid in enumerate(own_draws(st, p)):
                buf[o + (6 + i) * 34 + (tid >> 2)] = 1.0
            for r in (1, 2, 3):
                q = (p + r) % 4
                cq = st.counts[q]
                if sum(cq) % 3 == 1:
                    b = o + (9 + r) * 34
                    for t in waits(cq, list(st.keys[q]), not st.melds[q]):
                        buf[b + t] = 1.0

        n = self._n
        # scalars
        sc = [0.0] * NUM_SCALARS
        sc[(p - st.dealer) % 4] = 1.0  # seat wind
        sc[4 + st.round_wind % 4] = 1.0
        riichi = st.riichi
        scores = st.scores
        for r in range(4):
            q = (p + r) % 4
            if riichi[q]:
                sc[8 + r] = 1.0
            sc[12 + r] = scores[q] / 100000.0
        sc[16 + (st.dealer - p) % 4] = 1.0
        if phase == CALL:
            src = st.last_discarder if st.window == 0 else st.turn
            sc[20 + (src - p) % 4] = 1.0
        sc[24] = st.honba / 10.0
        sc[25] = st.sticks / 10.0
        sc[26] = st.tiles_left / 70.0
        sc[27] = st.kans / 4.0
        own = phase == SELF and st.turn == p
        sc[28] = 1.0 if own else 0.0
        sc[29] = 1.0 if phase == CALL else 0.0
        sc[30] = 1.0 if (own and st.riichi_declaring) else 0.0
        buf[n:] = array("f", sc)
        out[:] = np.frombuffer(buf, np.float32)
        return out
