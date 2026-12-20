"""Tier 4: table politics and impressions of real people (#88).

Targeting bots pick a victim seat (``target``) and then: never fold against the victim's
riichi (they want that fight), call a pon when it skips the victim's turn without hurting
their own hand, and (``strict``) only take a ron from the victim.
"""

from ...actions import DISCARD_AKA, FIVES, PASS, PON, RON
from ...agents import WIN_BITS
from ...hand import TYPE_SUIT, TYPE_WEIGHT, shanten
from ..registry import register
from .base import SimpleBot, discard_options
from .tier2 import SpeedDemon, _others, _Personality
from .tier3 import DRAGONS, Obsessed

FIVES_TYPES = frozenset(FIVES)

# --- targeting ---------------------------------------------------------------------------


def _skips(obs, victim: int) -> bool:
    """Would calling now skip ``victim``'s next turn? (They sit between the discarder and
    us in turn order.)"""
    d, p = obs.last_discarder, obs.player
    if d < 0 or victim in (d, p):
        return False
    return 0 < (victim - d) % 4 < (p - d) % 4


class _Targeter(_Personality):
    strict = False  # ron only off the target

    def target(self, obs) -> int | None:
        raise NotImplementedError

    def act(self, obs, mask):
        v = self.target(obs)
        if self.strict and v is not None and mask >> RON & 1 and obs.last_discarder != v:
            mask &= ~(1 << RON)
        return super().act(obs, mask)

    def _threats(self, obs):
        v = self.target(obs)
        return [q for q in super()._threats(obs) if q != v]

    def _call(self, obs, mask, threats):
        v = self.target(obs)
        if v is not None and mask >> PON & 1 and _skips(obs, v):
            p, t = obs.player, obs.call_tile
            c, k = obs.counts[:], obs.keys[:]
            needed = 4 - len(obs.melds[p])
            before = shanten(c, k, needed)
            c[t] -= 2
            k[TYPE_SUIT[t]] -= 2 * TYPE_WEIGHT[t]
            after = shanten(c, k, needed - 1)
            if after <= before:
                return PON
        return super()._call(obs, mask, threats)


@register("hitman", 4, "Only rons the player across; never folds to their riichi")
class Hitman(_Targeter):
    strict = True

    def target(self, obs):
        return (obs.player + 2) % 4


@register("bully", 4, "Targets whoever has the fewest points")
class Bully(_Targeter):
    def target(self, obs):
        return min(_others(obs), key=lambda q: (obs.scores[q], q))


@register("robin-hood", 4, "Targets whoever is leading")
class RobinHood(_Targeter):
    def target(self, obs):
        return max(_others(obs), key=lambda q: (obs.scores[q], -q))


@register("dealer-hater", 4, "Targets the dealer and pons to skip their turns")
class DealerHater(_Targeter):
    def target(self, obs):
        return None if obs.dealer == obs.player else obs.dealer


@register("grudge-holder", 4, "Targets whoever last took points off it")
class GrudgeHolder(_Targeter):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.grudge = None

    def observe(self, obs, event):
        kind, _seat, r = event
        if kind != "round_end" or not r.winners or obs.player in r.winners:
            return
        if r.loser == obs.player or r.kind == "tsumo":
            self.grudge = r.winners[0]

    def target(self, obs):
        return self.grudge


@register("kingmaker", 4, "Feeds the next player whenever they look ready")
class Kingmaker(_Personality):
    def act(self, obs, mask):
        v = (obs.player + 1) % 4
        ready = obs.riichi[v] or len(obs.melds[v]) >= 2
        if ready and not mask & WIN_BITS and not obs.riichi[obs.player]:
            options = discard_options(mask)
            if options and not obs.riichi_declaring:
                unseen = self._unseen(obs)
                worst = max(options, key=lambda t: self._danger(obs, t, [v], unseen))
                return options[worst]
        return super().act(obs, mask)

    def _call(self, obs, mask, threats):
        return PASS  # never steal the kingmaker's protege's tiles


