"""tenhou.net/6 import (#68): real records replay through the engine with matching results."""

import json
from pathlib import Path

import pytest

from mahjong_playground.importers import ImportError_, import_tenhou6
from mahjong_playground.importers.__main__ import main as import_main
from mahjong_playground.importers.tenhou6 import parse_discard_str, parse_take_call, tile_type
from mahjong_playground.log import GameLog

DATA = Path(__file__).parent / "data" / "tenhou6"
RECORDS = sorted(DATA.glob("*.json"))


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_tile_codes():
    assert tile_type(11) == (0, False)
    assert tile_type(29) == (17, False)
    assert tile_type(41) == (27, False) and tile_type(47) == (33, False)
    assert (
        tile_type(51) == (4, True) and tile_type(52) == (13, True) and tile_type(53) == (22, True)
    )
    for bad in (10, 20, 48, 54, 60):
        with pytest.raises(ImportError_):
            tile_type(bad)


def test_call_strings():
    c = parse_take_call("c275226")
    assert (c.kind, c.src, c.called, c.tiles) == ("chi", 3, 27, [27, 52, 26])
    assert parse_take_call("p414141").src == 3
    p = parse_take_call("47p4747")
    assert (p.kind, p.src, p.called) == ("pon", 2, 47)
    assert parse_take_call("4141p41").src == 1
    m = parse_take_call("393939m39")
    assert (m.kind, m.src) == ("daiminkan", 1)
    assert parse_discard_str("r60").called == 60
    assert parse_discard_str("131313a13").kind == "ankan"
    assert parse_discard_str("15k151515").kind == "kakan"
    with pytest.raises(ImportError_):
        parse_take_call("x111111")


@pytest.mark.parametrize("path", RECORDS, ids=[p.stem for p in RECORDS])
def test_real_records_replay(path):
    record = _load(path)
    res = import_tenhou6(record)
    assert res.warnings == []  # engine results equal the record's score changes
    game = res.log.replay()
    assert len(game.history) == len(record["log"])
    for (_, _, _, r), rnd in zip(game.history, record["log"], strict=True):
        result = rnd[-1]
        if result[0] == "和了":
            winners = {det[0] for det in result[2::2]}
            assert r.kind in ("tsumo", "ron") and set(r.winners) == winners
        else:
            assert r.kind not in ("tsumo", "ron")
    # the log survives JSON and replays identically
    again = GameLog.from_json(res.log.to_json()).replay()
    assert again.scores == game.scores and len(again.history) == len(game.history)


def test_special_endings():
    def kinds(name):
        game = import_tenhou6(_load(DATA / f"{name}.json")).log.replay()
        return [h[3].kind for h in game.history]

    assert "kyuushu" in kinds("kyushukyuhai")
    assert kinds("double_ron") == ["ron"]
    assert kinds("four_reach")[-1] in ("suucha_riichi", "ron", "tsumo")


def test_rules_inferred():
    rec = _load(DATA / "ranked_game.json")
    rules = import_tenhou6(rec).log.rules
    assert rules.aka and rules.game_length == "hanchan"
    rec["rule"] = {"disp": "東喰", "aka": 0}
    assert import_tenhou6(rec).log.rules.game_length == "tonpuusen"
    rec["rule"] = {"disp": "三南喰赤"}
    with pytest.raises(ImportError_, match="three-player"):
        import_tenhou6(rec)


def test_malformed_records():
    with pytest.raises(ImportError_):
        import_tenhou6({"name": ["a", "b", "c", "d"]})
    rec = _load(DATA / "chankan.json")
    rec["log"][0][5] = rec["log"][0][5][:-3]  # drop seat 0's last draws
    with pytest.raises(ImportError_, match="round"):
        import_tenhou6(rec)


def test_cli_and_gui(tmp_path):
    assert import_main([str(DATA / "rinshan.json"), "-o", str(tmp_path)]) == 0
    out = tmp_path / "rinshan.playground.json"
    assert GameLog.load(str(out)).replay().history

    from mahjong_playground.web.server import Session

    s = Session()
    s.load_replay(_load(DATA / "rinshan.json"))
    s.seek(10**6)
    view = s.view()
    assert view["mode"] == "replay" and view["index"] == view["length"] > 0


@pytest.mark.parametrize("path", RECORDS, ids=[p.stem for p in RECORDS])
def test_known_mask_matches_what_the_record_shows(path):
    record = _load(path)
    res = import_tenhou6(record)
    assert len(res.known) == len(record["log"])
    for known, rnd in zip(res.known, record["log"], strict=True):
        assert len(known) == 136 and all(known[:52])  # starting hands
        assert known[126]  # first dora indicator
        n_draws = sum(isinstance(t, int) for p in range(4) for t in rnd[5 + 3 * p])
        assert sum(known[52:126]) == n_draws  # live + rinshan draws
        assert sum(known[127::2]) == len(rnd[3])  # ura indicators shown
