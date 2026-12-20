"""Rule scenarios on hand-built walls (#41). Each test documents the hands it uses.

Wall layout: seat p's 13 tiles, then live draws in turn order (``draws``), see
``mahjong_playground.testing.make_wall``.
"""

import pytest

from mahjong_playground import CALL, ROUND_END, SELF, GameState, RuleConfig
from mahjong_playground.actions import (
    CHI_HIGH,
    CHI_LOW,
    CHI_MID,
    DAIMINKAN,
    KYUUSHU,
    PASS,
    PON,
    RIICHI,
    RON,
    SELF_KAN,
    TSUMO,
)
from mahjong_playground.engine import F_CALLED, F_RIICHI, RoundResult
from mahjong_playground.game import Game
from mahjong_playground.scoring import ANKAN, CHI
from mahjong_playground.scoring import DAIMINKAN as M_DAIMINKAN
from mahjong_playground.scoring import PON as M_PON
from mahjong_playground.testing import make_wall

M = lambda n: n - 1  # noqa: E731  tile type of n-man
P = lambda n: 9 + n - 1  # noqa: E731
S = lambda n: 18 + n - 1  # noqa: E731
Z = lambda n: 27 + n - 1  # noqa: E731

FAR_A = "2468m1357p2468s2z"  # far from tenpai
FAR_B = "1357m2468p1357s3z"


def new(hands, draws="", rules=None, **kw) -> GameState:
    g = GameState(rules or RuleConfig())
    g.new_round(wall=make_wall(hands=hands, draws=draws), **kw)
    return g


def can(g: GameState, p: int, a: int) -> bool:
    return bool(g.legal_actions(p) >> a & 1)


def tsumogiri(g: GameState, p: int) -> None:
    g.step(p, g._discard_action(g.drawn[p]))


# --- chi -------------------------------------------------------------------------


def test_chi_shapes_only_for_next_player():
    # seat1 holds 1245m: all three chi shapes on 3m; seat2 holds 12m but is not next
    g = new(["3m2468p2468s2345z", "1245m19p19s12345z", "12m79p2346s66z77z4z", "5789m5789p5789s3z"],
            draws="6z")  # fmt: skip
    g.step(0, M(3))
    assert g.phase == CALL and g.to_act() == [1]
    m = g.legal_actions(1)
    assert all(m >> a & 1 for a in (CHI_LOW, CHI_MID, CHI_HIGH, PASS))
    assert not m >> PON & 1
    g.step(1, CHI_MID)
    assert g.melds[1] == [(CHI, M(2), 3, False)]
    assert g.phase == SELF and g.turn == 1 and g.drawn[1] == -1
    assert g.discards[0][-1] & F_CALLED
    assert not can(g, 1, TSUMO) and not can(g, 1, RIICHI)


def test_chi_kuikae_forbids_suji_swap():
    # chi 3m with 45m: 3m and 6m may not be discarded right after
    g = new(["3m2468p2468s2345z", "456m19p19s123456z", FAR_B, "5789p5789s99m77z6z"],
            draws="6z")  # fmt: skip
    g.step(0, M(3))
    g.step(1, CHI_LOW)
    m = g.legal_actions(1)
    assert not m >> M(6) & 1 and not m >> M(3) & 1
    assert m >> P(1) & 1


def test_pon_beats_chi_and_jumps_turn():
    # seat1 can chi 3m (12m); seat3 can pon 3m (33m)
    g = new(["3m2468p2468s2345z", "12m19p19s1234567z", FAR_B, "33m5789p5789s679s"],
            draws="6z")  # fmt: skip
    g.step(0, M(3))
    assert set(g.to_act()) == {1, 3}
    g.step(1, CHI_HIGH)
    g.step(3, PON)
    assert g.melds[3] == [(M_PON, M(3), 1, False)] and g.melds[1] == []
    assert g.turn == 3 and g.phase == SELF
    assert not can(g, 3, M(3))  # kuikae: no discarding the ponned type


