"""Tier 2: speed and push/fold personalities built on shanten (#86).

Most are :class:`~mahjong_playground.agents.HeuristicAgent` with one policy hook changed.
"""

from ...actions import CHI_HIGH, CHI_LOW, CHI_MID, PASS, PON
from ...agents import WIN_BITS, HeuristicAgent, _Rng, chi_types
from ...hand import TYPE_SUIT, TYPE_WEIGHT, shanten, waits
from ..registry import register
from .base import SimpleBot, discard_options

TURNS = 6  # "early" = fewer than this many own discards


def _others(obs) -> list[int]:
    return [q for q in range(4) if q != obs.player]


def _own_discards(obs) -> int:
    return len(obs.discards[obs.player])


def _after_discards(obs, options):
    """Yield (tile type, action, counts, keys) with that tile removed (shared buffers)."""
    c, k = obs.counts[:], obs.keys[:]
    for t, a in options.items():
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        c[t] -= 1
        k[s] -= w
        yield t, a, c, k
        c[t] += 1
        k[s] += w


def _closed(obs) -> bool:
    return all(m[0] == 3 for m in obs.melds[obs.player])


class _Personality(HeuristicAgent):
    def __init__(self, seed: int = 0) -> None:
        super().__init__()
        self.rng = _Rng(seed)


@register("greedy-shanten", 2, "Lowest shanten, random among ties; no ukeire, no defense")
class GreedyShanten(SimpleBot):
    def pick(self, obs, options):
        needed = 4 - len(obs.melds[obs.player])
        best, picks = 99, []
        for _t, a, c, k in _after_discards(obs, options):
            s = shanten(c, k, needed)
            if s < best:
                best, picks = s, [a]
            elif s == best:
                picks.append(a)
        return self.rng.choice(picks)


@register("full-push", 2, "Heuristic with defense removed: never folds")
class FullPush(_Personality):
    def _defending(self, obs, threats, s_now):
        return False

    def _pass_calls(self, obs, threats):
        return False


@register("betaori-wall", 2, "Always throws its safest tile; never riichi, never calls")
class BetaoriWall(_Personality):
    def _threats(self, obs):
        return _others(obs)

    def _defending(self, obs, threats, s_now):
        return True

    def _riichi_ok(self, obs):
        return False

    def _pass_calls(self, obs, threats):
        return True


@register("speed-demon", 2, "Calls anything that lowers shanten, yaku or not")
class SpeedDemon(_Personality):
    def _call(self, obs, mask, threats):
        p, t = obs.player, obs.call_tile
        c, k = obs.counts[:], obs.keys[:]
        needed = 4 - len(obs.melds[p])
        s_now = shanten(c, k, needed)
        options = []
        if mask >> PON & 1:
            options.append((PON, (t, t)))
        options += [(a, chi_types(t, a)) for a in (CHI_LOW, CHI_MID, CHI_HIGH) if mask >> a & 1]
        for a, used in options:
            for u in used:
                c[u] -= 1
                k[TYPE_SUIT[u]] -= TYPE_WEIGHT[u]
            s = shanten(c, k, needed - 1)
            for u in used:
                c[u] += 1
                k[TYPE_SUIT[u]] += TYPE_WEIGHT[u]
            if s < s_now:
                return a
        return PASS


@register("dama-only", 2, "Heuristic that never declares riichi")
class DamaOnly(_Personality):
    def _riichi_ok(self, obs):
        return False


@register("riichi-spammer", 2, "Riichi on any tenpai with any wait, never folds")
class RiichiSpammer(FullPush):
    def act(self, obs, mask):
        if obs.riichi_declaring and not mask & WIN_BITS:
            return self.rng.choice(list(discard_options(mask).values()))
        return super().act(obs, mask)


@register("early-bird", 2, f"Plays for speed for {TURNS} turns, then folds the rest of the hand")
class EarlyBird(_Personality):
    def _late(self, obs):
        return _own_discards(obs) >= TURNS

    def _threats(self, obs):
        return _others(obs) if self._late(obs) else super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        if self._late(obs):
            return not obs.riichi[obs.player]
        return super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        return self._late(obs) or bool(threats)


@register("late-bloomer", 2, f"Plays dead safe for {TURNS} turns, then pushes everything")
class LateBloomer(_Personality):
    def _early(self, obs):
        return _own_discards(obs) < TURNS

    def _threats(self, obs):
        return _others(obs) if self._early(obs) else super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        return self._early(obs)

    def _pass_calls(self, obs, threats):
        return self._early(obs)


