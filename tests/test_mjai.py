"""mjai export / bridge (#72)."""

import os

import pytest

from mahjong_playground.actions import PASS
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.config import DEFAULT_RULES, RuleConfig
from mahjong_playground.engine import ROUND_END
from mahjong_playground.importers.mjai import import_mjai
from mahjong_playground.mjai import MjaiAgent, action_to_reaction, export_log, visible
from mahjong_playground.observation import Observation
from mahjong_playground.runner import play_game

TONPUU = RuleConfig(game_length="tonpuusen")


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("rules", [DEFAULT_RULES, TONPUU], ids=["hanchan", "tonpuu"])
def test_export_round_trip(seed, rules):
    g, log = play_game([HeuristicAgent() for _ in range(4)], rules, seed)
    events = export_log(log)
    assert events[0]["type"] == "start_game" and events[-1]["type"] == "end_game"
    res = import_mjai(events, rules)
    assert not res.warnings
    assert res.final_scores == list(g.scores)
    strip = [x for x in log.actions if x & 127 != PASS]
    assert [x for x in res.log.actions if x & 127 != PASS] == strip


class PeekBackend:
    """Test backend: answers with the heuristic's choice, read off the agent's shadow."""

    def __init__(self):
        self.agent = None
        self.brain = HeuristicAgent()
        self.seen = []

    def start(self, seat):
        self.seat = seat
        self.brain.reset(seat, self.agent.rules)

    def react(self, event):
        self.seen.append(event)
        st = self.agent.writer.st
        if st is None or st.phase == ROUND_END or self.seat not in st.to_act():
            return None
        mask = st.legal_actions(self.seat)
        a = self.brain.act(Observation(st, self.seat), mask)
        return action_to_reaction(a, st, self.seat)


def _mjai_agent():
    b = PeekBackend()
    ag = MjaiAgent(b, "peek")
    b.agent = ag
    return ag


@pytest.mark.parametrize("seed", range(4))
def test_mjai_agents_replay_heuristic(seed):
    """Four mjai-bridged heuristics play exactly the game four heuristics play."""
    ref, ref_log = play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, seed)
    agents = [_mjai_agent() for _ in range(4)]
    g, log = play_game(agents, DEFAULT_RULES, seed)
    assert sum(a.fallbacks for a in agents) == 0
    assert log.actions == ref_log.actions and g.scores == ref.scores
    for p, a in enumerate(agents):  # nobody saw another player's tiles
        for e in a.backend.seen:
            if e["type"] == "tsumo" and e["actor"] != p:
                assert e["pai"] == "?"


def test_mixed_table_and_fallback():
    class Bad:
        def start(self, seat):
            pass

        def react(self, event):
            return {"type": "dahai", "pai": "C"} if event["type"] == "tsumo" else None

    bad = MjaiAgent(Bad(), "bad")
    g, _ = play_game([bad, _mjai_agent(), HeuristicAgent(), HeuristicAgent()], DEFAULT_RULES, 3)
    assert g.over and bad.fallbacks > 0


def test_visible_hides_hands():
    ev = {"type": "start_kyoku", "tehais": [["1m"] * 13] * 4}
    v = visible(ev, 2)
    assert v["tehais"][2] == ["1m"] * 13 and v["tehais"][0] == ["?"] * 13


MORTAL_W = os.environ.get("MORTAL_WEIGHTS")


@pytest.mark.skipif(not (MORTAL_W and os.environ.get("MORTAL_DIR")), reason="Mortal not set up")
def test_mortal_plays_a_game():
    from mahjong_playground.arena.registry import make

    bot = make(f"mortal:{MORTAL_W}")
    g, _ = play_game([bot] + [HeuristicAgent() for _ in range(3)], TONPUU, 5)
    assert g.over and bot.fallbacks == 0 and bot.decisions > 20
