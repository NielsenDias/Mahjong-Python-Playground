"""RL interface: encoding, leak tests, rewards, envs (#48-#51)."""

import numpy as np
import pytest

from mahjong_playground import Game
from mahjong_playground.agents import HeuristicAgent, RandomAgent
from mahjong_playground.encode import NUM_PLANES, NUM_SCALARS, ORACLE_PLANES, Encoder, obs_size
from mahjong_playground.engine import CALL, ROUND_END
from mahjong_playground.env import MahjongEnv, SubprocVectorEnv, VectorEnv, mask_to_array
from mahjong_playground.hand import suit_keys
from mahjong_playground.rewards import TENHOU_PLACEMENT, RewardConfig
from mahjong_playground.runner import Table


def midgame_states(n_games=3, every=7):
    """States reached by random play (clones), at various phases."""
    out = []
    for seed in range(n_games):
        t = Table([RandomAgent(seed * 4 + i) for i in range(4)], seed=seed)
        k = 0
        while t.step() and len(out) < 60 * (seed + 1):
            k += 1
            st = t.game.state
            if k % every == 0 and st.phase != ROUND_END:
                out.append(st.clone())
    return out


def scramble_hidden(st, p, rng):
    """Same public info for seat p, different hidden info: swap other hands, reshuffle
    the unseen wall (live wall + dead wall tiles that are not revealed indicators)."""
    st = st.clone()
    others = [q for q in range(4) if q != p]
    # hidden tile pool: other players' closed tiles (as ids) + unseen wall slots
    hidden_slots = list(range(st.live_pos, 122))  # incl. tiles shifted to the dead wall
    revealed = {126 + 2 * i for i in range(st.num_dora)}
    hidden_slots += [i for i in range(122, 136) if i not in revealed and i >= 122 + st.kans]
    wall = list(st.wall)
    pool = [wall[i] for i in hidden_slots]
    hand_ids = {}
    for q in others:
        ids = []
        for t in range(34):
            ids += [t * 4 + 1] * st.counts[q][t]  # copy choice is irrelevant for counts
        hand_ids[q] = ids
    # move tiles between hidden hands and the hidden wall, keeping per-type totals
    types = [x >> 2 for x in pool] + [x >> 2 for q in others for x in hand_ids[q]]
    rng.shuffle(types)
    i = 0
    for q in others:
        n = sum(st.counts[q])
        c = [0] * 34
        for t in types[i : i + n]:
            c[t] += 1
        i += n
        st.counts[q] = c
        st.keys[q] = suit_keys(c)
        st.present[q] = sum(1 << t for t in range(34) if c[t])
        st.aka[q] = 0
    # remaining types go back to hidden wall slots (ids: pick any copy of that type)
    used = {}
    rest = types[i:]
    for slot, t in zip(hidden_slots, rest, strict=True):
        k = used.get(t, 0)
        used[t] = k + 1
        wall[slot] = t * 4 + (k % 4)
    st.wall = wall
    return st


def test_sizes():
    assert Encoder().size == obs_size() == NUM_PLANES * 34 + NUM_SCALARS
    assert Encoder(oracle=True).size == (NUM_PLANES + ORACLE_PLANES) * 34 + NUM_SCALARS


def test_observation_ignores_hidden_information():
    rng = np.random.default_rng(0)
    enc = Encoder()
    oracle = Encoder(oracle=True)
    changed_oracle = 0
    for st in midgame_states():
        for p in range(4):
            base = enc.encode(st, p).copy()
            other = scramble_hidden(st, p, rng)
            assert np.array_equal(enc.encode(other, p), base)
            if not np.array_equal(oracle.encode(other, p), oracle.encode(st, p)):
                changed_oracle += 1
    assert changed_oracle > 0  # the oracle planes do see the hidden information


