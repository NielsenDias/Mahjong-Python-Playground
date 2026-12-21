"""More Elo World personalities (#124): no-brain quirks, push/fold and riichi habits,
more single-yaku dreams, and moods.

Each bot changes one or two hooks of :class:`~.base.SimpleBot`, the stock heuristic
(:class:`~.tier2._Personality`) or :class:`~.tier3.Obsessed`.
"""

from ...actions import DISCARD_AKA, PASS, PON, RON
from ...agents import WIN_BITS, dora_from_indicator
from ...scoring import meld_types
from ..registry import register
from .base import SimpleBot, discard_options, dora_types
from .tier2 import _others, _own_discards, _Personality, _WaitPicker
from .tier3 import YAOCHUU, Obsessed, toitoi_shanten
from .tier4 import _Targeter

WINDS = frozenset((27, 28, 29, 30))
JUNCHAN = frozenset(t for t in range(27) if t % 9 in (0, 1, 2, 6, 7, 8))


def _dora_count(obs) -> int:
    """Dora (by indicator) and red fives in hand and melds."""
    # one entry per indicator: two indicators pointing at the same tile count it twice
    dt = [dora_from_indicator(i >> 2) for i in obs.dora_indicators]
    n = sum(obs.counts[t] for t in dt) + bin(obs.aka).count("1")
    for kind, t, _f, red in obs.melds[obs.player]:
        n += sum(dt.count(x) for x in meld_types(kind, t)) + (1 if red else 0)
    return n


# --- tier 1: no-brain quirks ------------------------------------------------------------


@register("pair-breaker", 1, "Splits its pairs first; random otherwise")
class PairBreaker(SimpleBot):
    def pick(self, obs, options):
        return self.pick_from(options, [t for t in options if obs.counts[t] >= 2])


def _isolated(c, t: int) -> bool:
    if c[t] != 1:
        return False
    if t >= 27:
        return True
    r = t % 9
    return not any(0 <= r + d <= 8 and c[t + d] for d in (-2, -1, 1, 2))


@register("loner-dumper", 1, "Throws tiles with no neighbours first; random otherwise")
class LonerDumper(SimpleBot):
    def pick(self, obs, options):
        c = obs.counts
        return self.pick_from(options, [t for t in options if _isolated(c, t)])


@register("suit-roulette", 1, "Spins a suit each hand and dumps it first; random otherwise")
class SuitRoulette(SimpleBot):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.suit = 0

    def observe(self, obs, event):
        if event[0] == "round_start":
            self.suit = self.rng.choice([0, 1, 2])

    def pick(self, obs, options):
        lo = 9 * self.suit
        return self.pick_from(options, [t for t in options if lo <= t < lo + 9])


