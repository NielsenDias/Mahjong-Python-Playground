"""tenhou.net/6 export (#71): the inverse of the importer."""

import json
from pathlib import Path

import pytest

from mahjong_playground.agents import HeuristicAgent, RandomAgent
from mahjong_playground.config import DEFAULT_RULES, RuleConfig
from mahjong_playground.exporters import export_tenhou6
from mahjong_playground.importers import import_tenhou6
from mahjong_playground.log import GameLog
from mahjong_playground.runner import play_game

DATA = Path(__file__).parent / "data" / "tenhou6"
RECORDS = sorted(DATA.glob("*.json"))


def effective_actions(log):
    """Own-turn actions plus calls and wins that took effect (tenhou.net/6 does not record
    a call that lost priority to another player's call)."""
    from mahjong_playground.engine import CALL

    g = log.new_game()
    out = []
    for x in log.actions:
        p, a = x >> 7, x & 127
        st = g.state
        in_call = st.phase == CALL
        melds = [len(m) for m in st.melds]
        r = g.step(p, a)
        if not in_call or r is not None or [len(m) for m in g.state.melds] != melds:
            out.append(x if not in_call else (len(out), "call-resolved", r is not None))
    return out


def round_deltas(log):
    g = log.new_game()
    for x in log.actions:
        g.step(x >> 7, x & 127)
    return [list(r.deltas) for *_, r in g.history], g


@pytest.mark.parametrize("path", RECORDS, ids=[p.stem for p in RECORDS])
def test_roundtrip_fixtures(path):
    first = import_tenhou6(json.loads(path.read_text(encoding="utf-8"))).log
    rec = export_tenhou6(first)
    json.dumps(rec, ensure_ascii=False)
    again = import_tenhou6(rec)
    assert again.log.actions == first.actions
    assert round_deltas(again.log)[0] == round_deltas(first)[0]


@pytest.mark.parametrize("seed", range(9))
def test_roundtrip_played_games(seed):
    if seed < 8:
        agents = [HeuristicAgent() for _ in range(4)]
    else:  # random play: lots of calls and kans
        agents = [RandomAgent(seed * 4 + i) for i in range(4)]
    g, log = play_game(agents, DEFAULT_RULES, seed)
    rec = export_tenhou6(log)
    assert len(rec["log"]) == len(g.history)
    res = import_tenhou6(rec)
    assert not res.warnings
    assert effective_actions(res.log) == effective_actions(log)
    if seed < 8:  # heuristics never lose a call to priority: the logs match exactly
        assert res.log.actions == log.actions
    deltas, g2 = round_deltas(res.log)
    assert deltas == [list(r.deltas) for *_, r in g.history]
    assert g2.scores == g.scores and g2.final_points == g.final_points
    assert res.names == log.agents


def test_tonpuusen_and_names_round_trip():
    rules = RuleConfig(game_length="tonpuusen", aka=False)
    _g, log = play_game([HeuristicAgent() for _ in range(4)], rules, 3)
    log.agents = ["a", "b", "c", "d"]
    rec = export_tenhou6(log)
    assert rec["name"] == ["a", "b", "c", "d"]
    res = import_tenhou6(rec)
    assert res.log.rules.game_length == "tonpuusen" and res.log.rules.aka is False


def test_unfinished_game_exports_completed_rounds():
    g, log = play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, 4)
    g2 = log.new_game()
    end2 = None
    for i, x in enumerate(log.actions):
        g2.step(x >> 7, x & 127)
        if len(g2.history) == 2:
            end2 = i + 1
            break
    cut = end2 + 7  # a few actions into round 3
    part = GameLog(seed=log.seed, rules=log.rules, actions=log.actions[:cut], agents=log.agents)
    rec = export_tenhou6(part)
    assert len(rec["log"]) == 2
    assert import_tenhou6(rec).log.actions == log.actions[:end2]