def test_observation_content():
    g = Game(seed=5)
    st = g.state
    enc = Encoder()
    x = enc.encode(st, 0)
    planes = x[: NUM_PLANES * 34].reshape(NUM_PLANES, 34)
    sc = x[NUM_PLANES * 34 :]
    assert np.array_equal(planes[0], np.array(st.counts[0]) >= 1)
    assert planes[3].sum() == sum(1 for c in st.counts[0] if c == 4)
    assert planes[5, st.drawn[0] >> 2] == 1 and planes[5].sum() == 1
    assert planes[6].sum() == 1 and planes[7].sum() == 1
    assert sc[0] == 1  # seat 0 is East
    assert sc[28] == 1 and sc[29] == 0  # own turn
    assert np.allclose(sc[12:16], 0.25)
    # relative seats: seat 1 sees seat 0 as "left" (relative 3), and dealer at rel 3
    y = enc.encode(st, 1)
    assert y[NUM_PLANES * 34 + 16 + 3] == 1
    # buffer reuse writes the same values
    buf = np.full(enc.size, 7.0, np.float32)
    assert np.array_equal(enc.encode(st, 0, buf), x)


def test_call_window_features():
    for st in midgame_states(2, 1):
        if st.phase == CALL:
            enc = Encoder()
            p = next(q for q in range(4) if st.pending >> q & 1)
            x = enc.encode(st, p)
            planes = x[: NUM_PLANES * 34].reshape(NUM_PLANES, 34)
            assert planes[8, st.window_tile] == 1
            assert x[NUM_PLANES * 34 + 29] == 1
            return
    pytest.fail("no call window found")


def test_mask_to_array():
    m = (1 << 0) | (1 << 37) | (1 << 80)
    a = mask_to_array(m)
    assert a.dtype == bool and a.shape == (81,)
    assert list(np.flatnonzero(a)) == [0, 37, 80]


# --- rewards --------------------------------------------------------------------------


def test_rewards():
    g = Game(seed=0)
    rng = np.random.default_rng(1)
    cfg = RewardConfig(round_delta=1.0, final_points=1.0)
    total = np.zeros(4)
    from mahjong_playground import mask_to_list

    while not g.over:
        p = g.to_act()[0]
        r = g.step(p, int(rng.choice(mask_to_list(g.legal_actions(p)))))
        out = cfg.step_rewards(g, r)
        if r is None:
            assert out is None
        else:
            total += out
    expect = np.array(g.final_points) + np.array(
        [TENHOU_PLACEMENT[g.ranking.index(p)] for p in range(4)]
    )
    round_sum = np.array([sum(h[3].deltas[p] for h in g.history) for p in range(4)]) / 1000
    assert np.allclose(total, expect + round_sum)
    assert RewardConfig(placement=None).game_rewards(g) == [0.0] * 4
    assert abs(sum(TENHOU_PLACEMENT)) < 1e-9


# --- envs ----------------------------------------------------------------------------


def test_env_with_opponents_only_shows_learner():
    e = MahjongEnv(opponents=[None, HeuristicAgent(), RandomAgent(1), HeuristicAgent()])
    rng = np.random.default_rng(0)
    e.reset(3)
    total = np.zeros(4)
    while not e.done:
        assert e.current == 0
        mask = e.action_mask(0)
        total += e.step(int(rng.choice(np.flatnonzero(mask))))
    assert e.game.over
    assert np.isclose(total.sum(), 0.0, atol=1e-6)  # placement rewards are zero-sum
    with pytest.raises(ValueError):
        e.step(0)
    with pytest.raises(ValueError):
        MahjongEnv(opponents=[RandomAgent()] * 4)


def test_env_round_episode():
    e = MahjongEnv(episode="round", reward=RewardConfig(round_delta=1.0, placement=None))
    e.reset(1)
    rng = np.random.default_rng(0)
    total = np.zeros(4)
    while not e.done:
        total += e.step(int(rng.choice(np.flatnonzero(e.action_mask(e.current)))))
    assert len(e.game.history) == 1
    assert np.allclose(total * 1000, e.game.history[0][3].deltas)


def run_vec(v, steps, seed=0):
    rng = np.random.default_rng(seed)
    obs, mask, seat = v.reset()
    trace = []
    for _ in range(steps):
        a = np.array([rng.choice(np.flatnonzero(m)) for m in mask])
        obs, mask, seat, rew, done = v.step(a)
        trace.append((obs.copy(), seat.copy(), rew.copy(), done.copy()))
    return trace


