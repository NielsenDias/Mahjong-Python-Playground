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


def test_houou_trained_nets_play_on_the_website_too(tmp_path, monkeypatch):
    # owner decision 2026-12-22: networks trained on Tenhou games are ours (no Tenhou data
    # is distributed), so the website offers them like any other network
    from mahjong_playground.train import numpy_net

    _labelled_copy(tmp_path / "style-caller.npz", "Network: the Caller", "")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    monkeypatch.setattr("sys.platform", "emscripten")
    cat = {e["name"]: e for e in seat_catalog([], {})}
    assert cat["net:style-caller"]["available"] and cat["bc-houou"]["available"]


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


# --- cheater networks: oracle seats and the occasional-cheater mix seat -----------------


def tiny_npz(path, oracle=True, planes=None, label="", desc="", seed=0):
    """A small random network file (numpy only), oracle by default."""
    from mahjong_playground.encode import NUM_PLANES, NUM_SCALARS, ORACLE_PLANES

    rng = np.random.default_rng(seed)
    c, h = 8, 16
    planes = planes or NUM_PLANES + (ORACLE_PLANES if oracle else 0)
    r = lambda *s: (rng.standard_normal(s) * 0.1).astype(np.float32)  # noqa: E731
    w = {"stem.weight": r(c, planes, 3), "stem.bias": r(c),
         "tower.0.c1.weight": r(c, c, 3), "tower.0.c1.bias": r(c),
         "tower.0.c2.weight": r(c, c, 3), "tower.0.c2.bias": r(c),
         "squeeze.weight": r(8, c, 1), "squeeze.bias": r(8),
         "fc.weight": r(h, 8 * 34 + NUM_SCALARS), "fc.bias": r(h),
         "pi.weight": r(NUM_ACTIONS, h), "pi.bias": r(NUM_ACTIONS),
         "v.weight": r(1, h), "v.bias": r(1)}  # fmt: skip
    np.savez_compressed(path, **w, cfg_channels=c, cfg_blocks=1, cfg_hidden=h,
                        cfg_oracle=oracle, cfg_label=label, cfg_desc=desc)  # fmt: skip
    return path


def test_oracle_npz_seat_plays_and_matches_torch(tmp_path):
    torch = pytest.importorskip("torch")
    from mahjong_playground.train.export_npz import export
    from mahjong_playground.train.model import NetConfig, PolicyNet, save_checkpoint

    torch.manual_seed(0)
    model = PolicyNet(NetConfig(channels=8, blocks=1, hidden=16, oracle=True)).eval()
    save_checkpoint(str(tmp_path / "c.pt"), model)
    export(str(tmp_path / "c.pt"), str(tmp_path / "c.npz"))
    enc = Encoder(oracle=True)
    g = Table([RandomAgent(seed=i) for i in range(4)], seed=2).game
    x = enc.encode(g.state, 0)[None].astype(np.float32)
    mask = g.legal_actions(0)
    m = np.array([[mask >> a & 1 for a in range(NUM_ACTIONS)]], bool)
    with torch.inference_mode():
        lt, _ = model(torch.from_numpy(x), torch.from_numpy(m))
    ln, _ = NumpyPolicy.load(tmp_path / "c.npz").forward(x, m)
    assert np.abs(ln[m] - lt.numpy()[m]).max() < 1e-4
    from mahjong_playground.arena.registry import make

    seats = [make(f"net:{tmp_path / 'c.npz'}", 0)] + [RandomAgent(seed=i) for i in range(3)]
    t = Table(seats, seed=3)
    t.play()
    assert t.game.over


def test_six_plane_oracle_npz_fails_loudly(tmp_path):
    from mahjong_playground.encode import NUM_PLANES

    tiny_npz(tmp_path / "old.npz", oracle=True, planes=NUM_PLANES + 6)
    with pytest.raises(ValueError, match="oracle planes"):
        NumpyPolicy.load(tmp_path / "old.npz")


def _mix_flags(path, seed, games=3):
    from mahjong_playground.arena.registry import make

    flags, actions = [], []
    for g in range(games):
        a = make(f"net:{path}", seed + g)
        t = Table([a] + [RandomAgent(seed=i) for i in range(3)], seed=g)
        while t.step():
            if a.last_info is not None:
                flags.append(a.last_info["cheated"])
                a.last_info = None
        actions.append(t.log.actions)
    return flags, actions


def test_mix_seat_cheats_at_its_rate(tmp_path):
    from mahjong_playground.train.numpy_net import make_mix, net_meta

    cheat = tiny_npz(tmp_path / "cheat.npz")
    mix = tmp_path / "mix.npz"
    make_mix(mix, str(cheat), 0.25, label="Cheater: peeks sometimes", desc="d")
    assert net_meta(str(mix))["label"] == "Cheater: peeks sometimes"
    flags, actions = _mix_flags(mix, 7)
    assert 0.15 <= sum(flags) / len(flags) <= 0.35
    assert _mix_flags(mix, 7)[1] == actions


def test_oracle_seat_numpy_only(tmp_path, monkeypatch):
    import sys

    from mahjong_playground.train import numpy_net

    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setattr(numpy_net, "_LOADED", {})
    a = numpy_net.net_agent(str(tiny_npz(tmp_path / "c.npz")), 0)
    t = Table([a] + [RandomAgent(seed=i) for i in range(3)], seed=1)
    t.play()
    assert t.game.over


def _pass_loving(path):
    """A tiny oracle network whose top move is always PASS (then TSUMO/RON last)."""
    tiny_npz(path)
    with np.load(path) as z:
        d = {k: z[k] for k in z.files}
    d["pi.bias"] = np.full(NUM_ACTIONS, 0.0, np.float32)
    d["pi.bias"][80] = 50.0
    d["pi.bias"][77] = d["pi.bias"][78] = -50.0
    np.savez_compressed(path, **d)
    return path


def test_cheater_networks_never_decline_a_win(tmp_path):
    from mahjong_playground.engine import GameState
    from mahjong_playground.observation import Observation
    from mahjong_playground.testing import make_wall
    from mahjong_playground.train.numpy_net import NumpyPolicy, NumpyPolicyAgent

    st = GameState()
    st.new_round(wall=make_wall(["234m567m345s45p88s"], draws="6p"))  # the dealer can tsumo
    a = NumpyPolicyAgent(NumpyPolicy.load(_pass_loving(tmp_path / "p.npz")))
    a.reset(0)
    assert a.act(Observation(st, 0), st.legal_actions(0)) == 77
