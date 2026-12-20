"""Bridge from engine state to the `mahjong` library's hand calculator (#36).

Only called when a hand is complete (to check for yaku and to score it), so the library
stays off the per-step hot path. The native scorer (#59) will replace this.
"""

# meld kinds (also used by the engine)
CHI, PON, DAIMINKAN, ANKAN, SHOUMINKAN = range(5)
KAN_KINDS = (DAIMINKAN, ANKAN, SHOUMINKAN)

_FIVES = {4, 13, 22}
_lib = None  # the `mahjong` library is imported on first use (only complete hands get here)


def _load_lib():
    global _lib
    if _lib is None:
        from mahjong.constants import EAST
        from mahjong.hand_calculating.hand import HandCalculator
        from mahjong.hand_calculating.hand_config import HandConfig, OptionalRules
        from mahjong.meld import Meld

        _lib = (EAST, HandCalculator(), HandConfig, OptionalRules, Meld)
    return _lib


def meld_types(kind: int, t: int) -> list[int]:
    if kind == CHI:
        return [t, t + 1, t + 2]
    if kind == PON:
        return [t, t, t]
    return [t, t, t, t]


class _Ids:
    """Hands out distinct tile ids per type, putting the red copy (0) where it belongs."""

    __slots__ = ("free", "aka")

    def __init__(self, aka: bool) -> None:
        self.aka = aka
        # with aka, copy 0 of a five is only handed out on request
        self.free = [[1, 2, 3] if aka and t in _FIVES else [0, 1, 2, 3] for t in range(34)]

    def take(self, t: int, red: bool = False) -> int:
        if red and self.aka:
            return t * 4
        return t * 4 + self.free[t].pop(0)


def evaluate(
    *,
    closed: list[int],
    closed_aka: int,
    melds: list[tuple],
    win_type: int,
    win_red: bool,
    is_tsumo: bool,
    seat_wind: int,
    round_wind: int,
    dora_indicators: list[int],
    ura_indicators: list[int],
    rules,
    honba: int = 0,
    sticks: int = 0,
    riichi: bool = False,
    double_riichi: bool = False,
    ippatsu: bool = False,
    rinshan: bool = False,
    chankan: bool = False,
    haitei: bool = False,
    houtei: bool = False,
    tenhou: bool = False,
    chiihou: bool = False,
    renhou: bool = False,
):
    """Score a complete hand. ``closed`` = 34-counts of the closed part incl. the win tile.

    ``closed_aka`` = bitmask (m/p/s) of red fives in the closed part (incl. win tile).
    ``melds`` = engine meld tuples ``(kind, t, from_rel, red)``.
    Returns the library's HandResponse (``.error`` is set when there is no yaku).
    """
    EAST, calc, HandConfig, OptionalRules, Meld = _load_lib()  # noqa: N806
    ids = _Ids(rules.aka)
    tiles: list[int] = []
    lib_melds = []
    for kind, t, _from, red in melds:
        mt = []
        red_left = red
        for tt in meld_types(kind, t):
            use_red = red_left and tt in _FIVES
            red_left = red_left and not use_red
            mt.append(ids.take(tt, use_red))
        tiles += mt
        if kind == CHI:
            lib_melds.append(Meld(Meld.CHI, mt, opened=True))
        elif kind == PON:
            lib_melds.append(Meld(Meld.PON, mt, opened=True))
        elif kind == ANKAN:
            lib_melds.append(Meld(Meld.KAN, mt, opened=False))
        elif kind == SHOUMINKAN:
            lib_melds.append(Meld(Meld.SHOUMINKAN, mt, opened=True))
        else:
            lib_melds.append(Meld(Meld.KAN, mt, opened=True))
    win_tile = -1
    for t in range(34):
        n = closed[t]
        if not n:
            continue
        red_here = rules.aka and t in _FIVES and closed_aka >> (t // 9) & 1
        for i in range(n):
            tid = ids.take(t, red_here and i == 0)
            tiles.append(tid)
            if t == win_type and win_tile < 0 and (tid == t * 4) == (win_red and rules.aka):
                win_tile = tid
    if win_tile < 0:  # win tile non-red but every copy we placed is red (cannot happen)
        win_tile = next(x for x in tiles if x >> 2 == win_type)

    config = HandConfig(
        is_tsumo=is_tsumo,
        is_riichi=riichi and not double_riichi,
        is_daburu_riichi=double_riichi,
        is_ippatsu=ippatsu,
        is_rinshan=rinshan,
        is_chankan=chankan,
        is_haitei=haitei,
        is_houtei=houtei,
        is_tenhou=tenhou,
        is_chiihou=chiihou,
        is_renhou=renhou,
        player_wind=EAST + seat_wind,
        round_wind=EAST + round_wind,
        tsumi_number=honba,
        kyoutaku_number=sticks,
        options=OptionalRules(
            has_open_tanyao=rules.kuitan,
            has_aka_dora=rules.aka,
            has_double_yakuman=False,  # Tenhou: 13-sided kokushi etc. are single yakuman
            kiriage=rules.kiriage_mangan,
            renhou_as_yakuman=getattr(rules, "renhou", "off") == "yakuman",
        ),
    )
    return calc.estimate_hand_value(
        tiles,
        win_tile,
        melds=lib_melds,
        dora_indicators=dora_indicators,
        ura_dora_indicators=ura_indicators if (riichi or double_riichi) else None,
        config=config,
    )
