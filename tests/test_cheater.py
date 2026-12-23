"""Cheating teacher and cheater networks (2026-12-23 cheating-networks design, #92)."""

import pytest

from mahjong_playground.actions import DISCARD
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.engine import GameState
from mahjong_playground.runner import Table, play_game
from mahjong_playground.testing import make_wall

P = lambda n: 9 + n - 1  # noqa: E731


def _tenpai_state():
    # seat 1 waits on 3p / 6p; the dealer (seat 0) holds 3p and 9s and discards next
    st = GameState()
    st.new_round(wall=make_wall(["3p9s1234m5678m11z", "234m567m345s45p88s"]))
    return st


def test_deals_in_leaves_state_untouched():
    from mahjong_playground.train.cheater import deals_in

    st = _tenpai_state()
    before = ([c[:] for c in st.counts], st.phase, st.live_pos, st.turn)
    assert deals_in(st, 0, DISCARD + P(3))
    assert not deals_in(st, 0, DISCARD + 18 + 8)  # 9s
    assert ([c[:] for c in st.counts], st.phase, st.live_pos, st.turn) == before


class _Spy:
    """Counts the deal-ins of a seat that were not forced by its own riichi."""

    @staticmethod
    def wrap(agent):
        base = type(agent)

        class Spy(base):
            free_deal_ins = 0
            forced = 0

            def observe(self, obs, event):
                r = event[2]
                if event[0] == "round_end" and r.kind == "ron" and r.loser == self.seat:
                    if obs._s.riichi[self.seat]:
                        Spy.forced += 1
                    else:
                        Spy.free_deal_ins += 1
                super().observe(obs, event)

        agent.__class__ = Spy
        return agent


def test_full_cheater_never_deals_in():
    from mahjong_playground.train.cheater import CheatTeacher

    spies = []
    for g in range(12):
        c = _Spy.wrap(CheatTeacher(1.0, seed=g))
        spies.append(type(c))
        play_game([c, HeuristicAgent(), HeuristicAgent(), HeuristicAgent()], seed=g)
    assert sum(s.free_deal_ins for s in spies) == 0


def test_rate_zero_plays_the_houou_network():
    from mahjong_playground.train.cheater import CheatTeacher
    from mahjong_playground.train.numpy_net import NumpyPolicyAgent

    for g in range(2):
        _, a = play_game([CheatTeacher(0.0, g), HeuristicAgent(), HeuristicAgent(),
                          HeuristicAgent()], seed=g)  # fmt: skip
        _, b = play_game([NumpyPolicyAgent(), HeuristicAgent(), HeuristicAgent(),
                          HeuristicAgent()], seed=g)  # fmt: skip
        assert a.actions == b.actions


def test_cheater_is_deterministic():
    from mahjong_playground.train.cheater import CheatTeacher

    logs = [play_game([CheatTeacher(0.25, 3), HeuristicAgent(), HeuristicAgent(),
                       HeuristicAgent()], seed=5)[1].actions for _ in range(2)]  # fmt: skip
    assert logs[0] == logs[1]


def test_cheater_records_what_it_changed():
    from mahjong_playground.train.cheater import CheatTeacher

    c = CheatTeacher(1.0, seed=1)
    t = Table([c, HeuristicAgent(), HeuristicAgent(), HeuristicAgent()], seed=1)
    flags = []
    while t.step():
        if c.last_info is not None:
            flags.append(c.last_info.get("cheated"))
            c.last_info = None
    assert any(flags) and not all(flags)


@pytest.mark.slow
def test_cheater_beats_the_houou_network():
    from mahjong_playground.train.cheater import CheatTeacher
    from mahjong_playground.train.numpy_net import NumpyPolicyAgent

    places = []
    for g in range(40):
        seat = g % 4
        agents = [NumpyPolicyAgent() for _ in range(4)]
        agents[seat] = CheatTeacher(1.0, g)
        game, _ = play_game(agents, seed=g // 4)
        order = sorted(range(4), key=lambda p: -game.state.scores[p])
        places.append(order.index(seat) + 1)
    assert sum(places) / len(places) < 2.3


def test_cheat_bots_registered():
    from mahjong_playground.arena import BOTS

    assert BOTS["cheat-houou"].tier == 5 and BOTS["cheat-houou-sometimes"].tier == 5
