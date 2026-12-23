"""Teacher bots and fabricated datasets for the network ladder."""

import numpy as np
import pytest

from mahjong_playground.actions import PASS, RIICHI
from mahjong_playground.arena.registry import make
from mahjong_playground.runner import play_game
from mahjong_playground.train.teacher import (
    PROFILES,
    Flaws,
    TeacherAgent,
    fabricate,
    game_rounds,
)


class _Spy(TeacherAgent):
    """Counts decisions where the teacher overrode its base bot."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.decisions = self.changed = 0

    def act(self, obs, mask):
        base = self.base.act(obs, mask)
        a = self.perturb(obs, mask, base)
        if mask & (mask - 1):
            self.decisions += 1
            self.changed += a != base
        return a


def _teachers(flaws, seed=0, cls=TeacherAgent):
    return [cls(make("heuristic", seed * 4 + i), flaws, seed * 4 + i) for i in range(4)]


def test_flawless_teacher_plays_exactly_like_its_base():
    _, a = play_game(_teachers(Flaws()), seed=3)
    _, b = play_game([make("heuristic", i) for i in range(4)], seed=3)
    assert a.actions == b.actions


def test_teacher_games_are_deterministic():
    f = Flaws(shape=0.3, calls=0.2, riichi=0.3, push=0.3, fold=0.3)
    _, a = play_game(_teachers(f, 5), seed=5)
    _, b = play_game(_teachers(f, 5), seed=5)
    assert a.actions == b.actions


def test_shape_errors_are_worse_but_plausible_discards():
    seats = _teachers(Flaws(shape=1.0), 1, _Spy)
    play_game(seats, seed=1)
    d = sum(s.decisions for s in seats)
    c = sum(s.changed for s in seats)
    assert d > 100
    assert 0.3 < c / d < 0.95  # most discards change; calls, wins and forced ones do not


def test_flaw_rate_controls_how_often_the_base_is_overridden():
    low = _teachers(Flaws(shape=0.1), 2, _Spy)
    high = _teachers(Flaws(shape=0.5), 2, _Spy)
    for s in range(3):
        play_game(low, seed=s)
        play_game(high, seed=s)
    rate = [sum(x.changed for x in t) / sum(x.decisions for x in t) for t in (low, high)]
    assert rate[0] < rate[1]


def test_fully_flawed_teachers_finish_legal_games():
    seats = _teachers(Flaws(shape=1, push=1, fold=1, calls=1, riichi=1), 4)
    g, _ = play_game(seats, seed=4)
    assert g.over  # every action was legal: the table raises otherwise


def test_call_flips_pass_or_call():
    t = TeacherAgent(make("heuristic", 0), Flaws(calls=1.0), 0)
    pon = 41
    mask = 1 << PASS | 1 << pon
    assert t.perturb(None, mask, PASS) == pon
    assert t.perturb(None, mask, pon) == PASS


def test_riichi_flip_declares_when_the_base_stays_quiet():
    t = TeacherAgent(make("heuristic", 0), Flaws(riichi=1.0), 0)
    mask = 1 << RIICHI | 1 << 3 | 1 << 7
    assert t.perturb(None, mask, 3) == RIICHI


def test_game_rounds_replay_to_the_recorded_scores():
    from mahjong_playground.train.bc import Replayer

    _, log = play_game(_teachers(Flaws(shape=0.2), 6), seed=6)
    walls, meta, fut, rank, lens, acts = game_rounds(log)
    assert len(walls) == len(meta) == len(lens) and walls.shape[1] == 136
    assert lens.sum() == len(acts) == len(log.actions)
    assert (meta[0, 4:8] == 25000).all()
    assert sorted(rank[0].tolist()) == [0, 1, 2, 3]
    data = {"walls": walls, "meta": meta, "fut": fut, "rank": rank, "acts": acts,
            "off": np.concatenate([[0], np.cumsum(lens)])}  # fmt: skip
    pytest.importorskip("mahjong_core")
    rep = Replayer(data)
    size = rep.size
    X = np.zeros((4000, size), np.float32)
    M = np.zeros((4000, 81), bool)
    A = np.zeros(4000, np.int64)
    V = np.zeros(4000, np.float32)
    n = 0
    for r in range(len(walls)):
        n = rep.round(r, X, M, A, V, n)
    assert n > 50
    assert all(M[i, A[i]] for i in range(n))  # every target is legal where it was played


def test_fabricate_writes_a_bc_dataset(tmp_path):
    out = tmp_path / "fab.npz"
    info = fabricate("shape-light", games=6, out=str(out), seed=0, workers=1)
    assert info["games"] == 6
    with np.load(out) as z:
        assert {"walls", "meta", "fut", "rank", "acts", "off", "game"} <= set(z.files)
        assert z["off"][-1] == len(z["acts"])
        assert z["game"].max() == 5


def test_profiles_are_named_and_flawed():
    assert len(PROFILES) >= 8
    for name, (base, flaws) in PROFILES.items():
        assert name == name.lower() and " " not in name
        make(base)
        assert 0 < flaws.total() <= 5 or name == "heuristic-clone"


def test_every_profile_has_a_description():
    from mahjong_playground.train.teacher import DESCRIPTIONS

    assert set(DESCRIPTIONS) == set(PROFILES)


def test_export_stores_label_and_description(tmp_path):
    pytest.importorskip("torch")
    from mahjong_playground.train.model import PolicyNet, save_checkpoint
    from mahjong_playground.train.numpy_net import net_meta
    from mahjong_playground.train.teacher import export

    save_checkpoint(str(tmp_path / "x.pt"), PolicyNet())
    export("pusher", str(tmp_path / "x.pt"), str(tmp_path / "pusher.npz"))
    meta = net_meta(str(tmp_path / "pusher.npz"))
    assert meta["label"] == "Network: pusher"
    assert "Rarely folds" in meta["desc"] and "push 60%" in meta["desc"]
