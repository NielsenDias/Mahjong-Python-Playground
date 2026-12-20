import random

import pytest

from mahjong_playground import CALL, ROUND_END, SELF, GameState, RuleConfig, mask_to_list
from mahjong_playground.actions import DISCARD_AKA, NUM_ACTIONS, PASS, RON, TSUMO
from mahjong_playground.engine import F_CALLED, F_RED, F_TSUMOGIRI, W_CHANKAN
from mahjong_playground.rng import SplitMix64
from mahjong_playground.scoring import meld_types
from mahjong_playground.testing import make_wall
from mahjong_playground.tiles import parse_tiles

PINNED_SHUFFLE_42 = [48, 85, 102, 79, 134, 109, 81, 116]


def type_totals(g: GameState) -> list[int]:
    """Count of each tile type across hands, discards and undrawn wall."""
    tot = [0] * 34
    for c in g.counts:
        for t in range(34):
            tot[t] += c[t]
    for d in g.discards:
        for f in d:
            tot[f & 63] += 1
    for melds in g.melds:
        for kind, t, _rel, _red in melds:
            for u in meld_types(kind, t):
                tot[u] += 1
    # called tiles are counted in both the discard pond and the meld
    for d in g.discards:
        for f in d:
            if f & F_CALLED:
                tot[f & 63] -= 1
    # undrawn live wall and unused rinshan tiles
    for tid in g.wall[g.live_pos : g.live_end]:
        tot[tid >> 2] += 1
    for tid in g.wall[122 + g.kans : 136]:
        tot[tid >> 2] += 1
    for tid in g.wall[g.live_end : 122]:  # live tiles moved to the dead wall by kans
        tot[tid >> 2] += 1
    if g.window == W_CHANKAN and g.phase != SELF:  # added-kan tile waiting to be robbed
        tot[g.window_tile] += 1
    return tot


def snapshot(g: GameState):
    return (
        g.rng.state, g.live_pos, g.live_end, g.num_dora, [c[:] for c in g.counts],
        [k[:] for k in g.keys], g.present[:], g.aka[:], g.drawn[:],
        [d[:] for d in g.discards], g.turn, g.phase, g.last_discard, g.last_discarder,
        g.call_masks[:], g.call_choices[:], g.pending, g.result,
    )  # fmt: skip


def play_random(g: GameState, rng: random.Random, max_steps: int = 500) -> int:
    steps = 0
    while g.phase != ROUND_END:
        p = g.to_act()[0]
        g.step(p, rng.choice(mask_to_list(g.legal_actions(p))))
        steps += 1
        assert steps <= max_steps
    return steps


@pytest.fixture
def g():
    s = GameState(seed=123)
    s.new_round()
    return s


# --- rng ------------------------------------------------------------------------


def test_splitmix64_reference_values():
    # reference values of splitmix64 seeded with 0 (shared with the future C++ core)
    r = SplitMix64(0)
    assert [r.next() for _ in range(3)] == [
        0xE220A8397B1DCDAF,
        0x6E789E6AA1B965F4,
        0x06C45D188009454F,
    ]


def test_same_seed_same_round():
    a, b = GameState(seed=7), GameState(seed=7)
    a.new_round()
    b.new_round()
    assert a.wall == b.wall
    ra, rb = random.Random(1), random.Random(1)
    play_random(a, ra)
    play_random(b, rb)
    assert snapshot(a) == snapshot(b)


def test_different_seeds_differ():
    a, b = GameState(seed=1), GameState(seed=2)
    a.new_round()
    b.new_round()
    assert a.wall != b.wall


def test_consecutive_rounds_use_fresh_walls():
    a = GameState(seed=1)
    a.new_round()
    w1 = a.wall
    a.new_round()
    assert a.wall != w1


# --- deal -------------------------------------------------------------------------


def test_deal(g):
    assert [sum(c) for c in g.counts] == [14, 13, 13, 13]
    assert g.tiles_left == 69
    assert g.phase == SELF and g.turn == 0 and g.to_act() == [0]
    assert type_totals(g) == [4] * 34
    assert len(g.dora_indicators) == 1


def test_bad_wall_rejected():
    with pytest.raises(ValueError):
        GameState().new_round(wall=list(range(135)) + [0])


def test_forced_wall_layout():
    w = make_wall(hands=["123456789m1234p"], draws="7z", dora="1z")
    g = GameState()
    g.new_round(wall=w)
    assert g.dora_indicators == [parse_tiles("1z")[0]]
    assert g.drawn[0] >> 2 == 33


# --- legal actions ---------------------------------------------------------------


