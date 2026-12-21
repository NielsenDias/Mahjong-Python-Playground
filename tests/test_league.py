"""League training (#127): opponent pool, learner-only transitions, a tiny run."""

import csv

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from mahjong_playground import native  # noqa: E402
from mahjong_playground.train.league import LeagueConfig, Pool, _OwnRollout, train  # noqa: E402
from mahjong_playground.train.model import NetConfig, PolicyNet, save_checkpoint  # noqa: E402

TINY = NetConfig(channels=8, blocks=1, hidden=16)


def test_pool_replaces_oldest_snapshot_in_place():
    pool = Pool(LeagueConfig(pool_size=2), np.random.default_rng(0))
    pool.add(PolicyNet(TINY), "bc", fixed=True)
    pool.add(PolicyNet(TINY), "s1", fixed=False)
    pool.add(PolicyNet(TINY), "s2", fixed=False)
    pool.add(PolicyNet(TINY), "s3", fixed=False)  # replaces s1, the oldest snapshot
    assert pool.names == ["bc", "s3", "s2"]
    pool.add(PolicyNet(TINY), "s4", fixed=False)  # then s2
    assert pool.names == ["bc", "s3", "s4"]
    assert all(not p.requires_grad for m in pool.models for p in m.parameters())


def test_pfsp_prefers_opponents_the_learner_loses_to():
    pool = Pool(LeagueConfig(), np.random.default_rng(1))
    for n in ("easy", "hard"):
        pool.add(PolicyNet(TINY), n, fixed=True)
    pool.wins = [0.9, 0.2]
    draws = [pool.sample() for _ in range(400)]
    assert draws.count(2) > 4 * draws.count(1)
    pool.result(2, 1.0)
    assert pool.wins[1] > 0.2 and pool.games[1] == 1


def test_own_flags_follow_carried_transitions():
    buf = _OwnRollout(K=2, T=2, D=3)
    buf.begin()
    m = np.ones((2, 81), bool)
    z = np.zeros(2, np.float32)
    idx = buf.record(1, np.array([0, 3]), np.zeros((2, 3), np.float32), m,
                     np.zeros(2, np.int64), z, z)  # fmt: skip
    buf.own[idx] = [True, False]
    buf.begin()  # both transitions are still open: carried to slots 0 and 1
    assert buf.own[:2].tolist() == [True, False] and not buf.own[2:].any()


@pytest.mark.skipif(not native.available(), reason="needs the C++ core")
def test_tiny_league_run(tmp_path):
    start = tmp_path / "start.pt"
    save_checkpoint(str(start), PolicyNet(TINY))
    cfg = LeagueConfig(envs=8, steps=16, updates=3, minibatch=64, threads=1, snapshot_every=1,
                       pool_size=2, warmup=1, eval_every=0, save_every=0, tonpuusen=True,
                       opponents=str(start), heuristic_envs=0.25)  # fmt: skip
    train(cfg, str(tmp_path / "run"), str(start), log=lambda m: None)
    rows = list(csv.DictReader(open(tmp_path / "run" / "log.csv")))  # noqa: SIM115
    assert [r["update"] for r in rows] == ["1", "2", "3"]
    assert len(list((tmp_path / "run" / "pool").iterdir())) == 3  # one snapshot per update
    pool = rows[-1]["pool"]
    assert str(start) in pool and "u00003.pt" in pool and "u00001.pt" not in pool  # pool_size 2
    assert (tmp_path / "run" / "last.pt").exists()
