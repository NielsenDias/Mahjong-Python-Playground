"""Mahjong Soul records saved by the userscript (#129, #132).

``data/majsoul/east_overtime.json`` is a real East-only game that went into South 1
(nobody reached 30,000), with names, account ids and the replay id anonymised."""

import base64
import json
from pathlib import Path

import pytest

from mahjong_playground.importers import ImportError_
from mahjong_playground.importers.majsoul import import_majsoul, read_raw

FIXTURE = Path(__file__).parent / "data/majsoul/east_overtime.json"


def _record():
    return json.loads(FIXTURE.read_text())


def test_imports_a_real_game_with_full_walls():
    r = import_majsoul(_record())
    assert r.warnings == []
    assert r.names == ["Player 1", "Player 2", "Player 3", "Player 4"]
    gl = r.log
    assert gl.source["format"] == "majsoul" and gl.source["wall"] == "paishan"
    assert gl.rules.game_length == "tonpuusen" and gl.rules.aka
    assert len(gl.rounds) == 5 and all(all(k) for k in r.known)
    game = gl.replay()
    assert game.over and len(game.history) == 5
    assert (game.round_wind, game.kyoku) == (1, 0)  # the overtime round, South 1
    assert sum(game.scores) == 100000


def test_rounds_match_their_hashes():
    rounds = read_raw(_record())["rounds"]
    assert len(rounds) == 5 and all(r["hash_ok"] for r in rounds)


def test_a_changed_wall_is_rejected():
    rec = _record()
    raw = base64.b64decode(rec["response"])
    i = raw.index(b"6p5s3s9m")  # the first round's wall string
    rec["response"] = base64.b64encode(raw[:i] + b"5s6p" + raw[i + 4 :]).decode()
    with pytest.raises(ImportError_, match="hash"):
        import_majsoul(rec)


@pytest.mark.parametrize("bad", [{"format": "majsoul-raw"}, {"format": "majsoul-raw",
                                                             "response": "AAAA"}])  # fmt: skip
def test_damaged_files_fail_cleanly(bad):
    with pytest.raises(ImportError_):
        import_majsoul(bad)


def test_command_line_import(tmp_path, capsys):
    from mahjong_playground.importers.__main__ import main

    assert main([str(FIXTURE), "-o", str(tmp_path)]) == 0
    assert "5 rounds" in capsys.readouterr().out
    assert (tmp_path / "east_overtime.playground.json").exists()
