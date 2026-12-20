"""Full game (hanchan / tonpuusen): rounds, dealer rotation, honba, end, ranking (#40)."""

from .config import DEFAULT_RULES, RuleConfig
from .engine import ABORTIVE_KINDS, ROUND_END, WIN_KINDS, GameState, RoundResult


class Game:
    """Runs consecutive rounds on one :class:`GameState`.

    Use ``to_act`` / ``legal_actions`` / ``step`` exactly like on ``GameState``; when a
    round ends, scores are carried over and the next round starts automatically.
    ``history`` holds every finished round's (round_wind, kyoku, honba, RoundResult).
    """

    __slots__ = ("rules", "state", "scores", "round_wind", "kyoku", "honba", "sticks",
                 "history", "over", "ranking", "final_points", "rounds")  # fmt: skip

    def __init__(
        self,
        rules: RuleConfig = DEFAULT_RULES,
        seed: int = 0,
        first_wall: list[int] | None = None,
        rounds: list[dict] | None = None,
    ) -> None:
        """``rounds`` scripts every round (imported games): a list of dicts with ``wall``,
        ``dealer``, ``round_wind``, ``honba``, ``sticks`` and ``scores``. Each round starts
        from its own setup instead of the rules' progression; the game ends after the last.
        """
        self.rules = rules
        self.rounds = rounds
        self.state = GameState(rules, seed)
        self.scores = [rules.start_points] * 4
        self.round_wind = 0
        self.kyoku = 0  # dealer seat
        self.honba = 0
        self.sticks = 0
        self.history: list[tuple[int, int, int, RoundResult]] = []
        self.over = False
        self.ranking: list[int] = []  # seats, first place first
        self.final_points: list[float] = []  # per seat, after uma/oka
        if rounds:
            self._load_scripted(0)
            first_wall = rounds[0]["wall"]
        self._start_round(first_wall)  # a custom first wall does not consume the RNG

    def _load_scripted(self, i: int) -> None:
        r = self.rounds[i]
        self.kyoku = r["dealer"]
        self.round_wind = r["round_wind"]
        self.honba = r["honba"]
        self.sticks = r["sticks"]
        self.scores = list(r["scores"])

    def _start_round(self, wall: list[int] | None = None) -> None:
        self.state.new_round(wall=wall, dealer=self.kyoku, round_wind=self.round_wind,
                             scores=self.scores, honba=self.honba, sticks=self.sticks)  # fmt: skip

    # --- delegation -------------------------------------------------------------------

    def to_act(self) -> list[int]:
        return [] if self.over else self.state.to_act()

    def legal_actions(self, p: int) -> int:
        return 0 if self.over else self.state.legal_actions(p)

    def step(self, p: int, action: int, validate: bool = True) -> RoundResult | None:
        """Apply an action. Returns the RoundResult when this action ended a round."""
        if self.over:
            raise ValueError("game is over")
        st = self.state
        st.step(p, action, validate)
        if st.phase != ROUND_END:
            return None
        result = st.result
        self._finish_round(result)
        return result

    # --- progression ----------------------------------------------------------------

    def _finish_round(self, r: RoundResult) -> None:
        st = self.state
        self.history.append((self.round_wind, self.kyoku, self.honba, r))
        self.scores = st.scores[:]
        self.sticks = st.sticks
        renchan = r.renchan
        if r.kind in WIN_KINDS:
            self.honba = self.honba + 1 if renchan else 0
        else:  # exhaustive or abortive draw
            self.honba += 1

        if self.rounds:
            i = len(self.history)
            if i < len(self.rounds):
                self._load_scripted(i)
                self._start_round(self.rounds[i]["wall"])
            else:
                self._finish_game()
            return

        last_wind = 1 if self.rules.game_length == "hanchan" else 0
        cur = (self.round_wind, self.kyoku)
        last = (last_wind, 3)
        top = max(self.scores)
        target = self.rules.return_points

        end = False
        if self.rules.bust_ends_game and min(self.scores) < 0:
            end = True
        elif cur >= last:
            # all-last or West extension
            leader = min(range(4), key=lambda q: (-self.scores[q], q))  # seat-order tiebreak
            if renchan:
                # the dealer may keep playing; ends only by agari-yame / tenpai-yame
                end = (
                    self.rules.agari_yame
                    and leader == self.kyoku
                    and top >= target
                    and r.kind not in ABORTIVE_KINDS
                )
            elif top >= target or cur >= (last_wind + 1, 3):
                end = True  # someone reached the target, or the extension round is over

        if end:
            self._finish_game()
            return
        if not renchan:
            self.kyoku += 1
            if self.kyoku == 4:
                self.kyoku = 0
                self.round_wind += 1
        self._start_round()

    def _finish_game(self) -> None:
        self.over = True
        # ties go to the seat closer to the first dealer (seat 0)
        order = sorted(range(4), key=lambda p: (-self.scores[p], p))
        self.scores[order[0]] += self.sticks * 1000
        self.sticks = 0
        self.ranking = order
        r = self.rules
        oka = 4 * (r.return_points - r.start_points) / 1000
        pts = [0.0] * 4
        for rank, p in enumerate(order):
            pts[p] = (self.scores[p] - r.return_points) / 1000 + r.uma[rank]
            if rank == 0:
                pts[p] += oka
        self.final_points = pts
