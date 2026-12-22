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


def _labelled_copy(path, label, desc, **cfg):
    from mahjong_playground.train.numpy_net import BC_HOUOU

    with np.load(BC_HOUOU) as z:
        arrays = {k: z[k] for k in z.files}
    np.savez_compressed(path, **arrays, cfg_label=label, cfg_desc=desc,
                        **{f"cfg_{k}": v for k, v in cfg.items()})  # fmt: skip


def test_net_seat_plays_from_an_npz_file():
    from mahjong_playground.arena.registry import make
    from mahjong_playground.train.numpy_net import BC_HOUOU, NumpyPolicyAgent

    agent = make(f"net:{BC_HOUOU}", 0)
    assert isinstance(agent, NumpyPolicyAgent) and agent.name == f"net:{BC_HOUOU}"
    table = Table([agent, RandomAgent(seed=1), RandomAgent(seed=2), RandomAgent(seed=3)], seed=4)
    table.play()
    assert table.game.over


def test_packaged_nets_are_seats_even_on_the_website(tmp_path, monkeypatch):
    from mahjong_playground.train import numpy_net

    _labelled_copy(tmp_path / "shape-mid.npz", "Small net: shape-mid", "Learned from a teacher")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    monkeypatch.setattr("sys.platform", "emscripten")
    seats = {e["name"]: e for e in seat_catalog([], {"net:shape-mid": 1600})}
    e = seats["net:shape-mid"]
    assert e["available"] and e["note"] == ""
    assert e["label"] == "Small net: shape-mid"
    assert "Learned from a teacher" in e["long"]
    assert e["elo"] == 1600
    from mahjong_playground.arena.registry import make

    assert make("net:shape-mid").name == "net:shape-mid"


def test_unrated_packaged_nets_are_listed_too(tmp_path, monkeypatch):
    from mahjong_playground.train import numpy_net

    _labelled_copy(tmp_path / "rookie.npz", "Small net: rookie", "x")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    assert "net:rookie" in {e["name"] for e in seat_catalog([], {})}


def test_tournaments_take_net_seats_and_the_nets_selector(tmp_path, monkeypatch):
    from mahjong_playground.arena.registry import resolve
    from mahjong_playground.train import numpy_net

    for n in ("a-net", "b-net"):
        _labelled_copy(tmp_path / f"{n}.npz", n, "")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    assert resolve("heuristic,nets") == ["heuristic", "net:a-net", "net:b-net"]
    assert resolve("net:x.npz") == ["net:x.npz"]


def test_app_only_nets_are_seats_in_the_app_but_greyed_on_the_website(tmp_path, monkeypatch):
    from mahjong_playground.train import numpy_net

    (tmp_path / "nets").mkdir()
    (tmp_path / "app").mkdir()
    _labelled_copy(tmp_path / "app" / "style-caller.npz", "Network: the Caller", "")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path / "nets")
    monkeypatch.setattr(numpy_net, "APP_NETS_DIR", tmp_path / "app")
    assert numpy_net.net_path("style-caller") == tmp_path / "app" / "style-caller.npz"
    app = {e["name"]: e for e in seat_catalog([], {})}["net:style-caller"]
    assert app["available"]
    monkeypatch.setattr("sys.platform", "emscripten")
    web = {e["name"]: e for e in seat_catalog([], {})}["net:style-caller"]
    assert not web["available"] and web["note"] == "app only" and "Tenhou" in web["reason"]


def test_website_review_uses_a_network_not_trained_on_tenhou(tmp_path, monkeypatch):
    from mahjong_playground.train import numpy_net

    _labelled_copy(tmp_path / "heuristic-clone.npz", "Network: heuristic-clone", "")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    assert numpy_net.review_net(web=True).source == tmp_path / "heuristic-clone.npz"
    assert numpy_net.review_net(web=False).source == numpy_net.BC_HOUOU


def _moves(name, seed):
    from mahjong_playground.arena.registry import make

    agent = make(name, seed)
    table = Table([agent, RandomAgent(seed=1), RandomAgent(seed=2), RandomAgent(seed=3)], seed=7)
    table.play()
    return table.log.actions


def test_a_net_with_a_temperature_samples_its_moves_reproducibly(tmp_path, monkeypatch):
    from mahjong_playground.train import numpy_net

    _labelled_copy(tmp_path / "hot.npz", "hot", "", temperature=1.0)
    _labelled_copy(tmp_path / "cold.npz", "cold", "")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    assert _moves("net:hot", 1) == _moves("net:hot", 1)
    assert _moves("net:hot", 1) != _moves("net:hot", 2)
    assert _moves("net:cold", 1) == _moves("net:cold", 2)  # greedy: the seed doesn't matter
