"""Tenhou walls rebuilt from the mjlog shuffle seed (#129)."""

import re
from pathlib import Path

import pytest

from mahjong_playground.engine import DORA_INDICATORS, RINSHAN, URA_INDICATORS
from mahjong_playground.importers.tenhou_wall import _MT, seed_walls, yama_to_engine

DATA = Path(__file__).parent / "data" / "mjlog"
SEEDED = sorted(p for p in DATA.glob("*00a9*.xml") if "<SHUFFLE" in p.read_text())


def _seed(xml: str) -> str:
    return re.search(r'<SHUFFLE seed="mt19937ar-sha512-n288-base64,([^"]+)"', xml).group(1)


def _inits(xml: str) -> list[dict]:
    out = []
    for m in re.finditer(r"<INIT ([^>]*)/>", xml):
        a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        hai = [sorted(int(x) for x in a[f"hai{p}"].split(",")) for p in range(4)]
        seed = [int(x) for x in a["seed"].split(",")]
        out.append({"seed": seed, "oya": int(a["oya"]), "hai": hai})
    return out


def test_mt19937_reference():
    # mt19937ar.c reference: init_by_array({0x123, 0x234, 0x345, 0x456}) -> 1067595299 first
    assert _MT([0x123, 0x234, 0x345, 0x456]).next() == 1067595299


def test_fixtures_have_seeds():
    assert len(SEEDED) >= 4


@pytest.mark.parametrize("path", SEEDED, ids=lambda p: p.stem)
def test_seed_rebuilds_every_dealt_hand(path):
    xml = path.read_text()
    inits = _inits(xml)
    walls = seed_walls(_seed(xml), len(inits))
    for (yama, dice), ini in zip(walls, inits, strict=True):
        wall = yama_to_engine(yama, ini["oya"])
        assert sorted(wall) == list(range(136))
        for p in range(4):
            assert sorted(wall[13 * p : 13 * p + 13]) == ini["hai"][p]
        assert list(dice) == ini["seed"][3:5]
        assert yama[5] == ini["seed"][5] == wall[DORA_INDICATORS[0]]
        assert wall[URA_INDICATORS[0]] == yama[4]
        assert wall[52] == yama[83]  # the dealer's first draw


@pytest.mark.parametrize("path", SEEDED, ids=lambda p: p.stem)
def test_rinshan_order_matches_recorded_kans(path):
    """The tile drawn right after each kan is the next rinshan tile of the seed wall."""
    xml = path.read_text()
    inits = _inits(xml)
    walls = iter(seed_walls(_seed(xml), len(inits)))
    tags = re.findall(r"<(\w+)([^>]*)/>", xml)
    wall, kans, checked = None, 0, 0
    for i, (tag, attrs) in enumerate(tags):
        if tag == "INIT":
            yama, _ = next(walls)
            wall = yama_to_engine(yama, int(re.search(r'oya="(\d)"', attrs).group(1)))
            kans = 0
        elif tag == "N":
            m = int(re.search(r'm="(\d+)"', attrs).group(1))
            if m & 4 or (m & 8):  # chi / pon: no rinshan draw
                continue
            nxt = [t for t, _ in tags[i + 1 : i + 4] if t != "DORA"]
            if not nxt or nxt[0][0] not in "TUVW":  # robbed kan (chankan): no draw
                continue
            assert int(nxt[0][1:]) == wall[RINSHAN[kans]]
            kans += 1
            checked += 1
    if "72e2adcd" in path.name or "39648019" in path.name:
        assert checked > 0
