"""Python <-> C++ parity (#58). Skipped unless the C++ core is installed (pip install ./cpp)."""

import random

import numpy as np
import pytest

from mahjong_playground import Game, RuleConfig, mask_to_list
from mahjong_playground.actions import DAIMINKAN, PON, RIICHI, RON, SELF_KAN, TSUMO
from mahjong_playground.encode import Encoder
from mahjong_playground.engine import ROUND_END
from mahjong_playground.env import VectorEnv
from mahjong_playground.hand import is_agari, shanten, suit_keys, waits
from mahjong_playground.rewards import RewardConfig
from mahjong_playground.rng import SplitMix64

native = pytest.importorskip("mahjong_playground.native")
if not native.available():
    pytest.skip("C++ core not installed", allow_module_level=True)
core = native._core

RULESETS = [
    RuleConfig(),
    RuleConfig(aka=False, kuitan=False, game_length="tonpuusen"),
    RuleConfig(multiple_ron="all", kokushi_chankan_ankan=True, nagashi_mangan=False),
    RuleConfig(
        multiple_ron="atamahane",
        abortive_draws=False,
        agari_yame=False,
        uma=(30, 10, -10, -30),
        kiriage_mangan=True,
    ),  # fmt: skip
]


def test_tables_and_rng():
    rng = random.Random(0)
    for _ in range(3000):
        c = [0] * 34
        n = rng.choice([13, 14])
        while sum(c) < n:
            t = rng.randrange(34)
            if c[t] < 4:
                c[t] += 1
        m = rng.choice([4, 3, 2])
        assert core.shanten(c, m) == shanten(c, None, m)
        if n == 13:
            assert core.waits(c, True) == waits(c, None, True)
            assert core.waits(c, False) == waits(c, None, False)
        else:
            assert core.is_agari(c, True) == is_agari(c, suit_keys(c), True)
    for seed in (0, 1, 42, 2**63 + 5):
        w = list(range(136))
        SplitMix64(seed).shuffle(w)
        assert core.shuffle_wall(seed) == w


def pick(rng, acts):
    """Random policy biased towards wins, kans, pon and riichi (exercises rare paths)."""
    for a in (TSUMO, RON):
        if a in acts and rng.random() < 0.9:
            return a
    special = [a for a in acts if a in (RIICHI, PON, DAIMINKAN) or SELF_KAN <= a < SELF_KAN + 34]
    if special and rng.random() < 0.5:
        return rng.choice(special)
    return rng.choice(acts)


def same_state(py, cc):
    assert cc.phase == py.phase and cc.turn == py.turn
    assert cc.scores == py.scores and cc.sticks == py.sticks
    assert cc.counts == py.counts
    assert cc.discards == py.discards
    assert cc.melds == [[tuple(m) for m in ms] for ms in py.melds]
    assert cc.drawn == py.drawn and cc.aka == py.aka
    assert cc.riichi == py.riichi and cc.ippatsu == py.ippatsu
    assert cc.tiles_left == py.tiles_left and cc.num_dora == py.num_dora


def same_result(r, d):
    assert d["kind"] == r.kind
    assert d["winners"] == r.winners and d["loser"] == r.loser
    assert d["win_tile"] == r.win_tile and d["deltas"] == r.deltas
    assert d["tenpai"] == r.tenpai and d["renchan"] == r.renchan
    assert d["hands"] == [dict(h) for h in r.hands]  # han, fu, yaku, full cost dict


def run_parity(seed, rules, encode_every=0):
    rng = random.Random(seed)
    py = Game(rules, seed)
    cc = native.NativeGame(rules, seed)
    enc = Encoder(oracle=True)
    buf_py = np.zeros(enc.size, np.float32)
    buf_cc = np.zeros(enc.size, np.float32)
    steps = 0
    while not py.over:
        assert cc.to_act() == py.to_act()
        for p in py.to_act():
            assert cc.legal_actions(p) == py.legal_actions(p), (seed, steps, p)
        same_state(py.state, cc.state)
        if encode_every and steps % encode_every == 0:
            for p in range(4):
                enc.encode(py.state, p, buf_py)
                cc.state.encode(p, buf_cc, True)
                assert np.array_equal(buf_py, buf_cc), (seed, steps, p)
        p = py.to_act()[0]
        a = pick(rng, mask_to_list(py.legal_actions(p)))
        r = py.step(p, a)
        d = cc.step(p, a)
        assert (r is None) == (d is None)
        if r is not None:
            same_result(r, d)
        steps += 1
    assert cc.over
    assert cc.scores == py.scores and cc.ranking == py.ranking
    assert np.allclose(cc.final_points, py.final_points, rtol=0, atol=0)
    return steps


