"""Native scorer (#59) vs the `mahjong` library: identical han, fu, cost and yaku (in order).

Random complete hands from several shape families (mixed, one-suit heavy, honor heavy,
chiitoitsu, kokushi, yakuman-leaning), random melds/flags/dora/rules consistent with the
situations the engine can produce.
"""

import random

import pytest

from mahjong_playground import native

pytestmark = pytest.mark.skipif(not native.available(), reason="C++ core not installed")

FIVES = (4, 13, 22)
TERMINALS_HONORS = (0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33)


def _pick_tiles(rng: random.Random) -> list[int]:
    """Tile pool a hand draws from (shapes the yaku that appear)."""
    family = rng.random()
    if family < 0.35:
        return list(range(34))
    if family < 0.6:  # one suit (+ honors sometimes): chinitsu / honitsu / chuuren / ittsu
        s = rng.randrange(3)
        pool = list(range(9 * s, 9 * s + 9))
        if rng.random() < 0.5:
            pool += list(range(27, 34))
        return pool
    if family < 0.75:  # honors and terminals: chanta / honroutou / yakuhai / winds
        return list(TERMINALS_HONORS) + rng.sample(range(27), 4)
    if family < 0.85:  # greens / dragons / winds
        return rng.choice([[19, 20, 21, 23, 25, 32], list(range(27, 34)), [27, 28, 29, 30]])
    return rng.sample(range(34), rng.randint(5, 12))


def _random_hand(rng: random.Random):
    """(closed counts incl. win tile, melds, win_type) or None when the draw failed."""
    counts = [0] * 34
    family = rng.random()
    if family < 0.06:  # chiitoitsu
        for t in rng.sample(range(34), 7):
            counts[t] = 2
        return counts, [], rng.choice([t for t in range(34) if counts[t]])
    if family < 0.09:  # kokushi
        for t in TERMINALS_HONORS:
            counts[t] = 1
        counts[rng.choice(TERMINALS_HONORS)] += 1
        return counts, [], rng.choice(TERMINALS_HONORS)
    pool = _pick_tiles(rng)
    used = [0] * 34
    melds = []
    nmelds = rng.choice([0, 0, 0, 1, 1, 2, 3, 4])
    groups = []  # (kind, t) for the 4 sets: kind 'chi' / 'pon' / 'kan'
    for _ in range(4):
        for _attempt in range(30):
            t = rng.choice(pool)
            r = rng.random()
            if r < 0.5 and t < 27 and t % 9 <= 6 and all(used[t + i] < 4 for i in range(3)):
                for i in range(3):
                    used[t + i] += 1
                groups.append(("chi", t))
                break
            if r >= 0.5 and used[t] <= 1:
                kan = rng.random() < 0.12 and used[t] == 0
                used[t] += 4 if kan else 3
                groups.append(("kan" if kan else "pon", t))
                break
        else:
            return None
    pair = [t for t in pool if used[t] <= 2]
    if not pair:
        return None
    pt = rng.choice(pair)
    used[pt] += 2
    rng.shuffle(groups)
    for i, (kind, t) in enumerate(groups):
        # kans are always melds; others become melds while we still need some
        if kind == "kan":
            melds.append((rng.choice([2, 3, 3, 4]), t))
        elif i < nmelds:
            melds.append((0 if kind == "chi" else 1, t))
        else:
            if kind == "chi":
                for k in range(3):
                    counts[t + k] += 1
            else:
                counts[t] += 3
    counts[pt] += 2
    if not any(counts):
        return None
    win = rng.choice([t for t in range(34) if counts[t]])
    return counts, melds, win


