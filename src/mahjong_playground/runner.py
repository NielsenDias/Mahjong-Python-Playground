"""Play full games with four agents (#42)."""

from .agents import Agent
from .config import DEFAULT_RULES, RuleConfig
from .engine import CALL
from .game import Game
from .log import GameLog
from .observation import Observation

_PASS = 80


def _wants_events(agent: Agent) -> bool:
    return type(agent).observe is not Agent.observe


class Table:
    """Four agents around one :class:`Game`.

    ``auto_forced``: when a player has exactly one legal action (e.g. a riichi hand
    that must discard its draw), play it without asking the agent. The action is still
    logged, so replays are identical either way.
    """

    def __init__(
        self,
        agents: list[Agent],
        rules: RuleConfig = DEFAULT_RULES,
        seed: int = 0,
        first_wall: list[int] | None = None,
        auto_forced: bool = True,
        tracker=None,
    ) -> None:
        if len(agents) != 4:
            raise ValueError("need 4 agents")
        self.agents = list(agents)
        self.rules = rules
        self.game = Game(rules, seed, first_wall=first_wall)
        self.log = GameLog(seed, rules, first_wall=first_wall, agents=[a.name for a in agents])
        self.obs = [Observation(self.game.state, p) for p in range(4)]
        self.auto_forced = auto_forced
        self.tracker = tracker  # optional stats.StatsTracker, fed every action
        self._listeners = [p for p in range(4) if _wants_events(self.agents[p])]
        self._window_choices: dict[int, int] = {}
        for p, a in enumerate(self.agents):
            a.reset(p, rules)
        self._emit(("round_start", -1, None))

    # --- events ---------------------------------------------------------------------

    def _emit(self, event: tuple) -> None:
        for p in self._listeners:
            self.agents[p].observe(self.obs[p], event)

    def _emit_window(self, executed: tuple[int, ...]) -> None:
        for q, a in self._window_choices.items():
            if q in executed:
                self._emit(("call", q, a))
            elif a != _PASS and q in self._listeners:
                self.agents[q].observe(self.obs[q], ("call_failed", q, a))
        self._window_choices = {}

    # --- play -----------------------------------------------------------------------

    def step(self) -> bool:
        """Ask every player whose decision is pending, apply. Returns False once over."""
        g = self.game
        if g.over:
            return False
        st = g.state
        for p in g.to_act():
            mask = g.legal_actions(p)
            if self.auto_forced and not mask & (mask - 1):
                a = mask.bit_length() - 1
            else:
                a = self.agents[p].act(self.obs[p], mask)
                if not mask >> a & 1:
                    raise ValueError(f"agent {self.agents[p].name} (seat {p}) chose illegal {a}")
            self.apply(p, a, st.phase == CALL)
        return not g.over

    def apply(self, p: int, a: int, in_call: bool) -> None:
        """Apply one decided action (also used by interactive front ends)."""
        g = self.game
        st = g.state
        self.log.actions.append(p << 7 | a)
        tr = self.tracker
        if tr is not None:
            tr.before(st, p, a)
        if not self._listeners:
            r = g.step(p, a, validate=False)
            if tr is not None:
                tr.after(st, p, r)
            return
        if in_call:
            self._window_choices[p] = a
            melds_before = [len(m) for m in st.melds]
            r = g.step(p, a, validate=False)
            if st.phase != CALL or r is not None:  # window resolved
                if r is not None:
                    executed = r.winners if r.kind == "ron" else ()
                else:
                    executed = tuple(q for q in range(4) if len(st.melds[q]) > melds_before[q])
                self._emit_window(executed)
        else:
            self._emit(("action", p, a))
            r = g.step(p, a, validate=False)
        if tr is not None:
            tr.after(st, p, r)
        if r is not None:
            self._emit(("round_end", -1, r))
            if not g.over:
                self._emit(("round_start", -1, None))

    def play(self) -> GameLog:
        """Play the game to the end and return its log."""
        while self.step():
            pass
        return self.log


def play_game(
    agents: list[Agent], rules: RuleConfig = DEFAULT_RULES, seed: int = 0
) -> tuple[Game, GameLog]:
    t = Table(agents, rules, seed)
    t.play()
    return t.game, t.log
