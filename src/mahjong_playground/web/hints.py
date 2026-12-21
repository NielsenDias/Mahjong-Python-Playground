"""Discard hints for the GUI (#119, #121).

For every discard type in the hand: the shanten it leaves, the tiles that would improve it
(the waits once tenpai), how many of each are still unseen and, when tenpai, whether the
wait would be furiten. "Unseen" uses only what the player can see: their own hand, every
meld, every pond and the dora indicators — never other hands or the wall.
"""

from ..engine import F_CALLED
from ..hand import shanten, waits
from ..scoring import meld_types


def _seen(st, p: int) -> list[int]:
    seen = list(st.counts[p])
    for ms in st.melds:
        for kind, t, _rel, _red in ms:
            for x in meld_types(kind, t):
                seen[x] += 1
    for ds in st.discards:
        for d in ds:
            if not d & F_CALLED:  # a called tile is counted in the caller's meld
                seen[d & 63] += 1
    for tid in st.dora_indicators:  # tile ids
        seen[tid >> 2] += 1
    return seen


def discard_hints(st, p: int) -> list[dict]:
    """``[{tile, shanten, waits: [{tile, left}], left, furiten}]`` for each discard type,
    best first (lowest shanten, then most unseen improving tiles)."""
    counts = list(st.counts[p])
    melds_needed = 4 - len(st.melds[p])
    closed = not st.melds[p]
    seen = _seen(st, p)
    own_pond = {d & 63 for d in st.discards[p]}
    out = []
    for t in range(34):
        if not counts[t]:
            continue
        counts[t] -= 1
        sh = shanten(counts, None, melds_needed)
        if sh == 0:
            ws = waits(counts, None, closed)
        else:
            ws = []
            for w in range(34):
                if counts[w] < 4:
                    counts[w] += 1
                    if shanten(counts, None, melds_needed) < sh:
                        ws.append(w)
                    counts[w] -= 1
        items = [{"tile": w, "left": max(0, 4 - seen[w])} for w in ws]
        out.append({
            "tile": t,
            "shanten": sh,
            "waits": items,
            "left": sum(w["left"] for w in items),
            "furiten": sh == 0 and any(w in own_pond or w == t for w in ws),
        })  # fmt: skip
        counts[t] += 1
    out.sort(key=lambda h: (h["shanten"], -h["left"], h["tile"]))
    return out
