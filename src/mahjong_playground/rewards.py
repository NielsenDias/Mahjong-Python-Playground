"""Reward options for learning environments (#50).

Rewards are produced per seat when a round ends (``round_delta``) and when the game
ends (``final_points`` and ``placement``). Every term is optional; combine them freely.

- ``round_delta``: weight per 1000 points of score change in each round (dense-ish
  shaping; includes riichi sticks and honba).
- ``final_points``: weight on the final game points (score after uma and oka, in
  thousands, as in ``Game.final_points``).
- ``placement``: reward per final rank (1st..4th). The default is Tenhou-style rank
  points scaled to zero mean: ``(0.9, 0.45, 0.0, -1.35)``.
"""

from dataclasses import dataclass

from .engine import RoundResult
from .game import Game

TENHOU_PLACEMENT = (0.9, 0.45, 0.0, -1.35)


@dataclass(frozen=True, slots=True)
class RewardConfig:
    round_delta: float = 0.0
    final_points: float = 0.0
    placement: tuple[float, float, float, float] | None = TENHOU_PLACEMENT

    def round_rewards(self, result: RoundResult) -> list[float]:
        w = self.round_delta / 1000.0
        return [d * w for d in result.deltas] if w else [0.0, 0.0, 0.0, 0.0]

    def game_rewards(self, game: Game) -> list[float]:
        out = [0.0, 0.0, 0.0, 0.0]
        if self.final_points:
            for p in range(4):
                out[p] += self.final_points * game.final_points[p]
        if self.placement is not None:
            for rank, p in enumerate(game.ranking):
                out[p] += self.placement[rank]
        return out

    def step_rewards(self, game: Game, result: RoundResult | None) -> list[float] | None:
        """Rewards caused by the step that returned ``result`` (None if no round ended)."""
        if result is None:
            return None
        r = self.round_rewards(result)
        if game.over:
            g = self.game_rewards(game)
            r = [a + b for a, b in zip(r, g, strict=True)]
        return r
