"""Tenhou mjlog XML import, with complete walls from the shuffle seed (#129)."""

import re
from pathlib import Path

import pytest

from mahjong_playground.importers import ImportError_, import_tenhou6
from mahjong_playground.importers.mjlog import import_mjlog, mjlog_to_tenhou6

DATA = Path(__file__).parent / "data" / "mjlog"
FOUR = sorted(DATA.glob("*00a9*.xml"))
SEEDED = [p for p in FOUR if "<SHUFFLE" in p.read_text()]
OLD = DATA / "2009022011gm-00a9-0000-d7935c6d.xml"
SANMA = DATA / "2026122000gm-00b9-0000-39474e4c.xml"


@pytest.mark.parametrize("path", FOUR, ids=lambda p: p.stem)
def test_every_fixture_imports_without_warnings(path):
    r = import_mjlog(path.read_text())
    assert r.warnings == []
    assert len(r.log.rounds) == path.read_text().count("<INIT")
    assert len(r.names) == 4 and all(r.names)


@pytest.mark.parametrize("path", SEEDED, ids=lambda p: p.stem)
def test_seed_walls_are_complete(path):
    r = import_mjlog(path.read_text())
    assert r.known and all(all(k) for k in r.known)
    assert r.log.source["wall"] == "tenhou-seed"


@pytest.mark.parametrize("path", FOUR, ids=lambda p: p.stem)
def test_mjlog_matches_its_tenhou6_conversion(path):
    xml = path.read_text()
    record, _ = mjlog_to_tenhou6(xml)
    assert import_mjlog(xml).log.actions == import_tenhou6(record).log.actions


def test_seed_mismatch_is_refused():
    xml = SEEDED[0].read_text()
    m = re.search(r'hai0="(\d+),', xml)
    n = re.search(r'hai1="(\d+),', xml)
    a, b = m.group(1), n.group(1)
    xml = xml.replace(f'hai0="{a},', f'hai0="{b},', 1).replace(f'hai1="{b},', f'hai1="{a},', 1)
    with pytest.raises(ImportError_, match="shuffle seed"):
        import_mjlog(xml)


def test_old_log_without_shuffle_imports_partly_known():
    xml = OLD.read_text()
    assert "<SHUFFLE" not in xml
    record, seed = mjlog_to_tenhou6(xml)
    assert seed is None
    r = import_mjlog(xml)
    assert r.known == import_tenhou6(record).known
    assert not all(all(k) for k in r.known)
    assert r.log.source.get("wall") != "tenhou-seed"


def test_three_player_games_are_refused():
    with pytest.raises(ImportError_, match="three-player"):
        import_mjlog(SANMA.read_text())


def test_names_and_rules():
    r = import_mjlog(SEEDED[0].read_text(), ref=SEEDED[0].stem)  # the XML has no game id
    assert r.log.rules.aka and r.log.rules.game_length == "hanchan"
    assert r.log.source["format"] == "mjlog"
    assert r.log.source["ref"] == SEEDED[0].stem


def test_not_an_mjlog():
    with pytest.raises(ImportError_):
        import_mjlog("<html>nope</html>")


def test_cli_imports_mjlog_files(tmp_path):
    from mahjong_playground.importers.__main__ import main

    assert main([str(SEEDED[0]), "-o", str(tmp_path)]) == 0
    assert (tmp_path / f"{SEEDED[0].stem}.playground.json").exists()
    assert main([str(SANMA), "-o", str(tmp_path)]) == 1


def test_package_exports_import_mjlog():
    from mahjong_playground import importers

    assert importers.import_mjlog is import_mjlog


@pytest.mark.parametrize("damage", [
    lambda x: re.sub(r' hai0="[^"]*"', "", x, count=1),  # INIT without a hand
    lambda x: re.sub(r'(<AGARI[^>]*) sc="[^"]*"', r"\1", x, count=1),  # win without scores
    lambda x: re.sub(r"base64,[^\"]+", "base64,@@@notbase64", x),  # broken seed
    lambda x: x.replace('m="', 'm="x', 1),  # a call that is not a number
])  # fmt: skip
def test_damaged_mjlog_is_an_import_error(damage):
    xml = damage(SEEDED[0].read_text())
    with pytest.raises(ImportError_):
        import_mjlog(xml)


def test_damaged_mjlog_in_the_play_tab_is_a_400():
    from mahjong_playground.web.api import dispatch
    from mahjong_playground.web.server import Session

    xml = re.sub(r' hai0="[^"]*"', "", SEEDED[0].read_text(), count=1)
    status, obj = dispatch(Session(), None, "POST", "/api/replay/load", {}, {"mjlog": xml})
    assert status == 400 and obj["error"]
