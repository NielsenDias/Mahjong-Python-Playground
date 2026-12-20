"""Compact game logs and deterministic replay (#46).

A log is ``seed + rules + action sequence``: the engine is deterministic, so replaying
the actions on a fresh ``Game(rules, seed)`` recovers every state. Actions are packed as
``seat << 7 | action``.
"""

import dataclasses
import json
from collections.abc import Iterator
from dataclasses import dataclass, field

from .actions import action_name
from .config import RuleConfig
from .engine import ROUND_END
from .game import Game
from .tiles import tiles_to_string

LOG_VERSION = 2  # 2 adds ``rounds`` (scripted rounds of imported games); 1 still loads
WIND_NAMES = "ESWN"


def pack(seat: int, action: int) -> int:
    return seat << 7 | action


def unpack(x: int) -> tuple[int, int]:
    return x >> 7, x & 127


def rules_to_dict(rules: RuleConfig) -> dict:
    d = dataclasses.asdict(rules)
    d["uma"] = list(d["uma"])
    return d


def rules_from_dict(d: dict) -> RuleConfig:
    d = dict(d)
    if "uma" in d:
        d["uma"] = tuple(d["uma"])
    return RuleConfig(**d)


@dataclass
class GameLog:
    seed: int
    rules: RuleConfig = field(default_factory=RuleConfig)
    actions: list[int] = field(default_factory=list)
    first_wall: list[int] | None = None  # custom wall for the first round (scenarios)
    agents: list[str] = field(default_factory=list)
    rounds: list[dict] | None = None  # per-round setup (wall, dealer, ...): see Game
    source: dict | None = None  # where an imported game came from (format, reference)

    def record(self, seat: int, action: int) -> None:
        self.actions.append(seat << 7 | action)

    # --- serialization ---------------------------------------------------------------

    def to_dict(self) -> dict:
        d = {
            "version": LOG_VERSION,
            "seed": self.seed,
            "rules": rules_to_dict(self.rules),
            "agents": list(self.agents),
            "actions": list(self.actions),
        }
        if self.first_wall is not None:
            d["first_wall"] = list(self.first_wall)
        if self.rounds is not None:
            d["rounds"] = self.rounds
        if self.source is not None:
            d["source"] = self.source
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "GameLog":
        if d.get("version") not in (1, LOG_VERSION):
            raise ValueError(f"unsupported log version {d.get('version')!r}")
        return cls(
            seed=d["seed"],
            rules=rules_from_dict(d["rules"]),
            actions=list(d["actions"]),
            first_wall=d.get("first_wall"),
            agents=list(d.get("agents", [])),
            rounds=d.get("rounds"),
            source=d.get("source"),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))

    @classmethod
    def from_json(cls, s: str) -> "GameLog":
        return cls.from_dict(json.loads(s))

    def save(self, path: str) -> None:
        with open(path, "w") as f:
            f.write(self.to_json())

    @classmethod
    def load(cls, path: str) -> "GameLog":
        with open(path) as f:
            return cls.from_json(f.read())

    # --- replay ----------------------------------------------------------------------

    def new_game(self) -> Game:
        return Game(self.rules, self.seed, first_wall=self.first_wall, rounds=self.rounds)

    def iter_replay(self) -> Iterator[tuple[Game, int, int, object]]:
        """Yield ``(game, seat, action, round_result_or_None)`` after every action."""
        g = self.new_game()
        for x in self.actions:
            p, a = x >> 7, x & 127
            r = g.step(p, a)
            yield g, p, a, r

    def replay(self) -> Game:
        """Replay every action (validated) and return the final game."""
        g = self.new_game()
        for x in self.actions:
            g.step(x >> 7, x & 127)
        return g

    def to_readable(self) -> dict:
        """Human-readable export: per round, starting hands, actions and result."""
        g = self.new_game()
        rounds = []

        def start():
            st = g.state
            rounds.append({
                "round": f"{WIND_NAMES[g.round_wind]}{g.kyoku + 1}",
                "honba": g.honba,
                "sticks": g.sticks,
                "scores": list(g.scores),
                "dora_indicators": tiles_to_string(st.dora_indicators, st.rules.aka),
                "hands": [
                    tiles_to_string(st.wall[13 * p : 13 * p + 13], st.rules.aka)
                    for p in range(4)
                ],
                "actions": [],
            })  # fmt: skip

        start()
        for x in self.actions:
            p, a = x >> 7, x & 127
            rounds[-1]["actions"].append([p, action_name(a)])
            r = g.step(p, a)
            if r is not None:
                rounds[-1]["result"] = {
                    "kind": r.kind,
                    "winners": list(r.winners),
                    "loser": r.loser,
                    "deltas": list(r.deltas),
                    "hands": [dict(h) for h in r.hands],
                    "tenpai": list(r.tenpai),
                }
                if not g.over and g.state.phase != ROUND_END:
                    start()
        out = {"seed": self.seed, "agents": list(self.agents), "rules": rules_to_dict(self.rules),
               "rounds": rounds}  # fmt: skip
        if g.over:
            out["final"] = {
                "scores": list(g.scores),
                "ranking": list(g.ranking),
                "points": list(g.final_points),
            }
        return out
