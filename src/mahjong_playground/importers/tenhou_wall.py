"""Tenhou walls rebuilt from the mjlog shuffle seed (#129).

Tenhou game records (mjlog XML, since about 2010) carry
``<SHUFFLE seed="mt19937ar-sha512-n288-base64,...">``. With Tenhou's published
shuffle, that seed gives every round's complete wall, not just the tiles that were seen:

- MT19937 ``init_by_array`` over the 624 little-endian seed words;
- per round, 288 outputs, SHA-512 over 9 blocks of 32 words gives 144 words ``rnd``;
- ``yama = 0..135``; for ``i < 135`` swap ``yama[i]`` with ``yama[i + rnd[i] % (136 - i)]``;
- dice ``rnd[135] % 6``, ``rnd[136] % 6`` (0-based, as in the record's INIT);
- hands are dealt from ``yama[135]`` downwards, 4-4-4-1 starting with the dealer; the
  dead wall is ``yama[0:14]`` with the first dora indicator at ``yama[5]``.

Tenhou tile ids are the engine's tile ids (``id // 4`` is the type; 16/52/88 are red).
"""

from __future__ import annotations

import base64
import hashlib
import struct

from ..engine import DORA_INDICATORS, LIVE_START, RINSHAN, URA_INDICATORS

# the tiles drawn after the 1st..4th kan, as indices into yama. 1st and 2nd are checked
# against recorded kans (tests/test_tenhou_wall.py); 3rd and 4th follow the same pattern
RINSHAN_ORDER = (1, 0, 3, 2)


class _MT:
    """MT19937 (mt19937ar.c), seeded with ``init_by_array``."""

    def __init__(self, key: list[int]) -> None:
        mt = [0] * 624
        mt[0] = 19650218
        for k in range(1, 624):
            mt[k] = (1812433253 * (mt[k - 1] ^ (mt[k - 1] >> 30)) + k) & 0xFFFFFFFF
        i, j, n = 1, 0, len(key)
        for _ in range(max(624, n)):
            x = mt[i - 1] ^ (mt[i - 1] >> 30)
            mt[i] = ((mt[i] ^ (x * 1664525)) + key[j] + j) & 0xFFFFFFFF
            i, j = i + 1, j + 1
            if i >= 624:
                mt[0], i = mt[623], 1
            if j >= n:
                j = 0
        for _ in range(623):
            x = mt[i - 1] ^ (mt[i - 1] >> 30)
            mt[i] = ((mt[i] ^ (x * 1566083941)) - i) & 0xFFFFFFFF
            i += 1
            if i >= 624:
                mt[0], i = mt[623], 1
        mt[0] = 0x80000000
        self.mt, self.i = mt, 624

    def next(self) -> int:
        if self.i >= 624:
            mt = self.mt
            for k in range(624):
                y = (mt[k] & 0x80000000) | (mt[(k + 1) % 624] & 0x7FFFFFFF)
                mt[k] = mt[(k + 397) % 624] ^ (y >> 1) ^ (0x9908B0DF if y & 1 else 0)
            self.i = 0
        y = self.mt[self.i]
        self.i += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        return y ^ (y >> 18)


def seed_walls(seed: str, n: int) -> list[tuple[list[int], tuple[int, int]]]:
    """``(yama, dice)`` for the first ``n`` rounds. ``seed``: the text after
    ``mt19937ar-sha512-n288-base64,`` in the record's SHUFFLE element."""
    raw = base64.b64decode(seed)
    mt = _MT(list(struct.unpack(f"<{len(raw) // 4}I", raw[: len(raw) // 4 * 4])))
    out = []
    for _ in range(n):
        src = [mt.next() for _ in range(288)]
        rnd: list[int] = []
        for b in range(9):
            block = struct.pack("<32I", *src[32 * b : 32 * b + 32])
            rnd += struct.unpack("<16I", hashlib.sha512(block).digest())
        yama = list(range(136))
        for i in range(135):
            k = i + rnd[i] % (136 - i)
            yama[i], yama[k] = yama[k], yama[i]
        out.append((yama, (rnd[135] % 6, rnd[136] % 6)))
    return out


def yama_to_engine(yama: list[int], dealer: int,
                   rinshan: tuple[int, ...] = RINSHAN_ORDER) -> list[int]:  # fmt: skip
    """A Tenhou ``yama`` in the engine's wall layout (``docs/architecture.md``)."""
    wall = [0] * 136
    pos = 135
    filled = [0] * 4
    for block in range(4):
        for q in range(4):
            p = (dealer + q) % 4
            for _ in range(4 if block < 3 else 1):
                wall[13 * p + filled[p]] = yama[pos]
                filled[p] += 1
                pos -= 1
    for i in range(70):  # live wall: yama[83] down to yama[14]
        wall[LIVE_START + i] = yama[pos - i]
    for k, y in enumerate(rinshan):
        wall[RINSHAN[k]] = yama[y]
    for k in range(5):
        wall[DORA_INDICATORS[k]] = yama[5 + 2 * k]
        wall[URA_INDICATORS[k]] = yama[4 + 2 * k]
    return wall