@pytest.mark.parametrize("rules", RULESETS)
def test_game_parity(rules):
    for seed in range(4):
        run_parity(seed, rules, encode_every=5)


@pytest.mark.slow
@pytest.mark.parametrize("rules", RULESETS)
def test_game_parity_fuzz(rules):
    for seed in range(100, 160):
        run_parity(seed, rules, encode_every=17)


def test_first_wall_and_clone():
    from mahjong_playground.testing import make_wall

    wall = make_wall(["123m456p789s1122z"], draws="2z", seed=3)
    cc = native.NativeGame(RuleConfig(), 7, wall)
    py = Game(RuleConfig(), 7, first_wall=wall)
    assert cc.state.wall == py.state.wall
    assert cc.legal_actions(0) == py.legal_actions(0)
    st = cc.state.clone()
    p = st.to_act()[0]
    st.step(p, mask_to_list(st.legal_actions(p))[0])
    assert cc.state.counts == py.state.counts  # clone is independent
    with pytest.raises(ValueError):
        cc.step(1, 0)  # not seat 1's turn


@pytest.mark.parametrize(
    ("episode", "reward"),
    [
        ("round", RewardConfig(round_delta=1.0, placement=None)),
        ("game", RewardConfig(round_delta=0.1, final_points=0.5)),
    ],  # fmt: skip
)
def test_vector_env_parity(episode, reward):
    k = 6
    py = VectorEnv(k, reward=reward, seed=3, episode=episode)
    cc = native.NativeVectorEnv(k, reward=reward, seed=3, episode=episode)
    o1, m1, s1 = py.reset()
    o2, m2, s2 = cc.reset()
    rng = np.random.default_rng(0)
    for step in range(600):
        assert np.array_equal(m1, m2), step
        assert np.array_equal(s1, s2) and np.array_equal(o1, o2), step
        a = np.where(m1, rng.random(m1.shape), -1).argmax(axis=1)
        o1, m1, s1, r1, d1 = py.step(a)
        o2, m2, s2, r2, d2 = cc.step(a)
        assert np.array_equal(r1, r2) and np.array_equal(d1, d2), step
    assert py.episodes == cc.episodes
    assert episode == "game" or cc.episodes > 0
    with pytest.raises(ValueError):
        cc.step(np.full(k, 79))  # kyuushu: illegal almost everywhere


def test_round_end_phase_has_no_actions():
    cc = native.NativeGame(RuleConfig(), 1)
    rng = random.Random(1)
    while not cc.over:
        p = cc.to_act()[0]
        cc.step(p, pick(rng, mask_to_list(cc.legal_actions(p))))
    assert cc.to_act() == [] and cc.legal_actions(0) == 0
    assert cc.state.phase == ROUND_END


# --- review regressions: boundary safety ------------------------------------------------


def test_boundary_validation():
    with pytest.raises(ValueError):
        core.shanten([5] + [0] * 33, 4)
    with pytest.raises(ValueError):
        core.shanten([0] * 34, 5)
    with pytest.raises(ValueError):
        core.waits([0] * 33, True)
    g = native.NativeGame(RuleConfig(), 0)
    with pytest.raises(ValueError):
        g.legal_actions(4)
    with pytest.raises(ValueError):
        g.step(7, 0)
    st = g.state
    with pytest.raises(TypeError):
        st.encode(0, np.zeros(Encoder().size, np.float64))  # no silent temporary copy
    with pytest.raises(ValueError):
        st.encode(9, np.zeros(Encoder().size, np.float32))
    with pytest.raises(ValueError):
        core.GameState(native.make_rules(), 0).new_round(None, 4)


