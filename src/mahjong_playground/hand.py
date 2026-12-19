"""Hand evaluation on 34-count arrays: agari, shanten, waits (#25, #26).

Hot-path functions take the per-suit base-5 keys that the game state keeps updated
incrementally (see docs/architecture.md); helpers derive them from counts.
"""

from .tables import HONOR_AGARI, HONOR_META, HONOR_TABLE, SUIT_AGARI, SUIT_META, SUIT_TABLE

# per tile type: (suit index, base-5 weight)
TYPE_SUIT = tuple(t // 9 for t in range(34))
TYPE_WEIGHT = tuple(5 ** (t % 9) for t in range(34))
_TERMINALS_HONORS = (0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33)


def suit_keys(counts) -> list[int]:
    keys = [0, 0, 0, 0]
    for t in range(34):
        if counts[t]:
            keys[TYPE_SUIT[t]] += counts[t] * TYPE_WEIGHT[t]
    return keys


# --- agari -------------------------------------------------------------------


def is_agari_regular(keys) -> bool:
    """4 melds (minus open ones) + 1 pair. Works for any 3n+2 closed part."""
    return (
        SUIT_AGARI[keys[0]] + SUIT_AGARI[keys[1]] + SUIT_AGARI[keys[2]] + HONOR_AGARI[keys[3]] == 11
    )


def is_chiitoitsu(counts) -> bool:
    pairs = 0
    for c in counts:
        if c == 2:
            pairs += 1
        elif c:
            return False
    return pairs == 7


def is_kokushi(counts) -> bool:
    pair = False
    for t in _TERMINALS_HONORS:
        c = counts[t]
        if c == 0 or c > 2:
            return False
        if c == 2:
            if pair:
                return False
            pair = True
    return pair and sum(counts) == 14


def is_agari(counts, keys, closed: bool = True) -> bool:
    """Complete hand: regular, or (closed only) chiitoitsu / kokushi."""
    if SUIT_AGARI[keys[0]] + SUIT_AGARI[keys[1]] + SUIT_AGARI[keys[2]] + HONOR_AGARI[keys[3]] == 11:
        return True
    if not closed:
        return False
    a, b, c, h = SUIT_META[keys[0]], SUIT_META[keys[1]], SUIT_META[keys[2]], HONOR_META[keys[3]]
    kinds = a[1] + b[1] + c[1] + h[1]
    if kinds == 7 and a[0] + b[0] + c[0] + h[0] == 7:
        return sum(counts) == 14  # 7 kinds all >= 2 in 14 tiles => exactly 7 pairs
    return (
        kinds == 13
        and a[2] + b[2] + c[2] + h[2] == 13
        and (a[3] or b[3] or c[3] or h[3])
        and sum(counts) == 14
    )


# --- shanten -----------------------------------------------------------------


def _combine(a, b):
    """Min-plus combination of two 10-vectors (see tables.py)."""
    a0, a1, a2, a3, a4, p0, p1, p2, p3, p4 = a
    b0, b1, b2, b3, b4, q0, q1, q2, q3, q4 = b
    return (
        a0 + b0,
        min(a0 + b1, a1 + b0),
        min(a0 + b2, a1 + b1, a2 + b0),
        min(a0 + b3, a1 + b2, a2 + b1, a3 + b0),
        min(a0 + b4, a1 + b3, a2 + b2, a3 + b1, a4 + b0),
        min(p0 + b0, a0 + q0),
        min(p0 + b1, p1 + b0, a0 + q1, a1 + q0),
        min(p0 + b2, p1 + b1, p2 + b0, a0 + q2, a1 + q1, a2 + q0),
        min(p0 + b3, p1 + b2, p2 + b1, p3 + b0, a0 + q3, a1 + q2, a2 + q1, a3 + q0),
        min(
            p0 + b4, p1 + b3, p2 + b2, p3 + b1, p4 + b0,
            a0 + q4, a1 + q3, a2 + q2, a3 + q1, a4 + q0,
        ),
    )  # fmt: skip


_combine_cache: dict = {}
_final_cache: dict = {}
# The caches converge (~80k entries / ~10 MB after 400k random hands); the cap is only a
# guard against unbounded growth in very long runs. Checked on misses only.
_CACHE_CAP = 1_000_000


def shanten_regular(keys, melds_needed: int = 4) -> int:
    """Regular-hand shanten (-1 = complete). ``melds_needed`` = 4 - open melds."""
    # Suit vectors are interned tuples (a few hundred distinct), so id()-keyed caches of
    # their combinations stay small and turn the min-plus work into dict hits.
    a = SUIT_TABLE[keys[0]]
    b = SUIT_TABLE[keys[1]]
    k = (id(a), id(b))
    ab = _combine_cache.get(k)
    if ab is None:
        if len(_combine_cache) > _CACHE_CAP:
            _combine_cache.clear()
        ab = _combine_cache[k] = _combine(a, b)
    c = SUIT_TABLE[keys[2]]
    k = (id(ab), id(c))
    abc = _combine_cache.get(k)
    if abc is None:
        abc = _combine_cache[k] = _combine(ab, c)
    h = HONOR_TABLE[keys[3]]
    k = (id(abc), id(h), melds_needed)
    r = _final_cache.get(k)
    if r is None:
        if len(_final_cache) > _CACHE_CAP:
            _final_cache.clear()
        m = melds_needed
        best = min(abc[5 + j] + h[m - j] for j in range(m + 1))
        best = min(best, min(abc[j] + h[5 + m - j] for j in range(m + 1)))
        r = _final_cache[k] = best - 1
    return r


def _meta(keys):
    return SUIT_META[keys[0]], SUIT_META[keys[1]], SUIT_META[keys[2]], HONOR_META[keys[3]]


def shanten_chiitoitsu(counts, keys=None) -> int:
    a, b, c, h = _meta(suit_keys(counts) if keys is None else keys)
    pairs = a[0] + b[0] + c[0] + h[0]
    kinds = a[1] + b[1] + c[1] + h[1]
    return 6 - pairs + (7 - kinds if kinds < 7 else 0)


def shanten_kokushi(counts, keys=None) -> int:
    a, b, c, h = _meta(suit_keys(counts) if keys is None else keys)
    pair = 1 if (a[3] or b[3] or c[3] or h[3]) else 0
    return 13 - (a[2] + b[2] + c[2] + h[2]) - pair


def shanten(counts, keys=None, melds_needed: int = 4) -> int:
    """Minimum shanten over regular, chiitoitsu and kokushi (latter two only if closed)."""
    if keys is None:
        keys = suit_keys(counts)
    s = shanten_regular(keys, melds_needed)
    if melds_needed == 4 and s >= 0:
        a, b, c, h = _meta(keys)
        kinds = a[1] + b[1] + c[1] + h[1]
        chiitoi = 6 - (a[0] + b[0] + c[0] + h[0]) + (7 - kinds if kinds < 7 else 0)
        pair = 1 if (a[3] or b[3] or c[3] or h[3]) else 0
        kokushi = 13 - (a[2] + b[2] + c[2] + h[2]) - pair
        if chiitoi < s:
            s = chiitoi
        if kokushi < s:
            s = kokushi
    return s


def waits(counts, keys=None, closed: bool = True) -> list[int]:
    """Tile types that complete a 3n+1 hand (excludes types the hand holds all 4 of)."""
    if keys is None:
        keys = suit_keys(counts)
    out = []
    for t in range(34):
        if counts[t] == 4:
            continue
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        keys[s] += w
        if is_agari_regular(keys):
            out.append(t)
        keys[s] -= w
    if closed:
        # chiitoitsu: 6 pairs + 1 single (that single is the wait)
        if shanten_chiitoitsu(counts, keys) == 0:
            for t in range(34):
                if counts[t] == 1:
                    if t not in out:
                        out.append(t)
                    break
        # kokushi: 13-sided or single missing terminal/honor
        if shanten_kokushi(counts, keys) == 0:
            missing = [t for t in _TERMINALS_HONORS if counts[t] == 0]
            for t in missing or _TERMINALS_HONORS:
                if t not in out and counts[t] < 4:
                    out.append(t)
        out.sort()
    return out
