"""The behaviour-cloning network in numpy (move review, website seat)."""

from pathlib import Path

import numpy as np
import pytest

from mahjong_playground.actions import NUM_ACTIONS
from mahjong_playground.agents import RandomAgent
from mahjong_playground.encode import Encoder
from mahjong_playground.runner import Table
from mahjong_playground.train.numpy_net import NumpyPolicy
from mahjong_playground.web.seats import seat_catalog
from mahjong_playground.web.server import make_agent, normalise_info

CKPT = Path(__file__).resolve().parents[1] / "runs" / "bc1" / "best.pt"


def _samples(k: int = 64):
    """``k`` (observation, mask) pairs from a seeded random game."""
    enc = Encoder(oracle=False)
    table = Table([RandomAgent(seed=i) for i in range(4)], seed=5)
    xs, ms = [], []
    while len(xs) < k and not table.game.over:
        g = table.game
        for p in g.to_act():
            mask = g.legal_actions(p)
            if mask & (mask - 1):
                xs.append(enc.encode(g.state, p).copy())
                ms.append([bool(mask >> a & 1) for a in range(NUM_ACTIONS)])
        table.step()
    return np.stack(xs[:k]).astype(np.float32), np.array(ms[:k], bool)


def test_numpy_matches_torch():
    torch = pytest.importorskip("torch")
    if not CKPT.exists():
        pytest.skip("runs/bc1/best.pt is a local artefact")
    from mahjong_playground.train.model import load_checkpoint

    model, _ = load_checkpoint(str(CKPT))
    x, m = _samples()
    with torch.inference_mode():
        lt, vt = model(torch.from_numpy(x), torch.from_numpy(m))
    ln, vn = NumpyPolicy.load().forward(x, m)
    assert np.abs(ln[m] - lt.numpy()[m]).max() < 1e-4
    assert np.abs(vn - vt.numpy()).max() < 1e-4


def test_packaged_weights_load_without_torch():
    net = NumpyPolicy.load()
    x, m = _samples(1)
    mask = sum(1 << a for a in range(NUM_ACTIONS) if m[0, a])
    p = net.probs(x[0], mask)
    assert p.shape == (NUM_ACTIONS,)
    assert abs(p.sum() - 1) < 1e-5
    assert (p[~m[0]] == 0).all()


def test_bc_seat_plays_legal_game():
    agent = make_agent("bc-houou", 0)
    table = Table([agent, RandomAgent(seed=1), RandomAgent(seed=2), RandomAgent(seed=3)], seed=9)
    infos = []
    while not table.game.over:
        table.step()
        if agent.last_info:
            infos.append(normalise_info(agent.last_info))
            agent.last_info = None
    assert infos and all(i["kind"] == "policy" for i in infos)


def test_bc_seat_in_catalog():
    seats = {e["name"]: e for e in seat_catalog([], {})}
    e = seats["bc-houou"]
    assert e["label"] == "Network: Houou behaviour cloning"
    assert e["group"] == "Networks" and e["available"]
