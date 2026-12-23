"""Elo World results for the GUI's Results tab.

Reads a tournament folder's ``games.jsonl`` cache (only games played under the current
rules) and answers two questions with the same code as ``mahjong-eloworld``:

- ``global``: ratings and stats from the whole field, rows filtered to the picked bots;
- ``h2h``: everything re-computed from the games whose four seats are all picked bots.

The website has no games cache (1.85 GB): ``SnapshotStore`` serves the global view from a
small JSON snapshot (``write_snapshot``, committed as ``site/data/eloworld.json``) and
answers head-to-head with a pointer to the app (#129).
"""

import datetime
import json
import os

from ..arena.games import Games
from ..arena.match import rules_key
from ..arena.report import summarize
from ..config import DEFAULT_RULES, RuleConfig

MODES = ("global", "h2h")
H2H_WEB = ("Head-to-head needs the full game data: download the app from GitHub to re-rate "
           "any group of bots.")  # fmt: skip


def _global_view(full: dict, bots: list[str], path: str) -> dict:
    """Rows and grid of the picked bots, from a whole-field summary."""
    known = {r["bot"] for r in full["leaderboard"]}
    unknown = [b for b in bots if b not in known]
    if unknown:
        raise ValueError(f"no results for {', '.join(unknown)}")
    picked = set(bots)
    rows = [r for r in full["leaderboard"] if r["bot"] in picked]
    order = [r["bot"] for r in rows]
    m = full["matrix"]
    idx = [m["bots"].index(b) for b in order]
    matrix = {"bots": order}
    for k in ("share", "points", "games"):
        matrix[k] = [[m[k][i][j] for j in idx] for i in idx]
    return {"mode": "global", "bots": order, "rows": rows, "matrix": matrix,
            "games": full["games"], "dir": path}  # fmt: skip


class ResultsStore:
    def __init__(self, path: str, rules: RuleConfig = DEFAULT_RULES, bootstrap: int = 100,
                 h2h_bootstrap: int = 50) -> None:  # fmt: skip
        self.path = path
        self.file = os.path.join(path, "games.jsonl")
        self.suffix = "#" + rules_key(rules)
        self.bootstrap = bootstrap
        self.h2h_bootstrap = h2h_bootstrap
        self._stamp: tuple | None = None
        self._games: Games | None = None
        self._global: dict | None = None

    def _load(self) -> None:
        try:
            st = os.stat(self.file)
        except OSError:
            self._stamp, self._games, self._global = None, None, None
            return
        stamp = (st.st_mtime_ns, st.st_size)
        if stamp == self._stamp:
            return
        # compact table (#126); torn lines are skipped (a tournament may still be writing)
        self._games = Games.from_jsonl(self.file, suffix=self.suffix)
        self._global = None
        self._stamp = stamp

    def _global_summary(self) -> dict:
        self._load()
        if self._games is None:  # the cache vanished after available() was checked
            raise ValueError("no Elo World results")
        if self._global is None:
            bots = sorted(self._games.names)
            self._global = summarize(self._games, bots, bootstrap=self.bootstrap)
        return self._global

    def available(self) -> bool:
        self._load()
        return bool(self._games is not None and len(self._games))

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
        if mode == "global":
            return _global_view(full, bots, self.path)
        _global_view(full, bots, self.path)  # same unknown-bot check
        s = summarize(self._games.only(set(bots)), list(bots), bootstrap=self.h2h_bootstrap)
        return {"mode": mode, "bots": [r["bot"] for r in s["leaderboard"]],
                "rows": s["leaderboard"], "matrix": s["matrix"], "games": s["games"],
                "dir": self.path}  # fmt: skip


def write_snapshot(src_dir: str, out: str, exclude: list[str] = ()) -> dict:
    """The whole-field results of a tournament folder as a small JSON file: its
    ``summary.json`` when there is one, else summarised from ``games.jsonl``. Bots in
    ``exclude`` (private networks) are left out of the leaderboard and the grid."""
    path = os.path.join(src_dir, "summary.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            full = json.load(f)
    else:
        full = ResultsStore(src_dir)._global_summary()
    m = full["matrix"]
    keep = [i for i, b in enumerate(m["bots"]) if b not in exclude]
    matrix = {"bots": [m["bots"][i] for i in keep]}
    for k in ("share", "points", "games"):
        matrix[k] = [[m[k][i][j] for j in keep] for i in keep]
    board = [r for r in full["leaderboard"] if r["bot"] not in exclude]
    snap = {"leaderboard": board, "matrix": matrix,
            "games": full["games"], "rules": rules_key(DEFAULT_RULES),
            "created": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")}  # fmt: skip
    with open(out, "w", encoding="utf-8") as f:
        json.dump(snap, f, separators=(",", ":"))
    return snap


class SnapshotStore:
    """``ResultsStore``'s interface over a snapshot file: global view only."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._full: dict | None = None
        try:
            with open(path, encoding="utf-8") as f:
                self._full = json.load(f)
        except (OSError, ValueError):
            self._full = None

    def available(self) -> bool:
        return bool(self._full and self._full.get("leaderboard"))

    def bots(self) -> list[str]:
        return [r["bot"] for r in self._full["leaderboard"]] if self.available() else []

    def ratings(self) -> dict[str, int]:
        if not self.available():
            return {}
        return {r["bot"]: r["elo"] for r in self._full["leaderboard"]}

    def view(self, bots: list[str], mode: str) -> dict:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        if mode == "h2h":
            raise ValueError(H2H_WEB)
        if not self.available():
            raise ValueError("no Elo World results")
        return _global_view(self._full, bots, self.path)
