"""Tier 3: single-yaku obsessions (#87).

Every bot here is an :class:`Obsessed`: it declares which tile types it is willing to keep
(``allowed``), which held tiles it never throws (``protected``) and how close its hand is
to the goal (``goal_shanten``). It throws disallowed tiles first, then whatever keeps the
goal shanten lowest, and calls only what moves it toward the goal.
"""

from ...actions import CHI_HIGH, CHI_LOW, CHI_MID, DISCARD_AKA, PASS, PON
from ...agents import chi_types
from ...hand import shanten_chiitoitsu, shanten_kokushi, shanten_regular, suit_keys
from ..registry import register
from .base import SimpleBot, dora_types

HONORS = frozenset(range(27, 34))
DRAGONS = frozenset((31, 32, 33))
YAOCHUU = frozenset((0, 8, 9, 17, 18, 26, *range(27, 34)))
SIMPLES = frozenset(t for t in range(27) if t % 9 not in (0, 8))
CHANTA = frozenset(t for t in range(27) if t % 9 in (0, 1, 2, 6, 7, 8)) | HONORS
CHI_ACTIONS = (CHI_LOW, CHI_MID, CHI_HIGH)


def suit_tiles(s: int) -> frozenset:
    return frozenset(range(9 * s, 9 * s + 9))


def dominant_suit(c) -> int:
    return max(range(3), key=lambda s: (sum(c[9 * s : 9 * s + 9]), -s))


def value_honors(obs) -> frozenset:
    return DRAGONS | {27 + obs.seat_wind, 27 + obs.round_wind}


def toitoi_shanten(c, needed: int) -> int:
    """Shanten toward ``needed`` triplets + a pair, from triplets/pairs/singles."""
    trips = sum(1 for x in c if x >= 3)
    pairs = sum(1 for x in c if x == 2)
    singles = sum(1 for x in c if x == 1)
    cost, m = 0, needed
    use = min(trips, m)
    m -= use
    use = min(pairs, m)  # a pair needs one more copy
    cost += use
    pairs -= use
    m -= use
    use = min(singles, m)
    cost += 2 * use
    singles -= use
    m -= use
    cost += 3 * m  # nothing left to build from
    if not (pairs or trips > needed):  # the head
        cost += 1 if singles else 2
    return cost - 1


class Obsessed(SimpleBot):
    open_ok = True  # may call at all
    call_chi = True

    def allowed(self, obs) -> frozenset | None:
        return None

    def protected(self, obs) -> frozenset:
        return frozenset()

    def goal_shanten(self, obs, c, needed: int) -> int:
        allowed = self.allowed(obs)
        if allowed is not None:
            c = [x if t in allowed else 0 for t, x in enumerate(c)]
        return shanten_regular(suit_keys(c), needed)

    # -- decisions --

    def pick(self, obs, options):
        c = obs.counts[:]
        allowed = self.allowed(obs)
        if allowed is not None:
            junk = [t for t in options if t not in allowed]
            if junk:
                fewest = min(c[t] for t in junk)  # break up singles before pairs
                return options[self.rng.choice([t for t in junk if c[t] == fewest])]
        keep = self.protected(obs)
        cands = [t for t in options if t not in keep] or list(options)
        needed = 4 - len(obs.melds[obs.player])
        dora = dora_types(obs)
        best, picks = None, []
        for t in cands:
            c[t] -= 1
            key = (self.goal_shanten(obs, c, needed), t in dora, options[t] >= DISCARD_AKA)
            c[t] += 1
            if best is None or key < best:
                best, picks = key, [t]
            elif key == best:
                picks.append(t)
        return options[self.rng.choice(picks)]

    def call(self, obs, mask):
        if not self.open_ok:
            return PASS
        t = obs.call_tile
        allowed = self.allowed(obs)
        if allowed is not None and t not in allowed:
            return PASS
        c = obs.counts[:]
        needed = 4 - len(obs.melds[obs.player])
        now = self.goal_shanten(obs, c, needed)
        opts = [(PON, (t, t))] if mask >> PON & 1 else []
        if self.call_chi:
            opts += [(a, chi_types(t, a)) for a in CHI_ACTIONS if mask >> a & 1]
        for a, used in opts:
            if allowed is not None and any(u not in allowed for u in used):
                continue
            for u in used:
                c[u] -= 1
            s = self.goal_shanten(obs, c, needed - 1)
            for u in used:
                c[u] += 1
            if s < now:
                return a
        return PASS


@register("chiitoitsu-only", 3, "Collects seven pairs, nothing else")
class ChiitoitsuOnly(Obsessed):
    open_ok = False

    def goal_shanten(self, obs, c, needed):
        return shanten_chiitoitsu(c)