def test_chi_happens_when_pon_passes():
    g = new(["3m2468p2468s2345z", "12m19p19s1234567z", FAR_B, "33m5789p5789s679s"],
            draws="6z")  # fmt: skip
    g.step(0, M(3))
    g.step(3, PASS)
    g.step(1, CHI_HIGH)
    assert g.melds[1] == [(CHI, M(1), 3, False)] and g.turn == 1


def test_ron_beats_pon():
    # seat2 waits on 1z with ittsuu; seat3 can pon 1z
    g = new(["1z2468p2468s2345z", FAR_B, "123456789m123p1z", "11z5789p5789s679s"],
            draws="7z")  # fmt: skip
    g.step(0, Z(1))
    g.step(3, PON)
    g.step(2, RON)
    assert g.result.kind == "ron" and g.result.winners == (2,)


# --- kans --------------------------------------------------------------------------


def test_daiminkan_rinshan_and_late_kan_dora():
    g = new(["3m2468p2468s2345z", FAR_A, "333m5789p579s167z", "5789m5789p159s44z"], draws="7z")
    g.step(0, M(3))
    assert can(g, 2, DAIMINKAN) and set(g.to_act()) == {1, 2}  # seat1 could chi 3m
    g.step(2, DAIMINKAN)
    g.step(1, PASS)
    assert g.melds[2] == [(M_DAIMINKAN, M(3), 2, False)]
    assert g.kans == 1 and g.turn == 2 and g.phase == SELF
    assert g.drawn[2] == g.wall[122] and g.live_end == 121
    assert g.num_dora == 1  # open kan: kan dora after the discard
    tsumogiri(g, 2)
    assert g.num_dora == 2


def test_ankan_immediate_kan_dora():
    g = new(["3333m2468p2468s2z", FAR_A, "1579m1357p1357s4z", "5789m2468p159s44z"], draws="7z")
    assert can(g, 0, SELF_KAN + M(3))
    g.step(0, SELF_KAN + M(3))
    assert g.melds[0] == [(ANKAN, M(3), 0, False)]
    assert g.num_dora == 2 and g.drawn[0] == g.wall[122] and g.phase == SELF
    assert g.is_closed(0)


def _shouminkan_round():
    # seat1 pons dealer's 3m, later draws the 4th 3m. seat3 waits on 3m (12m penchan,
    # no yaku), so it can only win by chankan.
    hands = ["3m2468p2468s2345z", "3368m1379p1379s5z", "5799m135p5799s44z", "12m456789p123s11z"]
    g = new(hands, draws="7z" + "7z7z6z" + "3m")
    g.step(0, M(3))
    assert g.to_act() == [1]  # seat3 completes but has no yaku -> not offered
    g.step(1, PON)
    g.step(1, P(1))
    for p in (2, 3, 0):
        tsumogiri(g, p)
    assert g.turn == 1 and can(g, 1, SELF_KAN + M(3))
    g.step(1, SELF_KAN + M(3))
    return g


def test_chankan_ron():
    g = _shouminkan_round()
    assert g.phase == CALL and g.to_act() == [3]
    # the added kan has not taken effect while it can be robbed
    assert g.melds[1][0][0] == M_PON and g.kans == 0
    g.step(3, RON)
    assert (g.result.kind, g.result.winners, g.result.loser) == ("ron", (3,), 1)
    assert "Chankan" in g.result.hands[0]["yaku"]


def test_shouminkan_completes_after_pass():
    g = _shouminkan_round()
    g.step(3, PASS)
    assert g.kans == 1 and g.phase == SELF and g.turn == 1
    assert g.melds[1][0][0] == 4  # SHOUMINKAN
    assert g.drawn[1] == g.wall[122]


# --- riichi ------------------------------------------------------------------------

TENPAI_14 = "123456789m123p1z"  # + any draw: discard back to the 1z wait


