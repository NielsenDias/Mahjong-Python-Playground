"""Prototype game board (draw/discard only).

This is the original prototype, cleaned up. It will be replaced by the
performance-oriented engine in milestone M1 (see docs/architecture.md, #21).
Tile encoding: see :mod:`mahjong_playground.tiles`.
"""

import random

from mahjong.shanten import Shanten
from mahjong.tile import TilesConverter

from .tiles import NUM_TILES

_shanten = Shanten()

DEAD_WALL_SIZE = 14
HAND_SIZE = 13
NUM_PLAYERS = 4


class GameBoard:
    def __init__(self, seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        self.wall: list[int] = []
        self.wall_pos = 0  # index of the next live-wall tile (avoids O(n) pop(0))
        self.dead_wall: dict[str, list[int]] = {}
        self.player_turn = 0
        self.last_discard_turn: int | None = None
        self.players: list[dict[str, list[int]]] = []
        self.current_possible_actions: list[str] = []
        self.round_over = False
        self.result: str | None = None

    def __str__(self) -> str:
        seats = ("East", "South", "West", "North")
        lines = [
            f"Wall({self.live_tiles_left}): {self.wall[self.wall_pos :]}",
            f"Dead Wall: {self.dead_wall}",
            f"Player Turn: {self.player_turn}",
        ]
        lines += [f"Player {s}: {p}" for s, p in zip(seats, self.players, strict=False)]
        return "\n".join(lines) + "\n"

    @property
    def live_tiles_left(self) -> int:
        return len(self.wall) - self.wall_pos

    def _draw(self) -> int:
        tile = self.wall[self.wall_pos]
        self.wall_pos += 1
        return tile

    def setup_board(self, seed: int | None = None, wall: list[int] | None = None) -> tuple:
        """Shuffle (or use the given ``wall``), build the dead wall and deal.

        ``wall`` must be a permutation of ``0..135``; tiles are taken from the
        front: 14 dead-wall tiles, then 13 per player (East first), then East's draw.
        """
        if wall is not None:
            if sorted(wall) != list(range(NUM_TILES)):
                raise ValueError("wall must be a permutation of 0..135")
            self.wall = list(wall)
        else:
            if seed is not None:
                self.rng.seed(seed)
            self.wall = list(range(NUM_TILES))
            self.rng.shuffle(self.wall)
        self.wall_pos = 0
        d = [self._draw() for _ in range(DEAD_WALL_SIZE)]
        self.dead_wall = {
            "dora_indicator": d[0:1],
            "kan_draw": d[1:5],
            "kan_dora": d[5:9],
            "ura_dora": d[9:14],
        }
        self.players = [
            {
                "closed": sorted(self._draw() for _ in range(HAND_SIZE)),
                "open": [],
                "discard": [],
                "drawn": [],
            }
            for _ in range(NUM_PLAYERS)
        ]
        self.player_turn = 0
        self.last_discard_turn = None
        self.round_over = False
        self.result = None
        self.players[0]["drawn"].append(self._draw())
        self.current_possible_actions = self.check_actions()
        return True, self.player_turn, self.current_possible_actions

    def check_actions(self) -> list[str]:
        """Actions available to the current player. Pure: never mutates state."""
        if self.round_over:
            return []
        p = self.players[self.player_turn]
        if not p["drawn"]:
            return []
        actions = ["discard"]
        hand34 = TilesConverter.to_34_array(p["closed"] + p["open"] + p["drawn"])
        sh = _shanten.calculate_shanten(hand34)
        if not p["open"] and sh == 0:
            actions.append("riichi")
        if sh == -1:
            actions.append("tsumo")
        # TODO(M2): kan; ron/pon/chi for the other players after a discard
        return actions

    def _end_turn(self) -> None:
        """Advance to the next player and draw, or end the round on an empty wall."""
        if self.live_tiles_left == 0:
            self.round_over = True
            self.result = "ryuukyoku"
        else:
            self.player_turn = (self.player_turn + 1) % NUM_PLAYERS
            self.players[self.player_turn]["drawn"].append(self._draw())
        self.current_possible_actions = self.check_actions()

    def update(self, response: str, tile_indexes: tuple | list = ()) -> tuple:
        """Apply ``response`` for the current player.

        Returns ``(ok, player_turn, possible_actions)``. For ``"discard"``,
        ``tile_indexes`` empty means tsumogiri (discard the drawn tile), otherwise
        ``[i]`` discards ``closed[i]`` and keeps the drawn tile.
        """
        fail = (False, self.player_turn, self.current_possible_actions)
        if response not in self.current_possible_actions:
            return fail

        p = self.players[self.player_turn]
        match response:
            case "discard":
                if len(tile_indexes) == 0:
                    p["discard"].append(p["drawn"].pop())
                elif len(tile_indexes) == 1:
                    idx = tile_indexes[0]
                    if type(idx) is not int or not 0 <= idx < len(p["closed"]):
                        return fail
                    p["discard"].append(p["closed"].pop(idx))
                    p["closed"].append(p["drawn"].pop())
                    p["closed"].sort()
                else:
                    return fail
                self.last_discard_turn = self.player_turn
                self._end_turn()
                return True, self.player_turn, self.current_possible_actions
            case _:
                # TODO(M2): riichi, tsumo, ron, kan, pon, chi
                return fail
