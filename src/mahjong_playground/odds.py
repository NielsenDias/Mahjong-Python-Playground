"""Win odds from a position, by Monte Carlo playout in the C++ core.

``odds(game, round_actions)`` plays the rest of the round (and, by default, the rest
of the game) many times with the native heuristic bot on every seat:

- ``reshuffle=True`` (the live indicator): every hand is known but the wall is not. The
  tiles nobody has seen yet are shuffled for each playout.
- ``reshuffle=False`` with ``eps > 0`` (the wall indicator): the real wall is kept, and
  each own-turn decision has an ``eps`` chance of discarding a random tile instead. This
  answers "who does this wall favour".

Returns per-seat probabilities: ``win`` / ``deal_in`` this round, ``first`` (finishing
the game 1st), ``avg_rank``, mean round ``delta``, and ``draw``.
"""

from __future__ import annotations

from . import native


def available() -> bool:
    return native.available()


def position(game, round_actions: list[int]) -> dict:
    """A self-contained copy of the position (safe to compute on after ``game`` moves on).

    ``game``: a :class:`~.game.Game` (Python). ``round_actions``: the packed actions
    (``seat << 7 | action``) played in the current round, in order."""
    return {"rules": game.rules, "wall": list(game.state.wall), "round_wind": game.round_wind,
            "dealer": game.kyoku, "scores": list(game.scores), "honba": game.honba,
            "sticks": game.sticks, "actions": list(round_actions)}  # fmt: skip


def compute(pos: dict, n: int = 256, seed: int = 0, reshuffle: bool = True, eps: float = 0.0,
            full_game: bool = True, threads: int = 4) -> dict:  # fmt: skip
    core = native._require()
    return core.odds(native.make_rules(pos["rules"]), pos["wall"], pos["round_wind"],
                     pos["dealer"], pos["scores"], pos["honba"], pos["sticks"], pos["actions"],
                     n, seed, reshuffle, eps, full_game, threads)  # fmt: skip


def odds(game, round_actions: list[int], **kw) -> dict:
    """Odds for a live :class:`~.game.Game`; see :func:`compute` for the options."""
    return compute(position(game, round_actions), **kw)