def _random_case(rng: random.Random):
    while True:
        hand = _random_hand(rng)
        if hand:
            break
    counts, melds, win = hand
    total = list(counts)
    meld_tuples = []
    red_suits = set()
    for kind, t in melds:
        types = [t, t + 1, t + 2] if kind == 0 else [t] * (3 if kind == 1 else 4)
        for x in types:
            total[x] += 1
        five = next((f for f in FIVES if f in types), None)
        red = five is not None and five // 9 not in red_suits and rng.random() < 0.5
        if red:
            red_suits.add(five // 9)
        meld_tuples.append((kind, t, rng.randint(1, 3), red))
    closed_aka = 0
    aka = rng.random() < 0.8
    for f in FIVES:
        if f // 9 in red_suits:
            continue
        # with aka, all four fives present means one of them is the red one
        must = aka and total[f] == 4
        if counts[f] and (must or rng.random() < 0.4):
            closed_aka |= 1 << (f // 9)
        elif must:
            holds = [t <= f <= t + (2 if k == 0 else 0) for k, t, *_ in meld_tuples]
            i = holds.index(True)
            meld_tuples[i] = (*meld_tuples[i][:3], True)
    win_red = win in FIVES and bool(closed_aka >> (win // 9) & 1)
    if win_red and counts[win] > 1:
        win_red = rng.random() < 0.5
    is_closed = all(k == 3 for k, *_ in meld_tuples)
    has_kan = any(k >= 2 for k, *_ in meld_tuples)
    is_tsumo = rng.random() < 0.45
    seat = rng.randrange(4)
    rnd = rng.choice([0, 0, 1, 1, 2, 3])
    riichi = is_closed and rng.random() < 0.4
    double_riichi = riichi and rng.random() < 0.1
    ippatsu = riichi and rng.random() < 0.2
    rinshan = is_tsumo and has_kan and not ippatsu and rng.random() < 0.2
    chankan = not is_tsumo and rng.random() < 0.05
    haitei = is_tsumo and not rinshan and rng.random() < 0.05
    houtei = not is_tsumo and not chankan and rng.random() < 0.05
    first = is_tsumo and not melds and not riichi and rng.random() < 0.05
    tenhou = first and seat == 0
    chiihou = first and seat != 0
    n_dora = rng.choice([1, 1, 1, 2, 2, 3, 5])
    dora = [rng.randrange(136) for _ in range(n_dora)]
    ura = [rng.randrange(136) for _ in range(n_dora)] if riichi else []
    return dict(
        closed=counts, closed_aka=closed_aka, melds=meld_tuples, win_type=win,
        win_red=win_red, is_tsumo=is_tsumo, seat_wind=seat, round_wind=rnd, dora=dora,
        ura=ura, honba=rng.choice([0, 0, 1, 2, 5]), sticks=rng.choice([0, 0, 1, 3]),
        riichi=riichi, double_riichi=double_riichi, ippatsu=ippatsu, rinshan=rinshan,
        chankan=chankan, haitei=haitei, houtei=houtei, tenhou=tenhou, chiihou=chiihou,
        aka=aka, kuitan=rng.random() < 0.8, kiriage=rng.random() < 0.3,
    )  # fmt: skip


def _check(n: int, seed: int) -> None:
    rng = random.Random(seed)
    wins = 0
    for i in range(n):
        case = _random_case(rng)
        want = native._score(**case)
        got = native.score_hand(**case)
        assert got == want, (i, case, got, want)
        wins += want is not None
    assert wins > n // 3  # most generated hands have a yaku


def test_scorer_matches_library():
    _check(4000, seed=59)


@pytest.mark.slow
def test_scorer_matches_library_large():
    _check(100_000, seed=5959)


def test_scorer_known_hands():
    base = dict(
        closed_aka=0, melds=[], win_red=False, is_tsumo=False, seat_wind=1, round_wind=0,
        dora=[132], ura=[], honba=0, sticks=0, riichi=False, double_riichi=False,
        ippatsu=False, rinshan=False, chankan=False, haitei=False, houtei=False,
        tenhou=False, chiihou=False, aka=True, kuitan=True, kiriage=False,
    )  # fmt: skip

    def counts(s):
        c = [0] * 34
        for part in s.split():
            suit = "mpsz".index(part[-1])
            for d in part[:-1]:
                c[9 * suit + int(d) - 1] += 1
        return c

    # pinfu tanyao ron, 30 fu 2 han (non-dealer): 2000
    r = native.score_hand(closed=counts("234m 567p 345s 678s 22p"), win_type=3, **base)
    assert r[:2] == (2, 30) and r[7] == 2000 and r[9] == ["Pinfu", "Tanyao"]
    # no yaku
    c = counts("234m 567p 345s 678s 11z")
    assert native.score_hand(closed=c, win_type=3, **{**base, "seat_wind": 1}) is None
    # chuuren (single yakuman under Tenhou rules)
    r = native.score_hand(closed=counts("1112345678999m 5m"), win_type=4, **base)
    assert r[9] == ["Chuuren Poutou"] or r[9] == ["Daburu Chuuren Poutou"]
    assert r[7] == 32000


def _play(seed: int, actions=None):
    g = native.NativeGame(seed=seed)
    rng = random.Random(seed)
    log, results = [], []
    for i in range(4000):
        if g.over:
            break
        p = g.to_act()[0]
        if actions is None:
            legal = [a for a in range(81) if g.legal_actions(p) >> a & 1]
            wins = [a for a in legal if a in (77, 78)]  # take wins so hands get scored
            a = wins[0] if wins else rng.choice(legal)
        else:
            if i == len(actions):
                break
            a = actions[i]
        log.append(a)
        r = g.step(p, a)
        if r is not None:
            results.append(r)
    return log, results


def test_default_scorer_is_native_and_switchable():
    kinds = []
    for seed in range(6):
        actions, native_results = _play(seed)
        native.use_library_scorer()
        try:
            _, lib_results = _play(seed, actions)
        finally:
            native.use_library_scorer(False)
        assert lib_results == native_results
        kinds += [r["kind"] for r in native_results]
    assert "tsumo" in kinds and "ron" in kinds
