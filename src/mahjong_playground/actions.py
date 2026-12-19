"""Fixed action space (#24). See docs/architecture.md.

Masks are Python ints with bit ``a`` set when action ``a`` is legal.
"""

DISCARD = 0  # 0..33: discard tile type t
DISCARD_AKA = 34  # 34..36: discard red 5m / 5p / 5s
RIICHI = 37
CHI_LOW, CHI_MID, CHI_HIGH = 38, 39, 40  # called tile is the low / middle / high tile
PON = 41
DAIMINKAN = 42
SELF_KAN = 43  # 43..76: ankan / shouminkan of type t
TSUMO = 77
RON = 78
KYUUSHU = 79
PASS = 80
NUM_ACTIONS = 81

FIVES = (4, 13, 22)  # 5m, 5p, 5s tile types


def action_name(a: int) -> str:
    from .tiles import tiles_to_string

    if a < 34:
        return "discard " + tiles_to_string([a * 4])
    if a < 37:
        return "discard red 5" + "mps"[a - 34]
    if SELF_KAN <= a < SELF_KAN + 34:
        return "kan " + tiles_to_string([(a - SELF_KAN) * 4])
    names = {
        RIICHI: "riichi", CHI_LOW: "chi (low)", CHI_MID: "chi (mid)", CHI_HIGH: "chi (high)",
        PON: "pon", DAIMINKAN: "daiminkan", TSUMO: "tsumo", RON: "ron",
        KYUUSHU: "kyuushu kyuuhai", PASS: "pass",
    }  # fmt: skip
    return names[a]


# 8-bit chunk -> tuple of set bit positions, one table per chunk offset (11 x 256 tuples)
_CHUNKS = [
    [tuple(i + 8 * j for i in range(8) if x >> i & 1) for x in range(256)] for j in range(11)
]
_C0, _C1, _C2, _C3, _C4, _C5, _C6, _C7, _C8, _C9, _C10 = _CHUNKS


def mask_to_list(mask: int) -> list[int]:
    """Set bit positions of an action mask, ascending (~0.8 us, unrolled table lookup)."""
    m = mask
    return [
        *_C0[m & 255], *_C1[m >> 8 & 255], *_C2[m >> 16 & 255], *_C3[m >> 24 & 255],
        *_C4[m >> 32 & 255], *_C5[m >> 40 & 255], *_C6[m >> 48 & 255], *_C7[m >> 56 & 255],
        *_C8[m >> 64 & 255], *_C9[m >> 72 & 255], *_C10[m >> 80],
    ]  # fmt: skip
