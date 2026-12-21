"""Every Elo World bot has a long description of the rules it plays by."""

import pytest

from mahjong_playground.arena import BOTS
from mahjong_playground.arena.descriptions import DESCRIPTIONS, describe

TIERS = sorted({s.tier for s in BOTS.values()})


@pytest.mark.parametrize("tier", TIERS)
def test_every_bot_described(tier):
    for name, spec in BOTS.items():
        if spec.tier != tier:
            continue
        text = DESCRIPTIONS.get(name, "")
        assert len(text.split()) >= 60, f"{name}: {len(text.split())} words"


def test_no_unknown_names():
    assert set(DESCRIPTIONS) <= set(BOTS)


def test_describe_falls_back_to_one_liner():
    assert describe("random") == DESCRIPTIONS["random"]
    missing = next((n for n in BOTS if n not in DESCRIPTIONS), None)
    if missing:
        assert describe(missing) == BOTS[missing].desc
