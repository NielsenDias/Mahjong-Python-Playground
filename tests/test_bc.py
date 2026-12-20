"""mjai import and behaviour cloning (#82)."""

from pathlib import Path

import numpy as np
import pytest

from mahjong_playground import native
from mahjong_playground.game import Game
from mahjong_playground.importers.mjai import code, import_mjai
from mahjong_playground.importers.tenhou6 import ImportError_

SAMPLE = Path(__file__).parent / "data" / "mjai" / "houou_kans.mjson"


def test_tile_codes():
    assert code("1m") == 11 and code("9s") == 39 and code("5pr") == 52
    assert [code(x) for x in "ESWNPFC"] == [41, 42, 43, 44, 45, 46, 47]
    with pytest.raises(ImportError_):
        code("0m")


def test_import_houou_game_replays_exactly():
    text = SAMPLE.read_text()
    r = import_mjai(text)
    assert not r.warnings
    assert len(r.bounds) == len(r.log.rounds) > 1
    assert r.final_scores and sorted(r.ranking) == [0, 1, 2, 3]
    game = Game(r.log.rules, 0, rounds=r.log.rounds)
    for packed in r.log.actions:
        game.step(packed >> 7, packed & 127)
    assert game.over and list(game.scores) == r.final_scores


def test_import_rejects_garbage():
    with pytest.raises(ImportError_):
        import_mjai('{"type":"start_game"}\n{"type":"end_game"}\n')


@pytest.mark.skipif(not native.available(), reason="C++ core not built")
def test_prepare_replay_and_train(tmp_path):
    torch = pytest.importorskip("torch")
    from mahjong_playground.train import bc
    from mahjong_playground.train.model import load_checkpoint

    out = tmp_path / "d.npz"
    info = bc.prepare([str(SAMPLE), str(SAMPLE)], str(out), workers=1)
    assert info["games"] == 2
    data = bc._load(str(out))
    rep = bc.Replayer(data)
    n_rounds = len(data["walls"])
    X = np.zeros((5000, rep.size), np.float32)
    M = np.zeros((5000, 81), bool)
    A = np.zeros(5000, np.int64)
    V = np.zeros(5000, np.float32)
    n = 0
    for r in range(n_rounds):
        n = rep.round(r, X, M, A, V, n)
    assert n > 50
    assert M[np.arange(n), A[:n]].all()  # every human action was legal
    assert (M[:n].sum(1) > 1).all()  # forced moves are skipped

    best = bc.train(str(out), str(tmp_path / "run"), steps=4, batch=32, channels=8, blocks=1,
                    hidden=16, workers=0, threads=1, buffer=256, val_games=0.5,
                    val_size=500, eval_every=2)  # fmt: skip
    assert 0.0 <= best["acc"] <= 1.0
    model, meta = load_checkpoint(str(tmp_path / "run" / "best.pt"))
    assert meta["update"] == 0  # PPO --resume starts counting from zero
    assert isinstance(model, torch.nn.Module)