@register("placement-sitter", 4, "Folds everything in 1st place, pushes everything in 4th")
class PlacementSitter(_Personality):
    def _rank(self, obs) -> int:
        me = obs.scores[obs.player]
        return sum(1 for q in _others(obs) if obs.scores[q] > me)

    def _threats(self, obs):
        return _others(obs) if self._rank(obs) == 0 else super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        r = self._rank(obs)
        if r == 0:
            return not obs.riichi[obs.player]
        if r == 3:
            return False
        return super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        r = self._rank(obs)
        return r == 0 or (r != 3 and bool(threats))


@register("tilt", 4, "Solid until it deals in, then reckless for the next three hands")
class Tilt(_Personality):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.tilted = 0

    def observe(self, obs, event):
        kind, _seat, r = event
        if kind == "round_end":
            if self.tilted:
                self.tilted -= 1
            if r.loser == obs.player:
                self.tilted = 3

    def act(self, obs, mask):
        if self.tilted and not mask & WIN_BITS and not obs.riichi_declaring:
            options = discard_options(mask)
            if options and self.rng.g.next() % 10 < 3:
                return self.rng.choice(list(options.values()))
        return super().act(obs, mask)

    def _defending(self, obs, threats, s_now):
        return False if self.tilted else super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        return False if self.tilted else super()._pass_calls(obs, threats)


@register("superstitious", 4, "Throws 4s first (unlucky), never lets go of 7s and 8s (lucky)")
class Superstitious(SimpleBot):
    def pick(self, obs, options):
        fours = [t for t in options if t < 27 and t % 9 == 3]
        if fours:
            return options[self.rng.choice(fours)]
        unlucky_ok = [t for t in options if not (t < 27 and t % 9 in (6, 7))] or list(options)
        c, k = obs.counts[:], obs.keys[:]
        needed = 4 - len(obs.melds[obs.player])
        best, picks = 99, []
        for t in unlucky_ok:
            s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
            c[t] -= 1
            k[s] -= w
            sh = shanten(c, k, needed)
            c[t] += 1
            k[s] += w
            if sh < best:
                best, picks = sh, [t]
            elif sh == best:
                picks.append(t)
        return options[self.rng.choice(picks)]


@register("grandma", 4, "Keeps the pretty tiles (dragons, red fives), pons only dragons, no riichi")
class Grandma(Obsessed):
    wants_riichi = False

    def protected(self, obs):
        return DRAGONS

    def pick(self, obs, options):
        plain = {t: a for t, a in options.items() if a < DISCARD_AKA}
        return super().pick(obs, plain or options)

    def call(self, obs, mask):
        return PON if obs.call_tile in DRAGONS else PASS


@register("red-five-kid", 4, "Worships red fives: keeps every five, breaks any hand for them")
class RedFiveKid(Obsessed):
    def protected(self, obs):
        return FIVES_TYPES

    def pick(self, obs, options):
        plain = {t: a for t, a in options.items() if a < DISCARD_AKA}
        return super().pick(obs, plain or options)


@register("terminal-phobe", 4, "Hates 1s and 9s: throws them on sight")
class TerminalPhobe(Obsessed):
    def allowed(self, obs):
        return frozenset(t for t in range(34) if t >= 27 or t % 9 not in (0, 8))


@register("kamicha-grudge", 4, "Calls anything useful, but only from the player on its left")
class KamichaGrudge(_Personality):
    def _call(self, obs, mask, threats):
        if obs.last_discarder != (obs.player - 1) % 4:
            return PASS
        return SpeedDemon._call(self, obs, mask, threats)


@register("chatterbox", 4, "Pons everything it can to keep the game moving")
class Chatterbox(_Personality):
    def _call(self, obs, mask, threats):
        return PON if mask >> PON & 1 else super()._call(obs, mask, threats)


@register("overthinker", 4, "Heuristic that second-guesses into a random tile 20% of the time")
class Overthinker(_Personality):
    def act(self, obs, mask):
        if not mask & WIN_BITS and not obs.riichi_declaring and self.rng.g.next() % 5 == 0:
            options = discard_options(mask)
            if options:
                return self.rng.choice(list(options.values()))
        return super().act(obs, mask)
