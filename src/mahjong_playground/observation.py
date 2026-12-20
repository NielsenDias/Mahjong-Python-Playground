"""Per-player view of a round (#42).

:class:`Observation` is a zero-copy, *live* view over a :class:`GameState` that only
exposes what player ``player`` may know: their own hand plus public information
(discards, melds, riichi, dora indicators, scores). It never exposes other players'
hands, the wall, ura dora, or other players' pending call decisions.

Returned lists are the engine's own containers: treat them as read-only, and do not
keep them past the ``act`` call (they change as the game advances). Use
:meth:`Observation.snapshot` for an immutable, JSON-friendly copy.
"""

from .engine import CALL, F_CALLED, F_RED, F_RIICHI, F_TSUMOGIRI, ROUND_END, GameState
from .hand import shanten, waits


class Observation:
    __slots__ = ("_s", "player")

    def __init__(self, state: GameState, player: int) -> None:
        self._s = state
        self.player = player

    # --- own hand -------------------------------------------------------------------

    @property
    def counts(self) -> list[int]:
        """Own closed hand as 34 tile-type counts (includes the drawn tile)."""
        return self._s.counts[self.player]

    @property
    def keys(self) -> list[int]:
        """Incremental suit keys matching ``counts`` (for the fast hand functions)."""
        return self._s.keys[self.player]

    @property
    def aka(self) -> int:
        """Red fives held in the closed hand: bit s set = red five of suit s (m, p, s)."""
        return self._s.aka[self.player]

    @property
    def drawn(self) -> int:
        """Tile id just drawn by this player, or -1."""
        return self._s.drawn[self.player]

    def shanten(self) -> int:
        s = self._s
        p = self.player
        return shanten(s.counts[p], s.keys[p], 4 - len(s.melds[p]))

    def waits(self) -> list[int]:
        s = self._s
        p = self.player
        return waits(s.counts[p], s.keys[p], not s.melds[p])

    # --- public information ---------------------------------------------------------

    @property
    def phase(self) -> int:
        return self._s.phase

    @property
    def turn(self) -> int:
        return self._s.turn

    @property
    def dealer(self) -> int:
        return self._s.dealer

    @property
    def round_wind(self) -> int:
        return self._s.round_wind

    @property
    def seat_wind(self) -> int:
        return (self.player - self._s.dealer) % 4

    @property
    def honba(self) -> int:
        return self._s.honba

    @property
    def sticks(self) -> int:
        return self._s.sticks

    @property
    def scores(self) -> list[int]:
        return self._s.scores

    @property
    def tiles_left(self) -> int:
        return self._s.tiles_left

    @property
    def dora_indicators(self) -> list[int]:
        return self._s.dora_indicators

    @property
    def discards(self) -> list[list[int]]:
        """Per seat: packed entries ``type | F_RED | F_TSUMOGIRI | F_RIICHI | F_CALLED``."""
        return self._s.discards

    @property
    def melds(self) -> list[list[tuple]]:
        """Per seat: ``(kind, type, from_rel, red)``; ankan are public too."""
        return self._s.melds

    @property
    def riichi(self) -> list[bool]:
        return self._s.riichi

    @property
    def last_discarder(self) -> int:
        return self._s.last_discarder

    @property
    def call_tile(self) -> int:
        """Tile type being offered in a call window (discard or added kan), else -1."""
        return self._s.window_tile if self._s.phase == CALL else -1

    @property
    def call_tile_red(self) -> bool:
        return self._s.phase == CALL and self._s.window_red

    @property
    def riichi_declaring(self) -> bool:
        """True while this player picks the discard of a riichi declaration."""
        s = self._s
        return s.phase != ROUND_END and s.turn == self.player and s.riichi_declaring

    def hand_size(self, seat: int) -> int:
        """Number of closed tiles held by ``seat`` (public)."""
        return sum(self._s.counts[seat])

    # --- snapshot ---------------------------------------------------------------------

    def snapshot(self) -> dict:
        """Immutable, JSON-serializable copy of everything this player can see."""
        s = self._s
        p = self.player
        return {
            "player": p,
            "phase": s.phase,
            "turn": s.turn,
            "dealer": s.dealer,
            "round_wind": s.round_wind,
            "seat_wind": self.seat_wind,
            "honba": s.honba,
            "sticks": s.sticks,
            "scores": list(s.scores),
            "tiles_left": s.tiles_left,
            "dora_indicators": list(s.dora_indicators),
            "hand": list(s.counts[p]),
            "aka": s.aka[p],
            "drawn": s.drawn[p],
            "hand_sizes": [sum(c) for c in s.counts],
            "discards": [[decode_discard(d) for d in ds] for ds in s.discards],
            "melds": [[list(m) for m in ms] for ms in s.melds],
            "riichi": list(s.riichi),
            "call_tile": self.call_tile,
            "call_tile_red": self.call_tile_red,
        }


def decode_discard(d: int) -> dict:
    return {
        "type": d & 63,
        "red": bool(d & F_RED),
        "tsumogiri": bool(d & F_TSUMOGIRI),
        "riichi": bool(d & F_RIICHI),
        "called": bool(d & F_CALLED),
    }