@register("middle-child", 1, "Always throws the middle tile of its sorted hand")
class MiddleChild(SimpleBot):
    def pick(self, obs, options):
        ts = sorted(options)
        return options[ts[len(ts) // 2]]


@register("dora-dumper", 1, "Throws dora and red fives first (bad luck, it says); random otherwise")
class DoraDumper(SimpleBot):
    def pick(self, obs, options):
        reds = [a for a in options.values() if a >= DISCARD_AKA]
        if reds:
            return self.rng.choice(reds)
        return self.pick_from(options, [t for t in options if t in dora_types(obs)])


# --- tier 2: push/fold and riichi habits on the stock heuristic ---------------------------


@register("menzen-purist", 2, "Heuristic that never calls chi, pon or open kan")
class MenzenPurist(_Personality):
    def _call(self, obs, mask, threats):
        return PASS


@register("kan-hater", 2, "Heuristic that never declares a kan")
class KanHater(_Personality):
    def _kan(self, obs, mask, c, k, needed, s_now):
        return None


@register("two-shanten-pusher", 2, "Heuristic that pushes up to two away; folds from three away")
class TwoShantenPusher(_Personality):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.fold_shanten = 2


@register("tenpai-folder", 2, "Heuristic that folds to riichi even when tenpai (unless in riichi)")
class TenpaiFolder(_Personality):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.fold_shanten = -1  # folds when s_now - 1 >= -1, i.e. even from tenpai


@register("dealer-pusher", 2, "Never folds as dealer; the stock heuristic otherwise")
class DealerPusher(_Personality):
    def _defending(self, obs, threats, s_now):
        return obs.dealer != obs.player and super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        return obs.dealer != obs.player and super()._pass_calls(obs, threats)


LATE_DAMA = 10


@register("late-dama", 2, f"Riichi only before its {LATE_DAMA}th discard; silent tenpai after")
class LateDama(_Personality):
    def _riichi_ok(self, obs):
        return _own_discards(obs) < LATE_DAMA


@register("first-riichi-only", 2, "Riichi only when nobody else has; silent tenpai otherwise")
class FirstRiichiOnly(_Personality):
    def _riichi_ok(self, obs):
        return not any(obs.riichi[q] for q in _others(obs))


@register("riichi-follower", 2, "Silent tenpai by default; riichi only to answer someone's riichi")
class RiichiFollower(_Personality):
    def _riichi_ok(self, obs):
        return any(obs.riichi[q] for q in _others(obs))


@register("mangan-or-fold", 2, "Against riichi folds anything with fewer than 2 dora, even tenpai")
class ManganOrFold(_Personality):
    def _defending(self, obs, threats, s_now):
        if not threats or obs.riichi[obs.player]:
            return False
        return _dora_count(obs) < 2 or super()._defending(obs, threats, s_now)


@register("sakigiri", 2, "Among equal discards cuts middle tiles early, saves edges and honors")
class Sakigiri(_Personality):
    """Ahead-of-time cutting: a middle tile thrown before any riichi can't deal in, while
    terminals and honors kept back stay useful as safe tiles later."""

    def _value(self, obs, t, a):
        v = super()._value(obs, t, a)
        if t in dora_types(obs) or a >= DISCARD_AKA or self._threats(obs):
            return v  # still keeps dora and red fives; once threatened, plays normally
        return -v


@register("trap-setter", 2, "Riichi waits it picks look safe: honors or suji of its own discards")
class TrapSetter(_WaitPicker):
    def _wait_score(self, obs, ws):
        own = {d & 63 for d in obs.discards[obs.player]}
        traps = sum(
            w >= 27 or (w % 9 >= 3 and w - 3 in own) or (w % 9 <= 5 and w + 3 in own)
            for w in ws
        )  # fmt: skip
        return traps + 0.01 * len(ws)


# --- tier 3: more single-yaku dreams -----------------------------------------------------


@register("honroutou-dreamer", 3, "Only terminals and honors, in triplets; pons them all")
class HonroutouDreamer(Obsessed):
    call_chi = False

    def allowed(self, obs):
        return YAOCHUU

    def goal_shanten(self, obs, c, needed):
        return toitoi_shanten([x if t in YAOCHUU else 0 for t, x in enumerate(c)], needed)


@register("wind-collector", 3, "Never lets go of a wind and pons every wind it can")
class WindCollector(Obsessed):
    call_chi = False

    def protected(self, obs):
        return WINDS

    def call(self, obs, mask):
        return PON if obs.call_tile in WINDS and mask >> PON & 1 else PASS


@register("junchan-seeker", 3, "Every block holds a 1 or 9, no honors at all")
class JunchanSeeker(Obsessed):
    def allowed(self, obs):
        return JUNCHAN


@register("sanankou-seeker", 3, "Keeps pairs and triplets closed, never calls: concealed triplets")
class SanankouSeeker(Obsessed):
    open_ok = False

    def goal_shanten(self, obs, c, needed):
        return toitoi_shanten(c, needed)


# --- tier 4: moods and manners ------------------------------------------------------------


@register("pacifist", 4, "Never takes a ron: it only wins by tsumo")
class Pacifist(_Personality):
    def act(self, obs, mask):
        no_ron = mask & ~(1 << RON)
        return super().act(obs, no_ron or mask)


@register("mood-swing", 4, "Flips a coin every hand: all-out push or dead-safe fold")
class MoodSwing(_Personality):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.push = True

    def observe(self, obs, event):
        if event[0] == "round_start":
            self.push = self.rng.choice([True, False])

    def _threats(self, obs):
        return super()._threats(obs) if self.push else _others(obs)

    def _defending(self, obs, threats, s_now):
        return not self.push

    def _riichi_ok(self, obs):
        return self.push

    def _pass_calls(self, obs, threats):
        return not self.push


@register("sore-winner", 4, "After winning a hand, plays the next one dead safe")
class SoreWinner(_Personality):
    def __init__(self, seed: int = 0) -> None:
        super().__init__(seed)
        self.guard = False

    def observe(self, obs, event):
        kind, _seat, r = event
        if kind == "round_end":
            self.guard = obs.player in r.winners

    def _threats(self, obs):
        return _others(obs) if self.guard else super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        if self.guard:
            return not obs.riichi[obs.player]
        return super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        return self.guard or super()._pass_calls(obs, threats)


NERVOUS = 15000


@register("nervous-wreck", 4, f"Below {NERVOUS} points folds to any riichi or open hand")
class NervousWreck(_Personality):
    def _low(self, obs):
        return obs.scores[obs.player] < NERVOUS

    def _threats(self, obs):
        if self._low(obs):
            return [q for q in _others(obs) if obs.riichi[q] or obs.melds[q]]
        return super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        if self._low(obs):
            return bool(threats) and not obs.riichi[obs.player]
        return super()._defending(obs, threats, s_now)


@register("night-owl", 4, "Half asleep in the East (random tiles), the heuristic in the South")
class NightOwl(_Personality):
    def act(self, obs, mask):
        if obs.round_wind == 0 and not mask & WIN_BITS and not obs.riichi_declaring:
            options = discard_options(mask)
            if options:
                return self.rng.choice(list(options.values()))
        return super().act(obs, mask)


@register("procrastinator", 4, "Keeps whatever it just drew unless throwing it is strictly better")
class Procrastinator(_Personality):
    def _value(self, obs, t, a):
        v = super()._value(obs, t, a)
        return v + 100 if obs.drawn >= 0 and obs.drawn >> 2 == t else v


@register("sniper", 4, "Only rons the leader; never folds to the leader's riichi")
class Sniper(_Targeter):
    strict = True

    def target(self, obs):
        return max(_others(obs), key=lambda q: (obs.scores[q], -q))
