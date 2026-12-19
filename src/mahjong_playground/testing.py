"""Helpers for building deterministic walls in tests and benchmarks."""

import random

from .engine import DEAD_START, DORA_INDICATORS, HAND_SIZE, LIVE_START
from .tiles import NUM_TILES, parse_tiles


def make_wall(
    hands: list[str] | None = None,
    draws: str = "",
    dora: str = "",
    seed: int = 0,
) -> list[int]:
    """Build a 136-tile wall for ``GameState.new_round(wall=...)`` (engine layout).

    ``hands``: up to 4 strings (seat 0..3), each <= 13 tiles.
    ``draws``: live-wall draws in order (the first is the dealer's 14th tile).
    ``dora``: the first dora indicator tile (optional).
    Unspecified slots are filled with the remaining tiles, shuffled with ``seed``.
    """
    hands = list(hands or [])
    if len(hands) > 4:
        raise ValueError("at most 4 hands")
    hands += [""] * (4 - len(hands))
    used: set[int] = set()
    hand_ids = [parse_tiles(h, used) for h in hands]
    draw_ids = parse_tiles(draws, used)
    dora_ids = parse_tiles(dora, used)
    if any(len(h) > HAND_SIZE for h in hand_ids) or len(dora_ids) > 1:
        raise ValueError("too many tiles for a hand or dora")
    if len(draw_ids) > DEAD_START - LIVE_START:
        raise ValueError("too many draws")
    filler = [t for t in range(NUM_TILES) if t not in used]
    random.Random(seed).shuffle(filler)

    wall: list[int] = []
    for h in hand_ids:
        wall += h + [filler.pop() for _ in range(HAND_SIZE - len(h))]
    wall += draw_ids
    wall += [filler.pop() for _ in range(DEAD_START - len(wall))]
    dead = [filler.pop() for _ in range(NUM_TILES - DEAD_START - len(dora_ids))]
    if dora_ids:
        dead.insert(DORA_INDICATORS[0] - DEAD_START, dora_ids[0])
    wall += dead
    assert not filler and len(wall) == NUM_TILES
    return wall
