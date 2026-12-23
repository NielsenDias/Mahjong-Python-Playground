"""Training pipeline (#80): rollout bookkeeping, a tiny PPO run, checkpoint agents."""

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from mahjong_playground import native  # noqa: E402
from mahjong_playground.actions import NUM_ACTIONS  # noqa: E402
from mahjong_playground.arena import pair_jobs, play_job  # noqa: E402
from mahjong_playground.config import RuleConfig  # noqa: E402
from mahjong_playground.train.model import (  # noqa: E402
    NetConfig,
    PolicyNet,
    load_checkpoint,
    save_checkpoint,
)
from mahjong_playground.train.ppo import PPOConfig, Rollout, main, train  # noqa: E402

FAST = RuleConfig(game_length="tonpuusen")


def _rec(buf, t, seats):
    K = len(seats)
    mask = np.zeros((K, NUM_ACTIONS), bool)
    mask[:, :2] = True  # two legal actions -> trainable
    z = np.zeros(K, np.float32)
    return buf.record(t, np.array(seats), np.zeros((K, buf.D), np.float32), mask,
                      np.zeros(K, np.int64), z, z + 1.0)  # fmt: skip


def test_rollout_links_rewards_and_carry():
    buf = Rollout(K=1, T=4, D=3)
    buf.begin()
    i0 = _rec(buf, 0, [0])[0]
    buf.reward(np.zeros((1, 4)), np.array([False]))
    i1 = _rec(buf, 1, [1])[0]
    buf.reward(np.array([[0.0, 2.0, 0, 0]]), np.array([False]))  # seat 1 scores
    i2 = _rec(buf, 2, [0])[0]
    buf.reward(np.array([[1.0, 0, 0, -1.0]]), np.array([True]))  # game over (seat 3 never acted)
    i3 = _rec(buf, 3, [2])[0]  # new episode
    buf.reward(np.zeros((1, 4)), np.array([False]))
    assert buf.nxt[i0] == i2 and buf.nxt[i2] == -2 and buf.nxt[i1] == -2
    assert buf.rew[i1] == 2.0 and buf.rew[i2] == 1.0 and buf.rew[i0] == 0
    adv, trainable = buf.advantages(gamma=0.5, lam=1.0)
    assert trainable[[i0, i1, i2]].all() and not trainable[i3]  # i3 is still open
    assert adv[i2] == pytest.approx(1.0 - 1.0)  # r - V, terminal
    assert adv[i0] == pytest.approx(0 + 0.5 * 1.0 - 1.0 + 0.5 * adv[i2])
    # carry: the open transition moves to slot 0 and links to the next rollout
    buf.begin()
    assert buf.valid[0] and buf.last[0, 2] == 0 and not buf.valid[1:].any()
    j = _rec(buf, 0, [2])[0]
    assert buf.nxt[0] == j


def test_forced_decisions_are_not_trained():
    buf = Rollout(K=1, T=2, D=1)
    buf.begin()
    mask = np.zeros((1, NUM_ACTIONS), bool)
    mask[0, 80] = True
    z = np.zeros(1, np.float32)
    buf.record(0, np.array([0]), np.zeros((1, 1), np.float32), mask, np.zeros(1, np.int64), z, z)
    buf.record(1, np.array([0]), np.zeros((1, 1), np.float32), mask, np.zeros(1, np.int64), z, z)
    _, trainable = buf.advantages(0.9, 0.9)
    assert not trainable.any()


def test_model_masks_and_checkpoint(tmp_path):
    m = PolicyNet(NetConfig(channels=8, blocks=1, hidden=16))
    x = torch.zeros(2, 1697)
    mask = torch.zeros(2, NUM_ACTIONS, dtype=torch.bool)
    mask[:, 5] = True
    logits, v = m(x, mask)
    assert logits.argmax(1).tolist() == [5, 5] and v.shape == (2,)
    p = tmp_path / "m.pt"
    save_checkpoint(str(p), m, update=3)
    m2, meta = load_checkpoint(str(p))
    assert meta["update"] == 3 and m2.cfg == m.cfg
    assert torch.equal(m2(x, mask)[0], m(x, mask)[0])
    # a checkpoint plays legal games as an arena bot (greedy and sampled)
    for name in (f"ckpt:{p}", f"ckpt:{p}?sample"):
        rec = play_job(pair_jobs([name, "random"], range(1))[0], FAST)
        assert sorted(rec["ranking"]) == [0, 1, 2, 3]


