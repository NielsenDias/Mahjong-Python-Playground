# ruff: noqa: E501
"""Compare candidate hand/state representations on per-step hot operations (#21).

    python bench/bench_representation.py

Each op is timed with timeit on fixed inputs; results in ns/op.
"""

import random
import timeit

import numpy as np

rng = random.Random(0)
HAND = sorted(rng.sample(range(136), 14))
TYPES = [t >> 2 for t in HAND]
DRAW, DISCARD = 135, HAND[5]
N = 200_000


def ns(stmt, setup_globals, number=N):
    t = min(timeit.repeat(stmt, globals=setup_globals, number=number, repeat=5))
    return t / number * 1e9


def counts_list():
    c = [0] * 34
    for t in TYPES:
        c[t] += 1
    return c


rows = []

# --- A: sorted list of 136 ids (prototype) ---------------------------------
g = {"h": list(HAND), "DRAW": DRAW, "DISCARD": DISCARD}
rows.append(
    (
        "A list[id]",
        "draw+discard",
        ns("h.append(DRAW); h.remove(DISCARD); h.append(DISCARD); h.remove(DRAW)", g) / 2,
    )
)
rows.append(("A list[id]", "to 34-counts", ns("c=[0]*34\nfor t in h: c[t>>2]+=1", g)))
rows.append(("A list[id]", "copy", ns("h[:]", g)))

# --- B: list of 34 counts --------------------------------------------------
g = {"c": counts_list(), "a": DRAW >> 2, "b": DISCARD >> 2}
rows.append(("B list[34]", "draw+discard", ns("c[a]+=1; c[b]-=1; c[b]+=1; c[a]-=1", g) / 2))
rows.append(("B list[34]", "distinct types", ns("[i for i in range(34) if c[i]]", g)))
rows.append(("B list[34]", "copy", ns("c[:]", g)))

# --- C: bytearray of 34 counts ---------------------------------------------
g = {"c": bytearray(counts_list()), "a": DRAW >> 2, "b": DISCARD >> 2}
rows.append(("C bytearray[34]", "draw+discard", ns("c[a]+=1; c[b]-=1; c[b]+=1; c[a]-=1", g) / 2))
rows.append(("C bytearray[34]", "distinct types", ns("[i for i in range(34) if c[i]]", g)))
rows.append(("C bytearray[34]", "copy", ns("c[:]", g)))
rows.append(
    ("C bytearray[34]", "suit key (bytes slice)", ns("c[0:9]; c[9:18]; c[18:27]; c[27:34]", g))
)

# --- D: numpy int8[34] ------------------------------------------------------
g = {"c": np.array(counts_list(), dtype=np.int8), "a": DRAW >> 2, "b": DISCARD >> 2}
rows.append(("D numpy int8[34]", "draw+discard", ns("c[a]+=1; c[b]-=1; c[b]+=1; c[a]-=1", g) / 2))
rows.append(("D numpy int8[34]", "distinct types", ns("c.nonzero()[0]", g)))
rows.append(("D numpy int8[34]", "copy", ns("c.copy()", g)))

# --- E: packed per-suit ints (3 bits per type) maintained incrementally -----
keys = [0, 0, 0, 0]
for t in TYPES:
    keys[t // 9] += 1 << (3 * (t % 9))
SUIT = [t // 9 for t in range(34)]
SHIFT = [1 << (3 * (t % 9)) for t in range(34)]
g = {"k": keys, "S": SUIT, "P": SHIFT, "a": DRAW >> 2, "b": DISCARD >> 2}
rows.append(
    (
        "E packed suit keys",
        "draw+discard",
        ns("k[S[a]]+=P[a]; k[S[b]]-=P[b]; k[S[b]]+=P[b]; k[S[a]]-=P[a]", g) / 2,
    )
)
rows.append(("E packed suit keys", "copy", ns("k[:]", g)))

# table lookup cost given a key (dict vs list index)
tbl_dict = {i: i for i in range(400_000)}
tbl_list = list(range(400_000))
g = {"d": tbl_dict, "l": tbl_list, "k": 123_456}
rows.append(("table", "dict lookup x4", ns("d[k]; d[k]; d[k]; d[k]", g)))
rows.append(("table", "list index x4", ns("l[k]; l[k]; l[k]; l[k]", g)))


# --- whole-state clone: 4 hands + discards + scalars -------------------------
class SlotState:
    __slots__ = ("hands", "discards", "wall", "pos", "turn", "scores")


def make_slot(hand_factory):
    s = SlotState()
    s.hands = [hand_factory() for _ in range(4)]
    s.discards = [[1, 2, 3, 4, 5, 6] for _ in range(4)]
    s.wall = list(range(136))
    s.pos, s.turn, s.scores = 60, 1, [25000] * 4
    return s


def clone_slot(s):
    n = SlotState.__new__(SlotState)
    n.hands = [h[:] for h in s.hands]
    n.discards = [d[:] for d in s.discards]
    n.wall = s.wall  # immutable after shuffle: shared
    n.pos, n.turn, n.scores = s.pos, s.turn, s.scores[:]
    return n


import copy  # noqa: E402

g = {"s": make_slot(lambda: bytearray(counts_list())), "clone": clone_slot, "copy": copy}
rows.append(("state", "clone (slots, manual)", ns("clone(s)", g, 50_000)))
rows.append(("state", "copy.deepcopy", ns("copy.deepcopy(s)", g, 5_000)))
flat = bytearray(34 * 4 + 4 * 30 + 16)
g = {"f": flat}
rows.append(("state", "clone (single flat bytearray)", ns("f[:]", g)))

w = max(len(r[0]) for r in rows)
o = max(len(r[1]) for r in rows)
for name, op, v in rows:
    print(f"{name:<{w}}  {op:<{o}}  {v:9.1f} ns")
