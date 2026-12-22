"""Wall strings (Mahjong Soul ``paishan``) to the engine's wall layout (#132).

A Mahjong Soul game record carries each round's full wall as a 272-character string,
two characters per tile (``1m``..``9m``, ``0m`` red five, ``1z``..``7z``). Its order was
checked against a real record (``tests/test_majsoul.py``: the deal, every draw, a kan's
replacement tile and dora, ura dora, and the round's hash):

- ``[0:52]``: the deal, 4-4-4 then 1 each, starting with the dealer;
- ``[52:122]``: the live wall in draw order (the dealer's 14th tile first);
- ``[122:136]``: the dead wall. Dora indicator *i* is ``dead[9 - 2i]`` (paishan 131, 129,
  ...) with its ura just before it at ``dead[8 - 2i]``; kan replacement tiles come from
  the end, ``dead[13]`` first. The record seen had one kan; the next three replacements
  (``dead[12], dead[11], dead[10]``) follow the same stacks, as other Mahjong Soul tools
  read them.

The engine layout is in ``docs/architecture.md`` ("Wall layout"): seat *p* is dealt
``wall[13p : 13p + 13]``, the live wall starts at 52, rinshan 122-125, dora indicators
126, 128, ..., ura 127, 129, ...
"""

from __future__ import annotations

import re

from ..engine import DORA_INDICATORS, LIVE_START, RINSHAN, URA_INDICATORS
from ..tiles import RED_FIVE_IDS, parse_tiles

MAJSOUL_VERIFIED = True
ORDERS = ("majsoul", "engine")
_RINSHAN_DEAD = (13, 12, 11, 10)


def _majsoul_to_engine(dealer: int) -> list[int]:
    """Engine wall position of each paishan index."""
    out = [0] * 136
    for c in range(12):  # 4-tile chunks: round j, relative seat r
        j, r = divmod(c, 4)
        seat = (dealer + r) % 4
        for k in range(4):
            out[4 * c + k] = 13 * seat + 4 * j + k
    for r in range(4):
        out[48 + r] = 13 * ((dealer + r) % 4) + 12
    for k in range(LIVE_START, 122):
        out[k] = k
    for i, d in enumerate(_RINSHAN_DEAD):
        out[122 + d] = RINSHAN[i]
    for i in range(5):
        out[122 + 9 - 2 * i] = DORA_INDICATORS[i]
        out[122 + 8 - 2 * i] = URA_INDICATORS[i]
    return out


def parse_wall_text(text: str, order: str = "majsoul", dealer: int = 0) -> tuple[list[int], bool]:
    """A 136-tile string -> (engine-layout wall of tile ids, aka).

    ``aka`` is True when the string writes red fives (``0m``/``0p``/``0s``). ``order`` is
    ``"majsoul"`` or ``"engine"`` (the string is already in engine layout)."""
    if order not in ORDERS:
        raise ValueError(f"wall order must be one of {ORDERS}")
    clean = re.sub(r"[\s,]", "", text)
    tiles: list[int] = []
    used: set[int] = set()
    for m in re.finditer(r"(\d+)([mpsz])|(.)", clean):
        if m.group(3) is not None:
            raise ValueError(f"unexpected {m.group(3)!r} in the wall; read {len(tiles)} tiles")
        for d in m.group(1):
            try:
                tiles += parse_tiles(d + m.group(2), used)
            except ValueError:
                raise ValueError(f"{d}{m.group(2)} is not a valid tile here (a fifth copy, or "
                                 f"0z); read {len(tiles)} tiles before it") from None  # fmt: skip
    if len(tiles) != 136:
        raise ValueError(f"a wall has 136 tiles; read {len(tiles)}")
    aka = bool(re.search(r"0[mps]", clean))
    if order == "engine":
        return tiles, aka
    wall = [0] * 136
    for i, pos in enumerate(_majsoul_to_engine(dealer)):
        wall[pos] = tiles[i]
    return wall, aka


def _name(tid: int, aka: bool) -> str:
    t = tid >> 2
    if aka and tid in RED_FIVE_IDS:
        return "0" + "mps"[t // 9]
    return f"{t % 9 + 1}{'mpsz'[t // 9]}"


def to_paishan(wall: list[int], dealer: int = 0, aka: bool = True) -> str:
    """Engine-layout wall -> Mahjong Soul order string (inverse of ``parse_wall_text``)."""
    m = _majsoul_to_engine(dealer)
    return "".join(_name(wall[m[i]], aka) for i in range(136))
