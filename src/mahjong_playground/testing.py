"""Helpers for building deterministic walls in tests and benchmarks."""

import random

from .gameboard import DEAD_WALL_SIZE, HAND_SIZE, NUM_PLAYERS
from .tiles import NUM_TILES, parse_tiles


def make_wall(
    hands: list[str] | None = None,
    draws: str = "",
    dead: str = "",
    seed: int = 0,
) -> list[int]:
    """Build a 136-tile wall for ``GameBoard.setup_board(wall=...)``.

    ``hands``: up to 4 strings (East, South, West, North), each <= 13 tiles.
    ``draws``: live-wall draws in order (the first one is East's initial draw).
    ``dead``: first dead-wall tiles (the first one is the dora indicator).
    Unspecified slots are filled with the remaining tiles, shuffled with ``seed``.
    """
    hands = list(hands or [])
    if len(hands) > NUM_PLAYERS:
        raise ValueError("at most 4 hands")
    hands += [""] * (NUM_PLAYERS - len(hands))

    used: set[int] = set()
    dead_ids = parse_tiles(dead, used)
    hand_ids = [parse_tiles(h, used) for h in hands]
    draw_ids = parse_tiles(draws, used)
    if len(dead_ids) > DEAD_WALL_SIZE or any(len(h) > HAND_SIZE for h in hand_ids):
        raise ValueError("too many tiles for dead wall or a hand")

    filler = [t for t in range(NUM_TILES) if t not in used]
    random.Random(seed).shuffle(filler)

    def segment(ids: list[int], size: int) -> list[int]:
        return ids + [filler.pop() for _ in range(size - len(ids))]

    wall = segment(dead_ids, DEAD_WALL_SIZE)
    for h in hand_ids:
        wall += segment(h, HAND_SIZE)
    wall += draw_ids + filler
    return wall
