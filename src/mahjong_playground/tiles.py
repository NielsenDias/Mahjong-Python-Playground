"""Tile encoding helpers.

Tiles are identified by an id in ``0..135`` (4 copies of 34 tile types):

======  =========  ======================================================
ids     types      meaning
======  =========  ======================================================
0-35    0-8        Man (characters) 1-9
36-71   9-17       Pin (circles) 1-9
72-107  18-26      Sou (bamboo) 1-9
108-123 27-30      Winds: East, South, West, North
124-135 31-33      Dragons: White, Green, Red
======  =========  ======================================================

``tile_id // 4`` gives the tile type (0..33). Strings use the common
``"123m456p789s1234567z"`` notation (``z``: 1-4 winds E/S/W/N, 5-7 dragons W/G/R).
Red fives are copy 0 of each five (ids 16, 52, 88) and are written ``0m``/``0p``/``0s``;
a plain ``5`` picks the non-red copies first.
"""

NUM_TILES = 136
NUM_TYPES = 34
SUITS = "mpsz"


def tile_type(tile_id: int) -> int:
    return tile_id >> 2


def parse_tiles(text: str, used: set[int] | None = None) -> list[int]:
    """Parse ``"123m11z"`` into tile ids, taking the lowest unused copy of each type.

    ``used`` is updated in place so several calls can share a pool of copies.
    """
    used = set() if used is None else used
    ids: list[int] = []
    digits: list[int] = []
    for ch in text.replace(" ", ""):
        if ch.isdigit():
            digits.append(int(ch))
            continue
        if ch not in SUITS:
            raise ValueError(f"invalid tile string {text!r}: unexpected {ch!r}")
        base = SUITS.index(ch) * 9
        for d in digits:
            if d == 0:
                if ch == "z":
                    raise ValueError(f"invalid tile 0z in {text!r}")
                copies: tuple[int, ...] = (0,)
                d = 5
            elif not (1 <= d <= (7 if ch == "z" else 9)):
                raise ValueError(f"invalid tile {d}{ch} in {text!r}")
            else:
                copies = (1, 2, 3, 0) if (d == 5 and ch != "z") else (0, 1, 2, 3)
            t = base + d - 1
            for copy in copies:
                tid = t * 4 + copy
                if tid not in used:
                    used.add(tid)
                    ids.append(tid)
                    break
            else:
                raise ValueError(f"no copy of {d}{ch} left in {text!r}")
        digits = []
    if digits:
        raise ValueError(f"invalid tile string {text!r}: trailing digits without suit")
    return ids


RED_FIVE_IDS = (16, 52, 88)


def tiles_to_string(tile_ids, aka: bool = False) -> str:
    """Inverse of :func:`parse_tiles` (sorted). With ``aka``, red fives print as ``0``."""
    groups: dict[str, list[str]] = {s: [] for s in SUITS}
    for tid in sorted(tile_ids):
        t = tid >> 2
        red = aka and tid in RED_FIVE_IDS
        groups[SUITS[t // 9]].append("0" if red else str(t % 9 + 1))
    return "".join("".join(v) + s for s, v in groups.items() if v)
