"""Tier 5 search bots (#89): placement model, the hand's action list, playouts."""

import pytest

from mahjong_playground import native
from mahjong_playground.arena.bots.search import EVBot, MonteCarlo, hands_left, placement_value
from mahjong_playground.config import RuleConfig
from mahjong_playground.rewards import TENHOU_PLACEMENT
from mahjong_playground.runner import Table

core = pytest.mark.skipif(not native.available(), reason="needs the C++ core")


def test_hands_left():
    hanchan, tonpuu = RuleConfig(), RuleConfig(game_length="tonpuusen")
    assert hands_left({"round_wind": 0, "dealer": 0}, hanchan) == 7
    assert hands_left({"round_wind": 1, "dealer": 3}, hanchan) == 0
    assert hands_left({"round_wind": 0, "dealer": 1}, tonpuu) == 2
    assert hands_left({"round_wind": 2, "dealer": 0}, hanchan) == 0  # West extension


def test_placement_value():
    # last hand: exact, ties to the lower seat
    assert placement_value([30000, 20000, 25000, 25000], 0, 0) == TENHOU_PLACEMENT[0]
    assert placement_value([25000, 30000, 20000, 25000], 3, 0) == TENHOU_PLACEMENT[2]
    assert placement_value([25000, 30000, 20000, 25000], 0, 0) == TENHOU_PLACEMENT[1]
    # hands to go: even scores are worth the average, a lead is worth less than 1st
    even = placement_value([25000] * 4, 2, 7)
    assert abs(even - sum(TENHOU_PLACEMENT) / 4) < 0.15  # sampled futures
    lead = placement_value([40000, 20000, 20000, 20000], 0, 4)
    assert sum(TENHOU_PLACEMENT) / 4 < lead < TENHOU_PLACEMENT[0]
    assert placement_value([40000, 20000, 20000, 20000], 0, 1) > lead  # fewer hands: safer


@core
@pytest.mark.parametrize("cls", [EVBot, MonteCarlo])
def test_search_bot_keeps_the_hands_actions(cls):
    """The bot's action list replays to the real position at every decision it makes,
    and it runs playouts on many of them."""
    bot = cls(seed=1)
    bot.n = 16
    checked = []
    act = bot.act

    def spy(obs, mask):
        a = act(obs, mask)
        if mask & (mask - 1):
            checked.append(bot._in_sync(obs))
        return a

    bot.act = spy
    from mahjong_playground.arena import make

    t = Table([bot, make("heuristic"), make("heuristic-plus", 2), make("heuristic")],
              RuleConfig(game_length="tonpuusen"), seed=5)  # fmt: skip
    t.play()
    assert checked and all(checked)
    assert bot.searched > 5


@core
def test_gui_shows_the_playout_values(monkeypatch):
    from mahjong_playground.web.server import Session

    monkeypatch.setattr(EVBot, "n", 8)
    s = Session()
    s.new({"seats": ["ev-bot", "heuristic", "heuristic", "heuristic"], "seed": 3})
    seen = None
    for _ in range(400):
        if s.round_end:
            s.continue_round(None)
        if not s.step_bot():
            break
        info = s.last[0] and s.last[0].get("info")
        if info and info.get("kind") == "search":
            seen = info
            break
    assert seen and seen["unit"] == "thousand points" and seen["n"] == 8
    assert len(seen["top"]) >= 2 and all("name" in c and "value" in c for c in seen["top"])
