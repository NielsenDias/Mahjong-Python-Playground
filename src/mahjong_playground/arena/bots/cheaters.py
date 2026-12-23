"""Tier 5: cheaters that read hidden information (#92).

They see the other hands and the wall through the live game state, so they are not fair
players: they are here as ground truth for cheat flagging and to show how far cheating
goes. See :mod:`mahjong_playground.train.cheater`.
"""

from ..registry import register


@register("cheat-houou", 5, "CHEATER: the Houou network that sees every hand and the wall")
def _cheat_houou(seed: int = 0):
    from ...train.cheater import CheatTeacher

    return CheatTeacher(1.0, seed)


@register("cheat-houou-sometimes", 5, "CHEATER: the Houou network, peeking on a quarter of moves")
def _cheat_houou_sometimes(seed: int = 0):
    from ...train.cheater import CheatTeacher

    return CheatTeacher(0.25, seed)