def test_rule_overlays_on_a_checkpoint(tmp_path):
    """``ckpt:PATH?rules=...`` puts plus-bot rules on top of a network (#125)."""
    from mahjong_playground.actions import RIICHI
    from mahjong_playground.arena import make

    p = tmp_path / "m.pt"
    save_checkpoint(str(p), PolicyNet(NetConfig(channels=8, blocks=1, hidden=16)))
    name = f"ckpt:{p}?rules=defense+riichi+placement"
    a = make(name)
    assert a.overlays == {"defense", "riichi", "placement"} and a.name == name
    rec = play_job(pair_jobs([name, "heuristic"], range(1))[0], FAST)
    assert sorted(rec["ranking"]) == [0, 1, 2, 3]
    assert make(f"ckpt:{p}?sample&rules=riichi").inner.greedy is False
    with pytest.raises(ValueError, match="bogus"):
        make(f"ckpt:{p}?rules=bogus")
    # riichi overlay: declares whenever riichi is legal and it isn't folding
    r = make(f"ckpt:{p}?rules=riichi")
    r.inner.act = lambda obs, mask: 0  # the network would rather discard
    assert r.act(None, (1 << RIICHI) | 1) == RIICHI
    # bot lists are comma-separated, so several overlays must survive resolve()
    from mahjong_playground.arena import resolve

    assert resolve(f"{name},heuristic") == [name, "heuristic"]


@pytest.mark.skipif(not native.available(), reason="needs the C++ core")
def test_tiny_training_run_and_resume(tmp_path):
    cfg = PPOConfig(envs=4, steps=16, updates=2, minibatch=32, channels=8, blocks=1, hidden=16,
                    threads=1, save_every=1, eval_every=2, eval_seeds=1, eval_workers=1,
                    eval_opponents="random", tonpuusen=True)  # fmt: skip
    out = tmp_path / "run"
    train(cfg, str(out), log=lambda *_: None)
    assert (out / "last.pt").exists() and (out / "u00002.pt").exists()
    lines = (out / "log.csv").read_text().splitlines()
    assert len(lines) == 3 and "random" in lines[-1]  # header + 2 updates, eval logged
    main(["--envs", "4", "--steps", "8", "--updates", "1", "--minibatch", "16",
          "--threads", "1", "--save-every", "0", "--eval-every", "0", "--tonpuusen",
          "--resume", str(out / "last.pt"), "-o", str(out)])  # fmt: skip
    assert load_checkpoint(str(out / "last.pt"))[1]["update"] == 3


def test_training_against_native_bots(tmp_path):
    cfg = PPOConfig(envs=4, steps=16, updates=1, minibatch=32, channels=8, blocks=1, hidden=16,
                    threads=1, save_every=0, eval_every=0, tonpuusen=True, bots=3)  # fmt: skip
    train(cfg, str(tmp_path / "run"), log=lambda *_: None)
    assert (tmp_path / "run" / "last.pt").exists()


def test_widened_net_matches_the_honest_one():
    # cheater networks start as the honest one: the oracle inputs get zero weights
    from mahjong_playground.encode import NUM_PLANES, NUM_SCALARS, ORACLE_PLANES
    from mahjong_playground.train.model import widen_to_oracle

    torch.manual_seed(0)
    net = PolicyNet(NetConfig(channels=8, blocks=1, hidden=16)).eval()
    wide = widen_to_oracle(net).eval()
    assert wide.cfg.oracle and wide.cfg.channels == 8
    pub, orc = NUM_PLANES * 34, ORACLE_PLANES * 34
    x = torch.rand(5, pub + NUM_SCALARS)
    xo = torch.cat([x[:, :pub], torch.rand(5, orc), x[:, pub:]], 1)
    m = torch.ones(5, NUM_ACTIONS, dtype=torch.bool)
    a, va = net(x, m)
    b, vb = wide(xo, m)
    assert torch.allclose(a, b, atol=1e-5) and torch.allclose(va, vb, atol=1e-5)
