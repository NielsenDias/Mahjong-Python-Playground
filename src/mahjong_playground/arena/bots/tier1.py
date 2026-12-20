"""Tier 1: no-brain bots. None of them evaluates its hand (#85)."""

from ...actions import (
    CHI_HIGH,
    CHI_LOW,
    CHI_MID,
    DAIMINKAN,
    DISCARD_AKA,
    PASS,
    PON,
)
from ..registry import register
from .base import SimpleBot, dora_types, pond_counts

HONORS = range(27, 34)
TERMINALS = (0, 8, 9, 17, 18, 26)
WINDS = range(27, 31)

_NUM = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_SUIT = ("characters", "circles", "bamboo")
_HONOR = ("east wind", "south wind", "west wind", "north wind",
          "white dragon", "green dragon", "red dragon")  # fmt: skip
TILE_NAMES = [f"{_NUM[t % 9]} of {_SUIT[t // 9]}" for t in range(27)] + list(_HONOR)
#: tile types in alphabetical order of their English names
ALPHABETICAL = sorted(range(34), key=lambda t: TILE_NAMES[t])


@register("leftmost", 1, "Discards the lowest tile in its sorted hand")
class Leftmost(SimpleBot):
    def pick(self, obs, options):
        return options[min(options)]


@register("rightmost", 1, "Discards the highest tile in its sorted hand")
class Rightmost(SimpleBot):
    def pick(self, obs, options):
        return options[max(options)]


@register("alphabetical", 1, "Discards the tile whose English name sorts first")
class Alphabetical(SimpleBot):
    def pick(self, obs, options):
        return next(options[t] for t in ALPHABETICAL if t in options)


@register("never-win", 1, "Refuses every win; otherwise random")
class NeverWin(SimpleBot):
    wants_win = False
    wants_riichi = False


@register("yes-man", 1, "Says yes to every win, call, kan, riichi and abort")
class YesMan(SimpleBot):
    wants_kyuushu = True

    def call(self, obs, mask):
        for a in (DAIMINKAN, PON, CHI_LOW, CHI_MID, CHI_HIGH):
            if mask >> a & 1:
                return a
        return PASS

    def self_kan(self, obs, kans):
        return kans[0]


@register("kan-addict", 1, "Kans whenever it legally can; random otherwise")
class KanAddict(SimpleBot):
    def call(self, obs, mask):
        return DAIMINKAN

    def self_kan(self, obs, kans):
        return kans[0]


@register("abort-enjoyer", 1, "Steers for abortive draws: kyuushu, four winds, four riichi")
class AbortEnjoyer(SimpleBot):
    wants_kyuushu = True

    def pick(self, obs, options):
        # suufon renda: everyone throws the same wind on the first go-around
        first = [ds[0] & 63 for ds in obs.discards if ds]
        untouched = all(len(ds) <= 1 for ds in obs.discards) and not any(obs.melds)
        if untouched:
            if first and first[0] in WINDS and first[0] in options:
                return options[first[0]]
            if not first:
                winds = [t for t in WINDS if t in options]
                if winds:
                    return options[winds[0]]
        # otherwise keep honors/terminals around for the next kyuushu
        keep = set(HONORS) | set(TERMINALS)
        return self.pick_from(options, [t for t in options if t not in keep])


@register("copycat", 1, "Throws the same tile the previous player just threw, if it can")
class Copycat(SimpleBot):
    def pick(self, obs, options):
        prev = obs.discards[(obs.player - 1) % 4]
        if prev and (prev[-1] & 63) in options:
            return options[prev[-1] & 63]
        return super().pick(obs, options)


@register("trend-follower", 1, "Throws the tile type most common in all the ponds")
class TrendFollower(SimpleBot):
    def pick(self, obs, options):
        pond = pond_counts(obs)
        top = max(pond[t] for t in options)
        return self.pick_from(options, [t for t in options if pond[t] == top])


@register("contrarian", 1, "Throws the tile type least seen in the ponds")
class Contrarian(SimpleBot):
    def pick(self, obs, options):
        pond = pond_counts(obs)
        low = min(pond[t] for t in options)
        return self.pick_from(options, [t for t in options if pond[t] == low])


@register("dora-hoarder", 1, "Never lets go of dora or red fives; random otherwise")
class DoraHoarder(SimpleBot):
    def pick(self, obs, options):
        dora = dora_types(obs)
        # a red five is only offered when no plain five is held: keep it too
        junk = [t for t, a in options.items() if t not in dora and a < DISCARD_AKA]
        return self.pick_from(options, junk)


@register("honor-dumper", 1, "Honors first, then terminals, then anything (the beginner)")
class HonorDumper(SimpleBot):
    def pick(self, obs, options):
        for group in (HONORS, TERMINALS):
            sel = [t for t in group if t in options]
            if sel:
                return options[self.rng.choice(sel)]
        return super().pick(obs, options)


@register("honor-hoarder", 1, "Never discards an honor tile if it has anything else")
class HonorHoarder(SimpleBot):
    def pick(self, obs, options):
        return self.pick_from(options, [t for t in options if t < 27])
