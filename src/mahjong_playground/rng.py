"""Deterministic PRNG shared bit-for-bit with the future C++ core.

splitmix64 + Fisher-Yates (see ``shuffle`` for the exact index mapping). Python's
``random`` is avoided so a seed produces the same wall in every implementation (needed
for parity tests, #58).
"""

MASK64 = (1 << 64) - 1


class SplitMix64:
    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next(self) -> int:
        self.state = z = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def shuffle(self, items: list) -> None:
        """In-place Fisher-Yates, walking ``i`` from the end.

        Each 64-bit output feeds two swaps: the low 32 bits for the first, the high 32
        for the second, mapped to ``[0, i]`` with ``(r32 * (i + 1)) >> 32`` (bias
        < (i+1)/2^32, i.e. < 2^-24 here). The C++ core must reproduce this exactly.
        """
        state = self.state
        n = len(items)
        i = n - 1
        while i > 0:
            state = z = (state + 0x9E3779B97F4A7C15) & MASK64
            z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
            z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
            z ^= z >> 31
            j = ((z & 0xFFFFFFFF) * (i + 1)) >> 32
            items[i], items[j] = items[j], items[i]
            i -= 1
            if i > 0:
                j = ((z >> 32) * (i + 1)) >> 32
                items[i], items[j] = items[j], items[i]
                i -= 1
        self.state = state