@register("keishiki-tenpai", 2, "Builds tenpai for the draw; only wins on the last 4 tiles")
class KeishikiTenpai(_Personality):
    def act(self, obs, mask):
        if mask & WIN_BITS and obs.tiles_left > 4:
            mask &= ~WIN_BITS
        return super().act(obs, mask)

    def _riichi_ok(self, obs):
        return False

    def _pass_calls(self, obs, threats):
        return True


@register("coward", 2, "Folds the moment anyone calls or declares riichi")
class Coward(_Personality):
    def _threats(self, obs):
        return [q for q in _others(obs) if obs.riichi[q] or obs.melds[q]]

    def _defending(self, obs, threats, s_now):
        return bool(threats) and not obs.riichi[obs.player]


@register("genbutsu-purist", 2, "Throws a tile every opponent already threw, whenever it has one")
class GenbutsuPurist(_Personality):
    def act(self, obs, mask):
        if not mask & WIN_BITS and not obs.riichi[obs.player]:
            options = discard_options(mask)
            if options and not obs.riichi_declaring:
                ponds = [{d & 63 for d in obs.discards[q]} for q in _others(obs)]
                safe = [a for t, a in options.items() if all(t in pd for pd in ponds)]
                if safe:
                    return self.rng.choice(safe)
        return super().act(obs, mask)


@register("riichi-hater", 2, "Pushes through every riichi, but folds to open three-meld hands")
class RiichiHater(_Personality):
    """Riichi is a bluff to it; big open hands are what it respects."""

    def _threats(self, obs):
        return [q for q in _others(obs) if not obs.riichi[q] and len(obs.melds[q]) >= 3]


class _WaitPicker(_Personality):
    """Chooses its riichi discard by a wait preference; skips riichi if none qualifies."""

    def _wait_score(self, obs, ws: list[int]) -> float | None:
        raise NotImplementedError

    def _best(self, obs, options):
        best, best_s = None, None
        for _t, a, c, k in _after_discards(obs, options):
            ws = waits(c, k, _closed(obs))
            s = self._wait_score(obs, ws) if ws else None
            if s is not None and (best_s is None or s > best_s):
                best, best_s = a, s
        return best

    def _riichi_ok(self, obs):
        # the riichi mask is only offered with 14 tiles; any qualifying discard?
        mask_all = sum(1 << t for t in range(34) if obs.counts[t])
        return self._best(obs, discard_options(mask_all)) is not None

    def act(self, obs, mask):
        if obs.riichi_declaring and not mask & WIN_BITS:
            a = self._best(obs, discard_options(mask))
            if a is not None:
                return a
        return super().act(obs, mask)


@register("bad-wait-lover", 2, "Riichis only on single-tile waits (kanchan, penchan, tanki)")
class BadWaitLover(_WaitPicker):
    def _wait_score(self, obs, ws):
        return 1.0 if len(ws) == 1 else None


@register("furiten-fan", 2, "Never folds; prefers riichi waits on tiles it already threw")
class FuritenFan(_WaitPicker):
    def _wait_score(self, obs, ws):
        own = {d & 63 for d in obs.discards[obs.player]}
        return sum(w in own for w in ws) + 0.01 * len(ws)

    def _defending(self, obs, threats, s_now):
        return False


BASELINE_PUSH, BASELINE_FOLD = 6, 9  # own-discard thresholds


def _open_threats(obs) -> list[int]:
    """Riichi players plus anyone showing three or more melds."""
    return [q for q in _others(obs) if obs.riichi[q] or len(obs.melds[q]) >= 3]


@register(
    "baseline",
    2,
    f"Reference player: pushes for {BASELINE_PUSH} turns, folds to any threat after "
    f"{BASELINE_FOLD} from two away",
)
class Baseline(_Personality):
    """Middle-of-the-road reference for ``mahjong-profile``.

    Early (< BASELINE_PUSH own discards) it only folds from 4+ shanten; mid hand it plays
    the stock heuristic; late (>= BASELINE_FOLD) it also fears three-meld hands and folds
    everything two or more from tenpai.
    """

    def _turn(self, obs):
        return _own_discards(obs)

    def _threats(self, obs):
        return _open_threats(obs) if self._turn(obs) >= BASELINE_FOLD else super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        if not threats or obs.riichi[obs.player]:
            return False
        turn = self._turn(obs)
        if turn < BASELINE_PUSH:
            return s_now - 1 >= 3
        if turn >= BASELINE_FOLD:
            return s_now - 1 >= 1
        return super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        return bool(threats) and self._turn(obs) >= BASELINE_PUSH
