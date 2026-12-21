"""The 'plus' rules (#125): kabe danger, mawashi, lookahead, placement."""

from types import SimpleNamespace

import pytest

from mahjong_playground import native
from mahjong_playground.arena import make
from mahjong_playground.arena.bots.plus import SAFE, BookLookahead, BookPlacement, kabe_danger
from mahjong_playground.config import RuleConfig
from mahjong_playground.hand import shanten
from mahjong_playground.runner import Table


def _obs(pond, dora_indicator=33 * 4):  # 7z indicator -> 5z dora, out of the way
    return SimpleNamespace(discards=[[], pond, [], []], dora_indicators=[dora_indicator])


def test_genbutsu_is_safe():
    assert kabe_danger(_obs([4]), 4, [1], [4] * 34) == 0


def test_middle_tile_danger_drops_with_suji():
    full = [4] * 34
    assert kabe_danger(_obs([]), 4, [1], full) == 10  # 5m: two open ryanmen sides
    assert kabe_danger(_obs([1]), 4, [1], full) == 6  # 2m out: one side left
    assert kabe_danger(_obs([1, 7]), 4, [1], full) == 2  # 2m and 8m: only kanchan etc.


def test_kabe_and_one_chance():
    unseen = [4] * 34
    unseen[2] = 0  # every 3m visible: 4m can't be the wait of 23m
    assert kabe_danger(_obs([]), 3, [1], unseen) == 6
    unseen[4] = 1  # one 5m left: 56m is a one-chance shape
    assert kabe_danger(_obs([]), 3, [1], unseen) == 5


def test_honors_by_copies_left_and_dora_costs_more():
    unseen = [4] * 34
    unseen[27] = 1
    assert kabe_danger(_obs([]), 27, [1], unseen) == 1
    assert kabe_danger(_obs([]), 28, [1], unseen) == 3
    assert kabe_danger(_obs([], dora_indicator=3 * 4), 4, [1], unseen) == 12  # 5m dora


def test_mawashi_treats_suji_level_tiles_as_safe():
    bot = make("book-mawashi")
    unseen = [4] * 34
    assert SAFE == 2
    assert bot._danger(_obs([3]), 0, [1], unseen) == 0  # suji 1m (base danger 2): safe
    assert bot._danger(_obs([]), 4, [1], unseen) == 10  # live 5m stays dangerous


def test_placement_standing():
    bot = BookPlacement()
    bot.reset(0, RuleConfig())
    o = SimpleNamespace(player=0, round_wind=1, dealer=3, scores=[34000, 29000, 20000, 17000])
    assert bot._standing(o) == "lead"
    o.scores = [15000, 29000, 30000, 26000]
    assert bot._standing(o) == "last"
    o.round_wind = 0
    assert bot._standing(o) == ""


class _Recorder(BookLookahead):
    """Checks every own discard keeps the lowest shanten available."""

    def act(self, obs, mask):
        a = super().act(obs, mask)
        if a < 37 and obs.phase != 1 and not obs.riichi[obs.player]:
            needed = 4 - len(obs.melds[obs.player])
            t = a if a < 34 else (4, 13, 22)[a - 34]
            opts = [x for x in range(34) if obs.counts[x] and mask >> x & 1]
            sh = {}
            for x in opts + [t]:
                c = obs.counts[:]
                c[x] -= 1
                sh[x] = shanten(c, None, needed)
            if not self._defending(obs, self._threats(obs), shanten(obs.counts, None, needed)):
                self.checked += 1
                assert sh[t] == min(sh.values())
        return a


@pytest.mark.skipif(not native.available(), reason="needs the C++ core")
def test_lookahead_never_trades_speed():
    rec = _Recorder()
    rec.checked = 0
    agents = [rec, make("heuristic"), make("riichi-book-one"), make("heuristic")]
    Table(agents, RuleConfig(game_length="tonpuusen"), 7).play()
    assert rec.checked > 20


def test_mawashi_checks_each_threat_on_its_own():
    # 1z: genbutsu against seat 1, three copies unseen against seat 2 (danger 3 > SAFE)
    bot = make("book-mawashi")
    unseen = [4] * 34
    unseen[27] = 3
    obs = SimpleNamespace(discards=[[], [27], [], []], dora_indicators=[33 * 4])
    assert bot._danger(obs, 27, [1, 2], unseen) == 3  # summed it would pass as 3 <= 2 * SAFE