def test_riichi_declaration_and_locked_hand():
    g = new([TENPAI_14, FAR_A, FAR_B, "5789m5789p159s44z"], draws="9s" + "6z6z6z" + "5z")
    assert can(g, 0, RIICHI)
    g.step(0, RIICHI)
    m = g.legal_actions(0)
    assert m == (1 << S(9)) | (1 << Z(1))  # only discards that keep tenpai
    g.step(0, S(9))
    assert g.discards[0][-1] & F_RIICHI
    assert g.riichi[0] and g.double_riichi[0] and g.ippatsu[0]
    assert g.scores[0] == 24000 and g.sticks == 1
    for p in (1, 2, 3):
        tsumogiri(g, p)
    assert g.legal_actions(0) == 1 << Z(5)  # tsumogiri only


def test_riichi_needs_points_and_tiles():
    g = new([TENPAI_14, FAR_A, FAR_B, "5789m5789p159s44z"], draws="9s",
            scores=[900, 33000, 33000, 33100])  # fmt: skip
    assert not can(g, 0, RIICHI)
    g = new([TENPAI_14, FAR_A, FAR_B, "5789m5789p159s44z"], draws="9s")
    g.live_pos = g.live_end - 3
    assert not can(g, 0, RIICHI)


def test_riichi_ippatsu_ron_and_payment():
    g = new([TENPAI_14, "1z1357m2468p1356s", FAR_A[:-2] + "6z", "5789m5789p159s44z"],
            draws="9s" + "7z")  # fmt: skip
    g.step(0, RIICHI)
    g.step(0, S(9))
    g.step(1, Z(1))  # seat1 discards its 1z from hand
    assert can(g, 0, RON)
    g.step(0, RON)
    r = g.result
    assert {"Double Riichi", "Ippatsu"} <= set(r.hands[0]["yaku"])
    main = r.hands[0]["cost"]["main"]
    assert r.deltas == (main + 1000, -main, 0, 0)
    assert g.scores == [25000 - 1000 + main + 1000, 25000 - main, 25000, 25000]
    assert g.sticks == 0


def test_riichi_discard_ronned_is_not_accepted():
    g = new([TENPAI_14, "123456789s456p9s", FAR_A, FAR_B],
            draws="9s")  # fmt: skip
    g.step(0, RIICHI)
    g.step(0, S(9))  # seat1 waits on 9s (ittsuu)
    g.step(1, RON)
    assert g.result.winners == (1,)
    assert g.sticks == 0 and g.result.deltas[0] == -g.result.hands[0]["cost"]["main"]


# --- furiten / yaku ------------------------------------------------------------------

HAKU_WAIT = "23m456p123s555z99s"  # waits 1m / 4m, yaku: haku


def test_permanent_furiten_blocks_ron():
    g = new([FAR_A, HAKU_WAIT, "19m789p789s666z44z", "5678m2345p3456s3z"],
            draws="7z" + "4m" + "1z")  # fmt: skip
    tsumogiri(g, 0)
    assert can(g, 1, TSUMO)  # menzen tsumo + haku
    tsumogiri(g, 1)  # throw away the winning 4m -> furiten
    g.step(2, M(1))
    assert g.phase == SELF and g.turn == 3  # no ron offered to seat1
    assert g.temp_furiten[1]


def test_temporary_furiten_clears_after_own_discard():
    g = new([FAR_A, HAKU_WAIT, "1m789p789s666z44z9m", "1m5678m234p3456s3z"],
            draws="7z7z6z5z1z1z")  # fmt: skip
    tsumogiri(g, 0)
    tsumogiri(g, 1)
    g.step(2, M(1))
    assert can(g, 1, RON)
    g.step(1, PASS)
    assert g.temp_furiten[1]
    assert g.turn == 3
    g.step(3, M(1))  # same go-around: still furiten
    assert g.phase == SELF and g.turn == 0
    assert g.temp_furiten[1]
    tsumogiri(g, 0)
    assert g.turn == 1 and g.temp_furiten[1]  # cleared only by seat1's own discard
    tsumogiri(g, 1)
    assert not g.temp_furiten[1]


def test_no_yaku_no_ron():
    # 23m 456789p 123s 11z: no yaku on ron (east pair is not pinfu)
    g = new(["1m2468p2468s2345z", "23m456789p123s11z", FAR_B, "5789m5789p159s44z"], draws="7z")
    g.step(0, M(1))
    assert not can(g, 1, RON) and can(g, 1, CHI_LOW)  # completes, but no yaku
    g.step(1, PASS)
    assert g.temp_furiten[1]


