# Performance notes (#55)

Measured on CPython 3.12 (x86_64). The benchmark is uniformly random legal play over full
hanchan games (`bench/bench_random_play.py --rounds 2000 --seed 0`).

## History

| Milestone | rounds/s | µs/step | Notes |
|---|---|---|---|
| M0 prototype | 283 | 50 | dict state, library shanten |
| M1 fast core | ~1,970 | 7.2 | single rounds, no calls/scoring yet |
| M2 full rules | ~670 | 16.7 | calls, riichi, furiten, scoring, full games |
| M5 (current) | ~737 | 15.2 | |

Learning interface (`bench/bench_env.py --envs 64`): ~16.5k env steps/s in-process with
observation encoding (~60 µs per step, of which ~25 µs is encoding).

## Profile (40 random games, cProfile, sorted by own time)

| Function | Share | Why |
|---|---|---|
| `_open_window` | ~11% | every discard tests ron/pon/kan/chi for 3 players (temporary add + agari check) |
| `_resolve_window` | ~7% | priority, furiten marking, abort checks |
| `_self_mask` | ~6% | discard mask, riichi shanten check, kan scan, tsumo check |
| `_discard` | ~5% | |
| `shanten_regular` | ~4% | riichi eligibility (cached per suit-key combo) |
| `is_agari` | ~4% | 143k calls, ~0.5 µs each |
| `mask_to_list` | ~4% | caller side |

No single hot spot is left. The cost is the interpreter overhead of many small
operations, spread across the state machine. Remaining Python-level ideas (caching wait
sets per hand, merging the three call checks) would gain 10–20% at most.

## Alternatives evaluated

- **PyPy 3.11 (7.3.22):** after JIT warm-up it reaches ~710 rounds/s and 15.8 µs/step,
  the same as CPython. Cold runs are 2× slower. The engine is dominated by small-list
  and int operations that CPython 3.12 already handles well. Not worth supporting.
- **Cython / mypyc:** the hot code relies on Python ints as bitmasks (81-bit action
  masks) and small lists. Typed compilation would mean rewriting most of the engine
  anyway, so the effort goes to the C++ core (#56) instead, which also gives batched,
  allocation-free stepping and native encoding.

## C++ core (#56)

`cpp/` is a line-by-line port of the engine, game progression, encoder, rewards and
`VectorEnv`, bound with nanobind (`pip install ./cpp`, then use
`mahjong_playground.native`). Parity with the Python reference is checked step by step:
masks, states, results, final points and observations (`tests/test_native.py`, plus a
fuzz run of 240 games over 4 rulesets).

| Path | Throughput |
|---|---|
| Python `VectorEnv` (64 envs, with encoding) | ~16.5k steps/s |
| `NativeVectorEnv` (64 envs, with encoding, random policy in numpy) | ~300k steps/s |
| `NativeVectorEnv` (256 envs, env only) | ~520k steps/s |
| `NativeGame` driven from a Python loop | 2.9 µs/step (Python: 15 µs) |
| Python `SubprocVectorEnv` (64 envs on 4 workers, shared-memory buffers, #75) | ~42k steps/s (pipes before: ~31k) |

Hands are scored by a native C++ port of the `mahjong` library's calculator
(`cpp/src/score.cpp`, #59): same decompositions, yaku order, hand selection and
tie-breaks, so han, fu, cost and yaku names are identical. `tests/test_scorer.py`
checks this on 4,000 random complete hands (100,000 in the slow run) covering melds,
kans, chiitoitsu, kokushi, yakuman, dora/aka/ura and every situational yaku. Called from
Python it takes ~5 µs per hand (mostly argument conversion), against ~165 µs for the
library. With random play
(few wins) `NativeVectorEnv` goes from ~390k to ~455k env steps/s (256 envs); strong
policies win far more often, so they gain more. It also removes the last Python call
on the C++ hot path. `native.use_library_scorer()` switches back for cross-checks.
Table generation at import takes ~0.2 s.

## Decision

Keep the Python engine as the readable reference implementation (behaviour is pinned by
the test suite) and move the speed work to the C++ core with bindings (#56, #57),
verified by parity tests (#58).
