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


# --- Mortal's Q-values as decision info (#83) ---------------------------------------------

from mahjong_playground.actions import SELF_KAN  # noqa: E402
from mahjong_playground.mjai import mortal_action  # noqa: E402


@pytest.mark.parametrize(
    "idx,mask,in_call,want",
    [
        (5, 0, False, 5),  # discard 6m
        (34, 0, False, 34),  # red 5m
        (37, 0, False, 37),  # riichi
        (39, 0, True, 39),  # chi, called tile in the middle
        (41, 0, True, 41),  # pon
        (42, 0, True, 42),  # daiminkan
        (42, 1 << (SELF_KAN + 9), False, SELF_KAN + 9),  # the one legal self-kan (1p)
        (42, 1 << (SELF_KAN + 9) | 1 << (SELF_KAN + 10), False, None),  # ambiguous
        (43, 0, True, 78),  # ron
        (43, 0, False, 77),  # tsumo
        (44, 0, False, 79),  # kyuushu
        (45, 0, True, 80),  # pass
        (46, 0, True, None),
    ],
)
def test_mortal_action_mapping(idx, mask, in_call, want):
    assert mortal_action(idx, mask, in_call) == want


def test_mjai_agent_reports_q_values():
    class MetaBackend(PeekBackend):
        def react(self, event):
            r = super().react(event)
            if r is not None:
                r = dict(r, meta={"q_values": [0.1, 0.9], "mask_bits": (1 << 3) | (1 << 7)})
            return r

    b = MetaBackend()
    ag = MjaiAgent(b, "meta")
    b.agent = ag
    infos = []
    orig = ag.act

    def act(obs, mask):
        a = orig(obs, mask)
        infos.append(ag.last_info)
        return a

    ag.act = act
    play_game([ag, HeuristicAgent(), HeuristicAgent(), HeuristicAgent()], TONPUU, 1)
    got = [i for i in infos if i]
    assert got and all(i == {"q": [(3, 0.1), (7, 0.9)]} for i in got)


def test_mjai_agent_without_meta_has_no_info():
    ag = _mjai_agent()
    infos = []
    orig = ag.act
    ag.act = lambda obs, mask: (orig(obs, mask), infos.append(ag.last_info))[0]
    play_game([ag, HeuristicAgent(), HeuristicAgent(), HeuristicAgent()], TONPUU, 2)
    assert infos and all(i is None for i in infos)


def test_mjai_known_mask_counts_draws():
    _g, log = play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, 0)
    res = import_mjai(export_log(log), DEFAULT_RULES)
    assert len(res.known) == len(res.log.rounds)
    assert all(all(k[:52]) and k[126] for k in res.known)


@pytest.mark.parametrize("seat", range(4))
def test_shadow_follows_a_triple_ron_abort(seat):
    # three rons on one discard abort the hand (sanchahou): the result names no winners,
    # but the shadow must still hear the three rons to end the hand too
    from test_engine import _ron_wall

    from mahjong_playground.actions import RON
    from mahjong_playground.config import RuleConfig
    from mahjong_playground.engine import GameState

    rules = RuleConfig(multiple_ron="double")
    g = GameState(rules)
    g.new_round(wall=_ron_wall(3))
    ag = _mjai_agent()
    ag.reset(seat, rules)
    ag.observe(Observation(g, seat), ("round_start", -1, None))
    g.step(0, 27)
    ag.observe(Observation(g, seat), ("action", 0, 27))
    for p in (1, 2, 3):
        g.step(p, RON)
    assert g.result.kind == "sanchahou"
    ag.observe(Observation(g, seat), ("round_end", -1, g.result))
    assert ag.writer.st.phase == ROUND_END
