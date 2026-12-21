"""Compact, column-wise game results for ratings and reports (#126).

A tournament cache can hold hundreds of thousands of games; as Python dicts with per-seat
stat dicts that is ~2 KB a game. :class:`Games` keeps the same information in numpy
columns (~100 bytes a game) and is what :mod:`.rating` and :mod:`.report` compute from.
Lists of record dicts are still accepted everywhere and converted on the way in.
"""

import json
from collections.abc import Iterable

import numpy as np

STAT_KEYS = ("rounds", "wins", "tsumo", "deal_ins", "riichi", "called_rounds", "win_points")


class Games:
    """``seat[g, p]``: index into ``names`` of the bot in seat p of game g;
    ``place[g, p]``: its finishing place (0 = first); ``points[g, p]``: final points;
    ``stats[g, p, k]``: :data:`STAT_KEYS` counters."""

    __slots__ = ("names", "seat", "place", "points", "stats")

    def __init__(self, names, seat, place, points, stats) -> None:
        self.names = list(names)
        self.seat = seat
        self.place = place
        self.points = points
        self.stats = stats

    def __len__(self) -> int:
        return len(self.seat)

    @property
    def nbytes(self) -> int:
        return self.seat.nbytes + self.place.nbytes + self.points.nbytes + self.stats.nbytes

    @classmethod
    def from_records(cls, records: Iterable[dict]) -> "Games":
        b = _Builder()
        for rec in records:
            b.add(rec)
        return b.build()

    @classmethod
    def from_jsonl(cls, path: str, suffix: str | None = None,
                   keys: set[str] | None = None) -> "Games":  # fmt: skip
        """Stream a cache file: first copy of each key wins, torn lines are skipped;
        ``suffix`` keeps only keys ending with it (a rules key), ``keys`` only those."""
        b = _Builder()
        seen: set[str] = set()
        with open(path) as f:
            for line in f:
                i = line.rfind('"key": "')
                if i < 0:
                    continue
                k = line[i + 8 : line.find('"', i + 8)]
                if (
                    k in seen
                    or (suffix and not k.endswith(suffix))
                    or (keys is not None and k not in keys)
                ):
                    continue  # fmt: skip
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # torn line from an interrupted run
                seen.add(k)
                b.add(rec)
        return b.build()

    def subset(self, rows: np.ndarray) -> "Games":
        return Games(self.names, self.seat[rows], self.place[rows], self.points[rows],
                     self.stats[rows])  # fmt: skip

    def only(self, bots: set[str]) -> "Games":
        """Games whose four seats are all in ``bots``."""
        ok = np.array([n in bots for n in self.names], bool)
        if not len(self):
            return self
        return self.subset(ok[self.seat].all(1))

    def index(self, bots: list[str]) -> np.ndarray:
        """``seat`` re-indexed into ``bots`` (-1 for bots not in the list)."""
        pos = {b: i for i, b in enumerate(bots)}
        lut = np.array([pos.get(n, -1) for n in self.names] or [-1], np.int64)
        return lut[self.seat] if len(self) else np.zeros((0, 4), np.int64)


class _Builder:
    def __init__(self) -> None:
        self.ids: dict[str, int] = {}
        self.seat: list[list[int]] = []
        self.place: list[list[int]] = []
        self.points: list[list[float]] = []
        self.stats: list[list[list[int]]] = []

    def add(self, rec: dict) -> None:
        ids = self.ids
        self.seat.append([ids.setdefault(n, len(ids)) for n in rec["seats"]])
        place = [0] * 4
        for r, p in enumerate(rec["ranking"]):
            place[p] = r
        self.place.append(place)
        self.points.append(rec["points"])
        self.stats.append([[st.get(k, 0) for k in STAT_KEYS] for st in rec["stats"]])

    def build(self) -> Games:
        n = len(self.seat)
        return Games(
            list(self.ids),
            np.array(self.seat, np.int16).reshape(n, 4),
            np.array(self.place, np.int8).reshape(n, 4),
            np.array(self.points, np.float64).reshape(n, 4),
            np.array(self.stats, np.int32).reshape(n, 4, len(STAT_KEYS)),
        )


def as_games(records) -> Games:
    return records if isinstance(records, Games) else Games.from_records(records)