@register("kokushi-only", 3, "Chases thirteen orphans every single hand")
class KokushiOnly(Obsessed):
    open_ok = False

    def allowed(self, obs):
        return YAOCHUU

    def goal_shanten(self, obs, c, needed):
        return shanten_kokushi(c)


@register("tanyao-only", 3, "All simples: dumps terminals and honors, open tanyao calls")
class TanyaoOnly(Obsessed):
    def allowed(self, obs):
        return SIMPLES


@register("honitsu-fanatic", 3, "Keeps its longest suit plus honors, dumps the rest")
class HonitsuFanatic(Obsessed):
    def allowed(self, obs):
        return suit_tiles(dominant_suit(obs.counts)) | HONORS


@register("chinitsu-or-bust", 3, "One suit, no honors, ever")
class ChinitsuOrBust(Obsessed):
    def allowed(self, obs):
        return suit_tiles(dominant_suit(obs.counts))


@register("toitoi-hunter", 3, "Pons everything and keeps pairs")
class ToitoiHunter(Obsessed):
    call_chi = False

    def goal_shanten(self, obs, c, needed):
        return toitoi_shanten(c, needed)


@register("yakuhai-only", 3, "Hoards dragons and value winds, pons them on sight")
class YakuhaiOnly(Obsessed):
    def allowed(self, obs):
        return frozenset(range(27)) | value_honors(obs)

    def protected(self, obs):
        return value_honors(obs)

    def call(self, obs, mask):
        if obs.call_tile in value_honors(obs) and mask >> PON & 1:
            return PON
        if any(m[1] in value_honors(obs) for m in obs.melds[obs.player] if m[0]):
            return super().call(obs, mask)
        return PASS


@register("pinfu-purist", 3, "Closed, no honors, sequences only")
class PinfuPurist(Obsessed):
    open_ok = False

    def allowed(self, obs):
        return frozenset(range(27))


@register("chanta-child", 3, "Every block must touch a terminal or an honor")
class ChantaChild(Obsessed):
    def allowed(self, obs):
        return CHANTA


@register("sanshoku-seeker", 3, "Locks onto the best mixed triple sequence")
class SanshokuSeeker(Obsessed):
    def protected(self, obs):
        c = obs.counts
        n = max(range(7), key=lambda n: sum(c[9 * s + n + i] > 0 for s in range(3)
                                            for i in range(3)))  # fmt: skip
        return frozenset(9 * s + n + i for s in range(3) for i in range(3))


@register("ittsu-seeker", 3, "One straight 1-9 in a single suit")
class IttsuSeeker(Obsessed):
    def protected(self, obs):
        c = obs.counts
        s = max(range(3), key=lambda s: (sum(c[9 * s + i] > 0 for i in range(9)), -s))
        return suit_tiles(s)


@register("dora-maximizer", 3, "Builds around dora and red fives; never throws them")
class DoraMaximizer(Obsessed):
    def protected(self, obs):
        return frozenset(dora_types(obs))

    def pick(self, obs, options):
        plain = {t: a for t, a in options.items() if a < DISCARD_AKA}
        return super().pick(obs, plain or options)


@register("yakuman-or-bust", 3, "Picks the nearest yakuman and never settles for less")
class YakumanOrBust(Obsessed):
    def _goal(self, obs) -> str:
        c = obs.counts
        orphans = sum(c[t] > 0 for t in YAOCHUU)
        honors = sum(c[t] for t in HONORS)
        dragons = sum(c[t] for t in DRAGONS)
        if not obs.melds[obs.player] and orphans >= 9:
            return "kokushi"
        if honors >= 8:
            return "tsuuiisou"
        if dragons >= 5:
            return "daisangen"
        return "suuankou"

    def allowed(self, obs):
        g = self._goal(obs)
        return YAOCHUU if g == "kokushi" else (HONORS if g == "tsuuiisou" else None)

    def protected(self, obs):
        return DRAGONS if self._goal(obs) == "daisangen" else frozenset()

    def goal_shanten(self, obs, c, needed):
        g = self._goal(obs)
        if g == "kokushi":
            return shanten_kokushi(c)
        if g in ("suuankou", "tsuuiisou"):
            return toitoi_shanten([x if g != "tsuuiisou" or t >= 27 else 0
                                   for t, x in enumerate(c)], needed)  # fmt: skip
        return super().goal_shanten(obs, c, needed)

    def call(self, obs, mask):
        g = self._goal(obs)
        if g in ("kokushi", "suuankou"):
            return PASS
        if mask >> PON & 1 and obs.call_tile in (DRAGONS if g == "daisangen" else HONORS):
            return PON
        return PASS
