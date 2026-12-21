"""Elo World results for the GUI's Results tab.

Reads a tournament folder's ``games.jsonl`` cache (only games played under the current
rules) and answers two questions with the same code as ``mahjong-eloworld``:

- ``global``: ratings and stats from the whole field, rows filtered to the picked bots;
- ``h2h``: everything re-computed from the games whose four seats are all picked bots.
"""

import json
import os

from ..arena.match import rules_key
from ..arena.report import summarize
from ..config import DEFAULT_RULES, RuleConfig

MODES = ("global", "h2h")


class ResultsStore:
    def __init__(self, path: str, rules: RuleConfig = DEFAULT_RULES, bootstrap: int = 100,
                 h2h_bootstrap: int = 50) -> None:  # fmt: skip
        self.path = path
        self.file = os.path.join(path, "games.jsonl")
        self.suffix = "#" + rules_key(rules)
        self.bootstrap = bootstrap
        self.h2h_bootstrap = h2h_bootstrap
        self._stamp: tuple | None = None
        self._records: list[dict] = []
        self._global: dict | None = None

    def _load(self) -> None:
        try:
            st = os.stat(self.file)
        except OSError:
            self._stamp, self._records, self._global = None, [], None
            return
        stamp = (st.st_mtime_ns, st.st_size)
        if stamp == self._stamp:
            return
        recs: dict[str, dict] = {}
        with open(self.file) as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # blank or torn line (a tournament may still be writing)
                k = rec.get("key", "")
                if k.endswith(self.suffix):
                    recs[k] = rec
        self._records = list(recs.values())
        self._global = None
        self._stamp = stamp

    def _global_summary(self) -> dict:
        self._load()
        if self._global is None:
            bots = sorted({b for r in self._records for b in r["seats"]})
            self._global = summarize(self._records, bots, bootstrap=self.bootstrap)
        return self._global

    def available(self) -> bool:
        self._load()
        return bool(self._records)

    def bots(self) -> list[str]:
        """Every bot in the current-rules games, best global Elo first."""
        if not self.available():
            return []
        return [r["bot"] for r in self._global_summary()["leaderboard"]]

    def ratings(self) -> dict[str, int]:
        """Global Elo of every bot in the current-rules games (empty without results)."""
        if not self.available():
            return {}
        return {r["bot"]: r["elo"] for r in self._global_summary()["leaderboard"]}

    def view(self, bots: list[str], mode: str) -> dict:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        full = self._global_summary()
        known = {r["bot"] for r in full["leaderboard"]}
        unknown = [b for b in bots if b not in known]
        if unknown:
            raise ValueError(f"no results for {', '.join(unknown)}")
        picked = set(bots)
        if mode == "global":
            rows = [r for r in full["leaderboard"] if r["bot"] in picked]
            order = [r["bot"] for r in rows]
            m = full["matrix"]
            idx = [m["bots"].index(b) for b in order]
            matrix = {"bots": order}
            for k in ("share", "points", "games"):
                matrix[k] = [[m[k][i][j] for j in idx] for i in idx]
            games = full["games"]
        else:
            recs = [r for r in self._records if picked.issuperset(r["seats"])]
            s = summarize(recs, list(bots), bootstrap=self.h2h_bootstrap)
            rows, matrix, games = s["leaderboard"], s["matrix"], s["games"]
        return {"mode": mode, "bots": [r["bot"] for r in rows], "rows": rows,
                "matrix": matrix, "games": games, "dir": self.path}  # fmt: skip
