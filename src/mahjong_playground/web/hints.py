"""Discard hints for the GUI (#119).

For each discard that leaves the hand tenpai: the waits, how many of each are still unseen
and whether the wait would be furiten. "Unseen" uses only what the player can see: their
own hand, every meld, every pond and the dora indicators — never other hands or the wall.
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
    """``[{tile, waits: [{tile, left}], left, furiten}]`` for each tenpai discard type."""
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
        if shanten(counts, None, melds_needed) == 0:
            ws = waits(counts, None, closed)
            if ws:
                items = [{"tile": w, "left": max(0, 4 - seen[w])} for w in ws]
                out.append({
                    "tile": t,
                    "waits": items,
                    "left": sum(w["left"] for w in items),
                    "furiten": any(w in own_pond or w == t for w in ws),
                })  # fmt: skip
        counts[t] += 1
    return out