def test_vector_env_autoreset_and_determinism():
    v = VectorEnv(4, seed=10, episode="round")
    t1 = run_vec(v, 300)
    assert v.episodes > 0
    assert any(d.any() for _o, _s, _r, d in t1)
    t2 = run_vec(VectorEnv(4, seed=10, episode="round"), 300)
    for a, b in zip(t1, t2, strict=True):
        assert all(np.array_equal(x, y) for x, y in zip(a, b, strict=True))
    # masks always allow at least one action
    assert v.mask.any(axis=1).all()


def test_subproc_vector_env_matches_inprocess():
    # each worker is a VectorEnv over its own seed range; its rows must equal one run here,
    # step for step, through the shared buffers (#75)
    ref = [VectorEnv(2, seed=w * 1_000_000_007, episode="round") for w in range(2)]
    with SubprocVectorEnv(4, num_workers=2, seed=0, episode="round") as sv:
        got = sv.reset()
        want = [np.concatenate(x) for x in zip(*(r.reset() for r in ref), strict=True)]
        assert got[0].shape == (4, obs_size()) and got[1].shape == (4, 81)
        assert all(np.array_equal(a, b) for a, b in zip(got, want, strict=True))
        rng = np.random.default_rng(0)
        mask = got[1]
        dones = 0
        for _ in range(300):
            a = np.array([rng.choice(np.flatnonzero(m)) for m in mask])
            got = sv.step(a)
            parts = [r.step(a[2 * w : 2 * w + 2]) for w, r in enumerate(ref)]
            want = [np.concatenate(x) for x in zip(*parts, strict=True)]
            assert all(np.array_equal(x, y) for x, y in zip(got, want, strict=True))
            mask = got[1]
            dones += int(got[4].sum())
        assert dones > 0 and mask.any(axis=1).all()


def test_subproc_vector_env_reports_worker_errors():
    with SubprocVectorEnv(2, num_workers=2, seed=0) as sv:
        sv.reset()
        with pytest.raises(RuntimeError, match="worker failed"):
            sv.step(np.array([200, 200]))  # out of the action space


def test_pettingzoo_api():
    pytest.importorskip("pettingzoo")
    from pettingzoo.test import api_test

    from mahjong_playground.pz import env

    api_test(env(), num_cycles=300, verbose_progress=False)
    api_test(env(episode="round", oracle=True), num_cycles=100, verbose_progress=False)


# --- oracle planes for cheater networks (2026-12-23 cheating-networks design) ---------


def _oracle_state(hands=None):
    from mahjong_playground.engine import GameState
    from mahjong_playground.testing import make_wall

    st = GameState()
    st.new_round(wall=make_wall(hands=hands or []))
    return st


def test_oracle_planes_count():
    assert ORACLE_PLANES == 13
    assert Encoder(oracle=True).size == (NUM_PLANES + 13) * 34 + NUM_SCALARS


def test_own_draws_follow_turn_order():
    from mahjong_playground.encode import own_draws

    st = _oracle_state()
    w, lp = st.wall, st.live_pos
    assert st.turn == 0  # the dealer holds 14 tiles and discards next
    assert own_draws(st, 0) == [w[lp + 3], w[lp + 7], w[lp + 11], w[lp + 15]]
    assert own_draws(st, 1)[0] == w[lp]
    x = Encoder(oracle=True).encode(st, 1)
    o = NUM_PLANES * 34
    for i, tid in enumerate(own_draws(st, 1)):
        plane = x[o + (6 + i) * 34 : o + (7 + i) * 34]
        assert plane.sum() == 1.0 and plane[tid >> 2] == 1.0


def test_own_draws_stop_at_wall_end():
    from mahjong_playground.encode import own_draws

    st = _oracle_state()
    st.live_pos = st.live_end - 2
    for p in range(4):
        assert len(own_draws(st, p)) <= 1
        Encoder(oracle=True).encode(st, p)


def test_opponent_wait_planes():
    st = _oracle_state(["", "123m456m789s45p11z"])  # seat 1 waits on 3p / 6p
    x = Encoder(oracle=True).encode(st, 0)
    o = NUM_PLANES * 34
    waits1 = x[o + 10 * 34 : o + 11 * 34]
    assert set(np.nonzero(waits1)[0].tolist()) == {9 + 2, 9 + 5}