def test_self_mask_matches_hand(g):
    m = g.legal_actions(0)
    held = {t for t in range(34) if g.counts[0][t]}
    discards = {a for a in mask_to_list(m) if a < 34}
    red = {a for a in mask_to_list(m) if 34 <= a < 37}
    # a type is discardable as a normal copy unless the only copy is red
    expected = {
        t for t in held if g.counts[0][t] - (t in (4, 13, 22) and g.aka[0] >> (t // 9) & 1) > 0
    }
    assert discards == expected
    assert red == {DISCARD_AKA + s for s in range(3) if g.aka[0] >> s & 1}
    assert all(g.legal_actions(p) == 0 for p in (1, 2, 3))
    assert m < 1 << NUM_ACTIONS


def test_legal_actions_is_pure(g):
    before = snapshot(g)
    for p in range(4):
        g.legal_actions(p)
    g.to_act()
    assert snapshot(g) == before


def test_illegal_action_raises_without_side_effects(g):
    before = snapshot(g)
    missing = next(t for t in range(34) if not g.counts[0][t])
    with pytest.raises(ValueError):
        g.step(0, missing)
    with pytest.raises(ValueError):
        g.step(1, next(t for t in range(34) if g.counts[1][t]))
    assert snapshot(g) == before


def test_red_five_only_copy():
    g = GameState(RuleConfig(aka=True))
    g.new_round(wall=make_wall(hands=["0m1234p5678s1234z"], draws="9m"))
    m = g.legal_actions(0)
    assert not m >> 4 & 1 and m >> DISCARD_AKA & 1
    g.step(0, DISCARD_AKA)
    assert g.discards[0][-1] == 4 | F_RED
    assert g.aka[0] == 0 and g.counts[0][4] == 0


def test_red_five_with_normal_copy():
    g = GameState(RuleConfig(aka=True))
    g.new_round(wall=make_wall(hands=["05m1234p678s1234z"], draws="9m"))
    m = g.legal_actions(0)
    assert m >> 4 & 1 and m >> DISCARD_AKA & 1
    g.step(0, 4)  # normal 5m goes, red stays
    assert g.discards[0][-1] == 4
    assert g.aka[0] == 1 and g.counts[0][4] == 1


def test_aka_disabled_has_no_red_actions():
    g = GameState(RuleConfig(aka=False))
    g.new_round(wall=make_wall(hands=["0m1234p5678s1234z"], draws="9m"))
    m = g.legal_actions(0)
    assert m >> 4 & 1 and not m >> DISCARD_AKA & 1


# --- discard / turn flow -----------------------------------------------------------


def tsumogiri_action(g: GameState, p: int) -> int:
    tid = g.drawn[p]
    t = tid >> 2
    if tid in (16, 52, 88) and g.rules.aka:
        return DISCARD_AKA + t // 9
    return t


def test_tsumogiri_flag(g):
    g.step(0, tsumogiri_action(g, 0))
    assert g.discards[0][-1] & F_TSUMOGIRI


def test_hand_discard_not_tsumogiri():
    g = GameState()
    g.new_round(wall=make_wall(hands=["1112223334446z"], draws="9s"))
    g.step(0, 32)  # 6z from the hand, keeping the drawn 9s
    assert g.discards[0] == [32]
    assert g.counts[0][26] == 1


def test_discard_passes_turn(g):
    g.step(0, tsumogiri_action(g, 0))
    if g.phase == SELF:
        assert g.turn == 1 and sum(g.counts[1]) == 14 and sum(g.counts[0]) == 13


def test_exhaustive_draw():
    g = GameState(seed=9)
    g.new_round()
    discards = 0
    while g.phase != ROUND_END:
        p = g.to_act()[0]
        if g.phase == CALL:
            g.step(p, PASS)
        else:
            g.step(p, tsumogiri_action(g, p))
            discards += 1
    assert g.result.kind == "ryuukyoku"
    assert discards == 70 and g.tiles_left == 0
    assert type_totals(g) == [4] * 34
    assert g.to_act() == [] and all(g.legal_actions(p) == 0 for p in range(4))


# --- tsumo / ron -------------------------------------------------------------------

DEALER = "2468m1357p2468s2z"  # never complete with the tiles used below


def test_tsumo():
    g = GameState()
    g.new_round(wall=make_wall(hands=["123456789m123p1z"], draws="1z"))
    assert g.legal_actions(0) >> TSUMO & 1
    g.step(0, TSUMO)
    assert g.phase == ROUND_END
    assert (g.result.kind, g.result.winners, g.result.win_tile) == ("tsumo", (0,), 27)


def test_no_tsumo_when_not_complete(g):
    from mahjong_playground.hand import is_agari

    assert bool(g.legal_actions(0) >> TSUMO & 1) == is_agari(g.counts[0], g.keys[0])


def _ron_wall(n_waiting: int) -> list[int]:
    waiting = ["123456789m123p1z", "123456789s456p1z", "456m456s777z999p1z"][:n_waiting]
    others = ["99m99p99s3344667z", "2468m1357p2468s3z"]
    hands = [DEALER] + waiting + others[: 3 - n_waiting]
    return make_wall(hands=hands, draws="1z")


def test_call_window_ron_and_pass():
    g = GameState()
    g.new_round(wall=_ron_wall(1))
    g.step(0, 27)  # dealer discards 1z
    assert g.phase == CALL and g.to_act() == [1]
    assert g.legal_actions(1) == (1 << RON) | (1 << PASS)
    assert g.legal_actions(2) == 0
    g.step(1, PASS)
    assert g.phase == SELF and g.turn == 1


def test_ron():
    g = GameState()
    g.new_round(wall=_ron_wall(1))
    g.step(0, 27)
    g.step(1, RON)
    assert g.result.kind == "ron"
    assert (g.result.winners, g.result.loser, g.result.win_tile) == ((1,), 0, 27)


@pytest.mark.parametrize(
    "mode,n,expected",
    [
        ("double", 2, ("ron", (1, 2))),
        ("double", 3, ("sanchahou", ())),
        ("all", 3, ("ron", (1, 2, 3))),
        ("atamahane", 3, ("ron", (1,))),
    ],
)
def test_multiple_ron(mode, n, expected):
    g = GameState(RuleConfig(multiple_ron=mode))
    g.new_round(wall=_ron_wall(n))
    g.step(0, 27)
    assert g.to_act() == list(range(1, n + 1))
    for p in reversed(range(1, n + 1)):  # answer order doesn't matter
        g.step(p, RON)
    assert (g.result.kind, g.result.winners) == expected


def test_call_decisions_wait_for_everyone():
    g = GameState()
    g.new_round(wall=_ron_wall(2))
    g.step(0, 27)
    g.step(2, RON)
    assert g.phase == CALL and g.to_act() == [1]
    g.step(1, PASS)
    assert g.result.winners == (2,)


# --- clone -------------------------------------------------------------------------


def test_clone_is_independent(g):
    before = snapshot(g)
    c = g.clone()
    assert snapshot(c) == before
    play_random(c, random.Random(0))
    assert snapshot(g) == before
    # and the original can still play to the same result as a fresh clone
    c2 = g.clone()
    play_random(g, random.Random(5))
    play_random(c2, random.Random(5))
    assert snapshot(g) == snapshot(c2)


# --- config -------------------------------------------------------------------------


@pytest.mark.parametrize("kw", [{"game_length": "x"}, {"multiple_ron": "x"}, {"uma": (1, 2, 3)}])
def test_config_validation(kw):
    with pytest.raises(ValueError):
        RuleConfig(**kw)


def test_mask_to_list_matches_naive():
    rng = random.Random(0)
    for _ in range(500):
        m = rng.getrandbits(NUM_ACTIONS)
        assert mask_to_list(m) == [i for i in range(NUM_ACTIONS) if m >> i & 1]


# --- fuzz ---------------------------------------------------------------------------


def test_random_play_small():
    rng = random.Random(0)
    g = GameState(seed=0)
    for _ in range(30):
        g.new_round()
        play_random(g, rng)
        assert type_totals(g) == [4] * 34


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(20))
def test_random_play_fuzz(seed):
    rng = random.Random(seed)
    g = GameState(seed=seed, rules=RuleConfig(aka=seed % 2 == 0))
    for _ in range(50):
        g.new_round()
        while g.phase != ROUND_END:
            p = g.to_act()[0]
            g.step(p, rng.choice(mask_to_list(g.legal_actions(p))))
            assert type_totals(g) == [4] * 34
            for q in range(4 if g.phase != ROUND_END else 0):
                size = sum(g.counts[q]) + 3 * len(g.melds[q])
                assert size == (14 if g.phase == SELF and q == g.turn else 13)


def test_engine_does_not_import_mahjong_lib():
    """#29: the `mahjong` library must stay out of the engine hot path."""
    import subprocess
    import sys

    code = (
        "import sys, mahjong_playground.engine, mahjong_playground.hand;"
        "print(any(m == 'mahjong' or m.startswith('mahjong.') for m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_shuffle_is_a_permutation_and_pinned():
    r = SplitMix64(42)
    w = list(range(136))
    r.shuffle(w)
    assert sorted(w) == list(range(136))
    # pin the exact output so the C++ port can be checked against it (#58)
    assert w[:8] == PINNED_SHUFFLE_42


def test_shuffle_is_roughly_uniform():
    # position of tile 0 after shuffling 8 items, 8000 trials: each slot ~1000
    r = SplitMix64(1)
    hits = [0] * 8
    for _ in range(8000):
        w = list(range(8))
        r.shuffle(w)
        hits[w.index(0)] += 1
    assert all(850 < h < 1150 for h in hits), hits
