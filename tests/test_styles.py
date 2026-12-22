"""Style groups and the seat filter for fine-tuned networks (network ladder)."""

import numpy as np
import pytest

pytest.importorskip("mahjong_core")

from mahjong_playground.train.bc import Replayer, write_dataset  # noqa: E402
from mahjong_playground.train.styles import (  # noqa: E402
    STYLES,
    player_dataset,
    seat_game_features,
    select,
    subset,
)
from mahjong_playground.train.teacher import fabricate  # noqa: E402


def _data(path):
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def _decisions(data, rounds):
    rep = Replayer(data)
    X = np.zeros((20000, rep.size), np.float32)
    M = np.zeros((20000, 81), bool)
    A = np.zeros(20000, np.int64)
    V = np.zeros(20000, np.float32)
    n = 0
    for r in rounds:
        n = rep.round(r, X, M, A, V, n)
    return n


@pytest.fixture(scope="module")
def fab(tmp_path_factory):
    d = tmp_path_factory.mktemp("fab")
    out = {}
    for prof in ("call-happy", "chicken", "pusher", "dama-lover", "shape-light"):
        fabricate(prof, games=12, out=str(d / f"{prof}.npz"), seed=1, workers=1)
        out[prof] = _data(d / f"{prof}.npz")
    return out


def test_learn_mask_keeps_only_the_chosen_seats(fab):
    data = dict(fab["shape-light"])
    rounds = range(len(data["walls"]))
    every = _decisions(data, rounds)
    data["learn"] = np.full(len(data["walls"]), 0b0001, np.uint8)
    one = _decisions(data, rounds)
    data["learn"][:] = 0
    assert 0 < one < every / 2 and _decisions(data, rounds) == 0


def _rates(data):
    f = seat_game_features(data)
    c = f["call_taken"].sum() / max(1, f["call_opp"].sum())
    r = f["riichi_taken"].sum() / max(1, f["riichi_opp"].sum())
    p = f["pushed"].sum() / max(1, f["push_opp"].sum())
    return c, r, p


def test_features_see_the_teachers_tendencies(fab):
    calls, _, _ = _rates(fab["call-happy"])
    calls0, riichi0, push0 = _rates(fab["shape-light"])
    _, riichi_dama, _ = _rates(fab["dama-lover"])
    _, _, push_chicken = _rates(fab["chicken"])
    _, _, push_pusher = _rates(fab["pusher"])
    assert calls > calls0
    assert riichi_dama < riichi0
    assert push_pusher > push_chicken


def test_features_are_per_game_and_seat(fab):
    data = fab["shape-light"]
    f = seat_game_features(data)
    assert f["call_opp"].shape == (int(data["game"][-1]) + 1, 4)


def test_select_picks_seat_games_on_the_style_axes():
    feats = {
        k: np.zeros((4, 4), np.int32)
        for k in ("call_opp", "call_taken", "riichi_opp", "riichi_taken", "push_opp", "pushed")
    }
    feats["call_opp"][:] = 10
    feats["call_taken"][:] = [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 0], [1, 2, 3, 4]]
    masks = select(feats, {"calls": "hi"}, frac=0.25)
    chosen = {(g, p) for g in range(4) for p in range(4) if masks[g] >> p & 1}
    assert chosen == {(1, 3), (2, 0), (2, 1), (2, 2)}  # the top quarter by call rate
    lo = select(feats, {"calls": "lo"}, frac=0.25)
    assert lo[0] & 1 and lo[2] >> 3 & 1  # call rate 0 is in the bottom quarter


def test_styles_are_a_dozen_named_groups():
    assert 10 <= len(STYLES) <= 14
    for name, s in STYLES.items():
        assert name.startswith("style-") and s["label"] and s["desc"] and s["axes"]


def test_subset_keeps_rounds_of_chosen_games_with_their_seats(fab, tmp_path):
    data = fab["shape-light"]
    games = int(data["game"][-1]) + 1
    masks = np.zeros(games, np.uint8)
    masks[2] = 0b0100
    masks[5] = 0b0011
    out = tmp_path / "s.npz"
    info = subset(data, masks, str(out))
    sub = _data(out)
    assert info["games"] == 2
    assert set(np.unique(sub["learn"]).tolist()) == {0b0100, 0b0011}
    assert sub["off"][-1] == len(sub["acts"])
    assert _decisions(sub, range(len(sub["walls"]))) > 0


def test_player_dataset_from_a_written_game(tmp_path):
    from mahjong_playground.exporters import export_tenhou6
    from mahjong_playground.runner import play_game
    from mahjong_playground.train.teacher import teachers

    _, log = play_game(teachers("shape-light", 3), seed=3)
    rec = export_tenhou6(log)
    out = tmp_path / "me.npz"
    info = player_dataset([(rec, 2)], str(out))
    data = _data(out)
    assert info["games"] == 1 and set(np.unique(data["learn"]).tolist()) == {0b0100}
    assert _decisions(data, range(len(data["walls"]))) > 0


def test_write_dataset_keeps_learn_masks(tmp_path, fab):
    data = fab["shape-light"]
    one = (data["walls"][:2], data["meta"][:2], data["fut"][:2], data["rank"][:2],
           np.diff(data["off"][:3]), data["acts"][: data["off"][2]])  # fmt: skip
    write_dataset([one], str(tmp_path / "w.npz"), learn=[np.array([1, 2], np.uint8)])
    assert _data(tmp_path / "w.npz")["learn"].tolist() == [1, 2]