def test_vector_env_mask_is_read_only_and_actions_checked():
    v = native.NativeVectorEnv(1, seed=0)
    _o, mask, _s = v.reset()
    with pytest.raises(ValueError):
        mask[0, 0] = True
    illegal = int(np.flatnonzero(~mask[0])[0])
    with pytest.raises(ValueError):
        v.step(np.array([illegal]))
    with pytest.raises(ValueError):
        v.step(np.array([2**32 + int(np.flatnonzero(mask[0])[0])]))


def test_seed_normalization_matches_python():
    for seed in (-1, 2**64 + 3):
        assert native.NativeGame(RuleConfig(), seed).state.wall == Game(seed=seed).state.wall


def test_scorer_failure_leaves_state_consistent():
    """A raising scorer must not poison the win cache or strand a call window."""
    from mahjong_playground.testing import make_wall

    wall = make_wall(["123m456p789s1155z"], draws="5z", seed=1)  # dealer tsumo (haku)
    calls = {"n": 0}

    def boom(*args):
        calls["n"] += 1
        raise RuntimeError("scorer down")

    try:
        core.set_scorer(boom)
        g = native.NativeGame(RuleConfig(), 0, wall)
        with pytest.raises(RuntimeError):
            g.legal_actions(0)
    finally:
        core.set_scorer(native._score)
    assert calls["n"] > 0
    py = Game(RuleConfig(), 0, first_wall=wall)
    assert g.legal_actions(0) == py.legal_actions(0)  # cache not poisoned


def test_interpreter_exit_with_scorer_is_clean():
    import subprocess
    import sys

    code = "import mahjong_core as c; c.set_scorer(lambda *a: None); c.set_scorer(print)"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


def test_heuristic_native_discard_eval_identical(monkeypatch):
    """The C++ discard table must not change a single heuristic decision (#77)."""
    import mahjong_playground.agents as ag
    from mahjong_playground.arena.match import play_job
    from mahjong_playground.config import RuleConfig

    if ag._discard_eval is None:
        pytest.skip("native core not built")
    rules = RuleConfig(game_length="tonpuusen")
    jobs = [(("heuristic", "baseline", "genbutsu-purist", "coward"), s) for s in range(12)]
    fast = [play_job(j, rules) for j in jobs]
    monkeypatch.setattr(ag, "_discard_eval", None)
    slow = [play_job(j, rules) for j in jobs]
    assert fast == slow


def test_native_heuristic_matches_python():
    """mahjong_core.heuristic_act == HeuristicAgent, decision for decision (#76)."""
    from mahjong_playground.agents import HeuristicAgent
    from mahjong_playground.game import Game
    from mahjong_playground.native import NativeGame
    from mahjong_playground.observation import Observation

    rules = RuleConfig(game_length="tonpuusen")
    total = 0
    for seed in range(6):
        g, ng = Game(rules, seed), NativeGame(rules, seed)
        agents = [HeuristicAgent() for _ in range(4)]
        obs = [Observation(g.state, p) for p in range(4)]
        while not g.over:
            for p in g.to_act():
                mask = g.legal_actions(p)
                a = agents[p].act(obs[p], mask)
                if mask & (mask - 1):
                    total += 1
                    assert core.heuristic_act(ng.state, p) == a, (seed, p)
                g.step(p, a)
                ng.step(p, a)
    assert total > 1000


def test_vector_env_bot_seats():
    from mahjong_playground.native import NativeVectorEnv

    rules = RuleConfig(game_length="tonpuusen")
    rng = np.random.default_rng(0)
    for bots in (1, 3):
        env = NativeVectorEnv(16, rules, seed=3, bots=bots)
        obs, mask, seat = env.reset()
        ended = 0
        for _ in range(600):
            assert env.bot_mask.sum(1).tolist() == [bots] * 16
            assert not env.bot_mask[np.arange(16), seat].any()
            assert mask.any(1).all()
            a = (rng.random(mask.shape) * mask).argmax(1)
            obs, mask, seat, rew, done = env.step(a)
            for i in np.nonzero(done)[0]:
                ended += 1
                assert abs(rew[i].sum()) < 1e-5  # placement rewards are zero-sum
        assert ended > 0
