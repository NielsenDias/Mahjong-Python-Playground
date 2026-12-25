# Engine architecture (#21)

The engine exists to produce **millions of self-play games** for training. Every
decision below is judged on (1) correctness, (2) speed, and (3) how directly it maps
onto the planned C++ core (M6). The Python engine is the reference implementation, and
C++ must match it bit for bit (#58).

## Benchmarks behind the decisions

`python bench/bench_representation.py` (CPython 3.12, x86_64, ns per operation):

| representation | draw/discard update | copy | notes |
|---|---:|---:|---|
| A: sorted `list` of tile ids (prototype) | 190 | 71 | 34-count conversion costs 750 ns every time it's needed |
| **B: `list` of 34 counts** | **68** | 116 | fastest to update |
| C: `bytearray(34)` | 97 | 57 | faster copy, slower indexing |
| D: numpy `int8[34]` | 446 | 253 | high overhead per call; good only for batched tensors |
| **E: base-N keys per suit, updated incrementally** | **119** | 59 | makes shanten/agari a table lookup |

| state clone | ns |
|---|---:|
| `copy.deepcopy` | 73,000 |
| hand-written `__slots__` clone (wall shared) | 1,000 |

| table lookup ×4 | ns |
|---|---:|
| `dict[key]` | 124 |
| `list[index]` | 65 |

For comparison, one call to the `mahjong` library's shanten takes **~20,000 ns**, and
the prototype runs it on every draw. That is where the time goes now.

## Decisions

### Hands
Each player keeps:
- `counts: list[int]` of length 34, the closed-hand tile counts (B).
- `keys: list[int]` of length 4, one **base-5** index per suit
  (`sum(count[i] * 5**i)` over that suit's 9, or 7 for honors, types). These are updated
  by adding or subtracting a constant on every draw, discard and call (E). Each key
  indexes precomputed `list` tables (5^9 = 1,953,125 entries for number suits and
  5^7 = 78,125 for honors), so a lookup is a plain list index.
- `aka: int`, a 3-bit mask of the red fives held (5m/5p/5s). Red fives are copy 0 of
  each 5 (ids 16, 52, 88) when enabled.

Tile ids (0..135) are kept only where identity matters: the wall, discards and melds
(for logs, replays and the GUI).

Both B and E cost about 190 ns together per draw/discard, which is noise compared to
what they replace.

### Shanten and agari (#25, #26)
- **Agari:** a per-suit table says whether that suit splits into complete melds, or
  into complete melds plus one pair. A hand is agari if every suit does, with exactly one
  pair overall (4 lookups). Chiitoitsu and kokushi are checked separately with simple
  count tests.
- **Shanten:** per-suit tables hold, for each `(melds, has_pair)` target, the minimum
  number of tile swaps for that suit (the table approach from
  [tomohxx/shanten-number](https://github.com/tomohxx/shanten-number)). The suit vectors
  are then combined with a fixed-size min-plus step, so the cost is constant and doesn't
  depend on how complex the hand is.
- **Waits:** try each of the 34 tile types with agari lookups.
- Tables are generated once by a DP, cached to disk (`~/.cache/mahjong_playground/`), and
  loaded at import. The same files, or the same generator, feed the C++ core.

### Game state (#22)
A single `GameState` class with `__slots__`, holding only flat containers of ints:
per-player hands, melds, discards (each discard is a packed int:
`tile_id | flags << 8`, with flags for tsumogiri, called and riichi tile), riichi state,
scores, round wind, honba, riichi sticks, dealer, wall and wall position, dead wall,
revealed dora count, and the phase. No dicts and no per-step object allocation.

- The **wall** is a 136-int list shuffled once per round and never changed. Draws move a
  position counter, and rinshan draws use a dead-wall counter.
- **Clone (#27):** a hand-written method copies the changeable lists and **shares** the
  wall, which is immutable. About 1 µs.

### Randomness
The engine uses its **own PRNG** (splitmix64) and its own Fisher–Yates shuffle instead
of Python's `random`. Then a seed gives the identical wall in Python and C++, which the
parity tests need (#58). Each 64-bit output feeds two swaps through a 32-bit
multiply-shift (`(r32 * (i + 1)) >> 32`, bias below 2^-24). Shuffle plus deal costs
about 69 µs per round. The splitmix64 reference values and a shuffle result are pinned in
the tests.

### Wall layout
```
wall[0:52]    initial hands, 13 per seat (seat p gets wall[13p : 13p + 13])
wall[52:122]  live wall, drawn in order (first draw is the dealer's 14th tile)
wall[122:136] dead wall: 122..125 rinshan, 126/128/.. dora indicators, 127/129/.. ura
```
After a shuffle the deal order doesn't affect randomness, so the simplest layout wins.

### Phases (#23)
```
DEAL → SELF ──discard──→ CALL ──all pass──→ (next player draws) SELF
         │                 └─ron/pon/chi/kan resolved by priority (#33)
         ├─riichi─→ RIICHI_DISCARD → CALL
         ├─ankan/shouminkan → (CHANKAN window) → rinshan draw → SELF
         ├─tsumo / kyuushu → ROUND_END
CALL: ron → ROUND_END;  wall empty after discard → ROUND_END (ryuukyoku)
ROUND_END → next round DEAL | GAME_END
```
The engine has one entry point: `step(player, action)`. In `CALL`, every player with an
option submits a decision, and the engine resolves once all have arrived, so nobody sees
anyone else's choice.

### Action space (#24)
A fixed discrete space of **81** actions, the same for every player and every phase:

| ids | action |
|---|---|
| 0–33 | discard tile type *t*. Discarding the drawn tile's type counts as tsumogiri |
| 34–36 | discard red 5m / 5p / 5s |
| 37 | declare riichi (the next decision is a restricted discard) |
| 38–40 | chi with the called tile as the low / middle / high tile |
| 41 | pon |
| 42 | daiminkan |
| 43–76 | ankan or shouminkan of type *t* (which one is unambiguous from the hand) |
| 77 | tsumo |
| 78 | ron |
| 79 | kyuushu kyuuhai |
| 80 | pass |

The legal-action mask is an **81-bit Python int** (decoded by `mask_to_list` with
unrolled 8-bit lookup tables in about 0.8 µs). That is cheap to build and test, and
converts to a numpy bool array only in the RL wrapper. In C++ it becomes a
`std::bitset<81>`. Red fives in chi and pon are used automatically when held, since
dora value doesn't depend on which copy is shown.

### Public vs hidden information
- **Public:** discards with flags, melds, riichi declarations, scores, revealed dora
  indicators, round wind, dealer, honba, riichi sticks, tiles left in the live wall.
- **Private to the owner:** their own closed hand and drawn tile.
- **Hidden from all:** other players' closed hands, wall order, unrevealed dead wall,
  ura dora.

Observations (#49) are built only from public + private data. Tests check that changing
hidden data never changes an observation.

### Scoring (#29)
Win detection, shanten and legal actions never call the `mahjong` library. It is used
only at round end to compute yaku/han/fu for the winner, and in tests as a reference
oracle, until the native scorer (#59).

### Agents and front ends (M3)

Agents receive an `Observation`: a zero-copy view over the `GameState` that exposes only
the player's own hand and public information. `Table` drives four agents and records a
`GameLog` (seed + rules + packed `seat << 7 | action` list). Replaying the log on a
fresh `Game` reproduces every state, so logs never store snapshots. The web GUI and the
TUI are front ends over the same API: they never touch engine internals, and the engine
never imports them.

### Learning interface (M4)

- **Encoding (`encode.py`):** 49 tile planes x 34 plus 31 scalars (1697 floats). 13
  oracle planes are optional (cheater networks, oracle training): other hands, ura dora,
  the remaining wall, the next draw, this seat's next four draws and each opponent's
  winning tiles. Seats are
  relative to the observer. Features are written into a zeroed `array('f')` and copied
  into the caller's numpy buffer (~25 us per observation in CPython). A leak test
  scrambles every piece of hidden information and checks that the encoding is unchanged.
- **Envs (`env.py`):** `MahjongEnv` is a turn-based core. Opponent seats are auto-played
  by fixed agents, so a learner sees only its own decisions. Call windows ask every
  eligible seat in turn. `VectorEnv` steps K envs in lockstep into preallocated batch
  buffers, with auto-reset. `SubprocVectorEnv` splits envs over processes; the batch
  buffers and the actions live in shared memory that each worker writes its rows of, so
  only a one-word command crosses the pipe (#75; 64 envs on 4 workers: 31k → 42k steps/s).
  Training runs on the C++ `NativeVectorEnv`, which is faster still.
  `pz.py` wraps the core as a PettingZoo AEC env.
- **Rewards (`rewards.py`):** per-round score deltas, final points (uma/oka) and
  placement rewards (Tenhou-style by default), combined by weights.

## Why not ...
- **numpy for state:** each element access goes through numpy's per-call overhead (4–6×
  slower than a list here). It is used only to build batched observation tensors.
- **Bitboards (one bit per tile copy):** compact, but counting and table indexing need
  popcounts and shifts that Python does slowly. Worth reconsidering in C++ only.
- **dict-based state (prototype):** slower attribute access, and `deepcopy` clones cost
  70× more.