# --- payments and draws ---------------------------------------------------------------


def test_ron_payment_with_honba_and_sticks():
    g = new([FAR_A[:-2] + "1z", TENPAI_14, FAR_B, "5789m5789p159s44z"], draws="7z",
            honba=2, sticks=1)  # fmt: skip
    g.step(0, Z(1))
    g.step(1, RON)
    main = g.result.hands[0]["cost"]["main"]
    assert g.result.deltas == (-(main + 600), main + 600 + 1000, 0, 0)


def test_non_dealer_tsumo_split():
    g = new([FAR_A, TENPAI_14, FAR_B, "5789m5789p159s44z"], draws="7z" + "1z")
    tsumogiri(g, 0)
    g.step(1, TSUMO)
    c = g.result.hands[0]["cost"]
    d = g.result.deltas
    assert d[0] == -c["main"] and d[2] == d[3] == -c["additional"]
    assert sum(d) == 0 and d[1] > 0


def test_exhaustive_draw_noten_payments():
    hands = [FAR_A, TENPAI_14, FAR_B, "189m189p189s4567z"]
    g = new(hands)
    while g.phase != ROUND_END:
        p = g.to_act()[0]
        if g.phase == CALL:
            g.step(p, PASS)
        else:
            tsumogiri(g, p)
    if g.result.kind == "ryuukyoku":
        assert g.result.tenpai == (1,)
        assert g.result.deltas == (-1000, 3000, -1000, -1000)
        assert not g.result.renchan


def test_nagashi_mangan():
    g = GameState()
    g.new_round(wall=make_wall(hands=[FAR_A, FAR_B, FAR_A, FAR_B]))
    g.discards[0] = [Z(1)] * 3  # all terminals/honors, never called
    g.discards[1] = [M(5)]
    g.discards[2] = [M(5)]
    g.discards[3] = [M(5)]
    g._exhaustive_draw()
    assert g.result.kind == "nagashi_mangan" and g.result.winners == (0,)
    assert g.result.deltas == (12000, -4000, -4000, -4000)


def test_kyuushu_kyuuhai():
    g = new(["19m19p19s123z56m", FAR_A, FAR_B, "5789m5789p159s44z"],
            draws="7z")  # fmt: skip
    assert can(g, 0, KYUUSHU)
    g.step(0, KYUUSHU)
    assert g.result.kind == "kyuushu" and g.result.renchan


def test_suufon_renda():
    hands = ["1z2468m1357p2468s", "1z1357m2468p1357s", "1z99m99p99s3344z56z", "1z2468m1357p2468s"]
    g = new(hands, draws="7z7z7z6z")
    for p in range(4):
        g.step(p, Z(1))
    assert g.result.kind == "suufon_renda"


def test_abortive_draws_can_be_disabled():
    g = new(["19m19p19s123z56m", FAR_A, FAR_B, "5789m5789p159s44z"], draws="7z",
            rules=RuleConfig(abortive_draws=False))  # fmt: skip
    assert not can(g, 0, KYUUSHU)


# --- game progression -----------------------------------------------------------------


def _finish(g: Game, kind="ron", winners=(1,), renchan=False, deltas=(0, 0, 0, 0)):
    for p in range(4):
        g.state.scores[p] += deltas[p]
    g._finish_round(RoundResult(kind, winners, 0, 0, deltas, renchan=renchan))


def test_dealer_rotation_and_honba():
    g = Game(seed=1)
    _finish(g, "ron", (1,), renchan=False)
    assert (g.round_wind, g.kyoku, g.honba) == (0, 1, 0)
    _finish(g, "tsumo", (1,), renchan=True)
    assert (g.kyoku, g.honba) == (1, 1)
    _finish(g, "ryuukyoku", (), renchan=False)
    assert (g.kyoku, g.honba) == (2, 2)
    _finish(g, "kyuushu", (), renchan=True)
    assert (g.kyoku, g.honba) == (2, 3)
    assert g.state.dealer == 2 and g.state.honba == 3


