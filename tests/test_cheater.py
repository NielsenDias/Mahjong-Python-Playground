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
    # forced deal-ins after its own riichi count too: it may not riichi into a trap
    from mahjong_playground.train.cheater import CheatTeacher

    spies = []
    for g in range(16):
        c = _Spy.wrap(CheatTeacher(1.0, seed=g))
        spies.append(type(c))
        play_game([c, HeuristicAgent(), HeuristicAgent(), HeuristicAgent()], seed=g)
    assert sum(s.free_deal_ins + s.forced for s in spies) == 0


def _riichi_state(next_draw: str):
    # the dealer draws 7s and can riichi (wait 8s after throwing 5s, or 6s/8s after 9s);
    # seat 1 waits on 3p / 6p; the dealer's next own draw is ``next_draw``
    st = GameState()
    st.new_round(wall=make_wall(["123m456m789m11z9s5s", "234m567m345s45p88s"],
                                draws="7s" + "2z3z4z" + next_draw))  # fmt: skip
    return st


def test_locked_deal_in_reads_the_forced_draws():
    from mahjong_playground.train.cheater import locked_deal_in

    S = lambda n: 18 + n - 1  # noqa: E731
    assert locked_deal_in(_riichi_state("3p"), 0, S(5))  # draws 3p, must throw it
    assert not locked_deal_in(_riichi_state("8s"), 0, S(5))  # wins on 8s first
    assert locked_deal_in(_riichi_state("1z"), 0, S(5))  # no win in sight: stays dama


def test_locked_deal_in_sees_an_opponent_draw_into_the_wait():
    # seat 1 is one draw from tenpai: it draws 5p, throws 1z and waits on 3p / 6p, the
    # tile the riichi dealer must throw before its 8s tsumo
    from mahjong_playground.train.cheater import locked_deal_in

    st = GameState()
    st.new_round(wall=make_wall(["123m456m789m11z9s5s", "234m567m345s4p88s1z"],
                                draws="7s" + "5p2z3z" + "3p" + "4z6z7z" + "8s"))  # fmt: skip
    assert locked_deal_in(st, 0, 18 + 4)


def test_cheater_skips_a_riichi_that_traps_it():
    import numpy as np

    from mahjong_playground.actions import RIICHI
    from mahjong_playground.train.cheater import CheatTeacher

    t = CheatTeacher(1.0)
    probs = np.full(81, 0.01, np.float32)
    probs[RIICHI] = 0.9
    for draw, riichi in (("3p", False), ("8s", True)):
        st = _riichi_state(draw)
        mask = st.legal_actions(0)
        assert mask >> RIICHI & 1
        assert (t._cheat(st, 0, mask, probs, RIICHI) == RIICHI) == riichi, draw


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


def test_fabricate_cheater_dataset(tmp_path):
    import numpy as np

    from mahjong_playground import native
    from mahjong_playground.encode import obs_size
    from mahjong_playground.train.bc import Replayer
    from mahjong_playground.train.teacher import fabricate

    if not native.available():
        pytest.skip("needs the C++ core")
    out = tmp_path / "cheat.npz"
    fabricate("cheater", 4, str(out), seed=0, workers=1)
    with np.load(out) as z:
        d = {k: z[k] for k in z.files}
    assert bool(d["oracle"])
    for g in range(4):
        seat = g % 4  # the cheater's seat rotates with the game
        assert set(d["learn"][d["game"] == g].tolist()) == {1 << seat}
    rep = Replayer(d)
    assert rep.size == obs_size(True)
    X = np.zeros((4000, rep.size), np.float32)
    M = np.zeros((4000, 81), bool)
    A = np.zeros(4000, np.int64)
    V = np.zeros(4000, np.float32)
    n = rep.round(0, X, M, A, V, 0)
    assert n > 0 and X[:n, 49 * 34 : 62 * 34].any()  # oracle planes filled


def test_honest_wins_are_not_cheats(tmp_path):
    # a win the honest network would skip is taken, but that uses no hidden information
    from test_numpy_net import _pass_loving

    from mahjong_playground.observation import Observation
    from mahjong_playground.train.cheater import CheatTeacher
    from mahjong_playground.train.numpy_net import NumpyPolicy

    st = GameState()
    st.new_round(wall=make_wall(["234m567m345s45p88s"], draws="6p"))  # the dealer can tsumo
    c = CheatTeacher(0.0, seed=0, net=NumpyPolicy.load(_pass_loving(tmp_path / "p.npz")))
    c.reset(0)
    mask = st.legal_actions(0)
    assert mask >> 77 & 1
    assert c.act(Observation(st, 0), mask) == 77
    assert c.last_info["cheated"] is False