def test_hanchan_ends_after_south_4_and_ranks():
    g = Game(seed=1)
    for _ in range(7):
        _finish(g)
    assert (g.round_wind, g.kyoku) == (1, 3) and not g.over
    _finish(g, deltas=(-8000, 12000, 0, -4000))
    assert g.over
    assert g.ranking == [1, 2, 3, 0]
    assert sum(g.final_points) == pytest.approx(0)
    assert g.final_points[1] == pytest.approx(37 - 30 + 20 + 20)


def test_west_extension_when_nobody_reaches_target():
    g = Game(seed=1)
    for _ in range(8):
        _finish(g)  # all scores stay at 25000 < 30000
    assert not g.over and (g.round_wind, g.kyoku) == (2, 0)
    _finish(g, deltas=(0, 6000, -6000, 0))
    assert g.over


def test_bust_ends_game():
    g = Game(seed=1)
    _finish(g, deltas=(-26000, 26000, 0, 0))
    assert g.over


def test_tonpuusen_length():
    g = Game(RuleConfig(game_length="tonpuusen"), seed=1)
    for _ in range(3):
        _finish(g)
    _finish(g, deltas=(0, 6000, -6000, 0))
    assert g.over and len(g.history) == 4


def test_full_random_games_conserve_points():
    import random

    from mahjong_playground.actions import mask_to_list

    rng = random.Random(3)
    for seed in range(3):
        g = Game(seed=seed)
        while not g.over:
            p = g.to_act()[0]
            g.step(p, rng.choice(mask_to_list(g.legal_actions(p))))
            assert sum(g.state.scores) + 1000 * g.state.sticks == 100000
        assert sum(g.scores) == 100000


# --- review regressions ------------------------------------------------------------------


def test_no_double_yakuman_for_13_sided_kokushi():
    g = new(["1m2468p2468s2345z", "19m19p19s1234567z", FAR_B, "5789m5789p159s44z"],
            draws="7z")  # fmt: skip
    g.step(0, M(1))
    g.step(1, RON)
    assert g.result.deltas[1] == 32000


def test_no_calls_on_discard_after_fourth_kan():
    g = new(["3m2468p2468s2345z", "12m19p19s1234567z", FAR_B, "33m5789p5789s679s"],
            draws="6z")  # fmt: skip
    g.kans, g.kan_owners = 4, [0, 0, 0, 1]
    g.step(0, M(3))  # seat3 could pon, seat1 could chi: neither is offered
    assert g.result.kind == "suukaikan"


KOKUSHI_WAIT_1M = "99m19p19s1234567z"


@pytest.mark.parametrize("allowed", [False, True])
def test_kokushi_chankan_on_ankan_is_configurable(allowed):
    g = new(["1111m2468p2468s2z", KOKUSHI_WAIT_1M, "2468m357p2468s34z", "5789m5789p159s44z"],
            draws="6z", rules=RuleConfig(kokushi_chankan_ankan=allowed))  # fmt: skip
    g.step(0, SELF_KAN + M(1))
    if allowed:
        assert g.to_act() == [1] and can(g, 1, RON)
    else:
        assert g.phase == SELF and g.turn == 0 and g.drawn[0] == g.wall[122]


def test_extension_dealer_renchan_continues_unless_dealer_leads():
    g = Game(seed=1)
    for _ in range(8):
        _finish(g)
    assert (g.round_wind, g.kyoku) == (2, 0)
    _finish(g, "ryuukyoku", (), renchan=True, deltas=(-1000, 6000, -3000, -2000))
    assert not g.over  # seat1 has 31000 but the dealer (seat0) keeps playing


@pytest.mark.parametrize("yame", [True, False])
def test_all_last_agari_yame(yame):
    g = Game(RuleConfig(agari_yame=yame), seed=1)
    for _ in range(7):
        _finish(g)
    assert (g.round_wind, g.kyoku) == (1, 3)
    _finish(g, "tsumo", (3,), renchan=True, deltas=(-2000, -2000, -2000, 6000))
    assert g.over == yame
