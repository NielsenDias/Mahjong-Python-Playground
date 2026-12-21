"""'Plus' variants (#125): riichi-book-one and the stock heuristic with one extra rule
each, and with all of them, to measure in Elo what each rule is worth.

The rules are mixins over :class:`~mahjong_playground.agents.HeuristicAgent` hooks:

- :class:`Kabe`: a finer danger model for folding. Suji, no-chance (kabe) and one-chance
  reading per ryanmen side, honors by copies left, dora more dangerous.
- :class:`Mawashi`: while folding, any tile about as safe as a suji terminal counts as
  safe, so it keeps the hand moving (side-steps) instead of breaking it.
- :class:`Lookahead`: among the fastest discards, keep the one whose next draws lead to
  the widest tenpai (two-step acceptance), not just the most acceptance now.
- :class:`Placement`: the last hand of the game. A leader 4000+ points ahead folds to any
  riichi or big open hand; the player in last place never folds.

``ckpt:PATH?rules=...`` overlays the same rules on a trained network
(:mod:`~mahjong_playground.train.agent`).
"""

from ...actions import RIICHI
from ...agents import _ukeire_candidates
from ...engine import CALL
from ...hand import TYPE_SUIT, TYPE_WEIGHT, shanten
from ..registry import register
from .base import discard_options, dora_types
from .book import RiichiBookOne
from .tier2 import _others, _Personality

try:  # the C++ core scores every discard in one call; Lookahead bots need it
    from mahjong_core import discard_eval as _discard_eval
except ImportError:  # pragma: no cover - depends on the optional build
    _discard_eval = None

SAFE = 2  # danger per threat that Mawashi treats as safe (suji terminal, visible honor)
LOOK_TOP = 4  # candidates Lookahead compares (the best by acceptance now)
LEAD = 4000  # all-last lead the leader protects


def kabe_danger(obs, t: int, threats: list[int], unseen: list[int]) -> int:
    """Danger of throwing tile type ``t`` against ``threats`` (0 = safe)."""
    total = 0
    dora = t in dora_types(obs)
    for q in threats:
        pond = {d & 63 for d in obs.discards[q]}
        if t in pond:
            continue  # genbutsu
        if t >= 27:  # only tanki or shanpon
            d = 1 if unseen[t] <= 1 else (2 if unseen[t] == 2 else 3)
        else:
            r = t % 9
            sides, thin = 0, False
            # ryanmen/penchan from (t+1, t+2) and from (t-2, t-1): blocked by suji or kabe
            for ok, a, b, suji in ((r <= 6, t + 1, t + 2, t + 3 if r <= 5 else None),
                                   (r >= 2, t - 1, t - 2, t - 3 if r >= 3 else None)):  # fmt: skip
                if not ok or (suji is not None and suji in pond) or not unseen[a] or not unseen[b]:
                    continue
                sides += 1
                thin |= min(unseen[a], unseen[b]) == 1  # one-chance
            if sides == 0:
                d = 1 if r in (0, 8) else 2  # kanchan / tanki / shanpon only
            elif sides == 1:
                d = 5 if r in (0, 8) else 6
            else:
                d = 10
            if sides and thin:
                d -= 1
        total += d + (2 if dora else 0)
    return total


class Kabe:
    def _danger(self, obs, t, threats, unseen):
        return kabe_danger(obs, t, threats, unseen)


class Mawashi:
    def _danger(self, obs, t, threats, unseen):
        base = super()._danger
        # safe enough only if it is at most SAFE against every threat on its own
        if all(base(obs, t, [q], unseen) <= SAFE for q in threats):
            return 0
        return base(obs, t, threats, unseen)


class Placement:
    def _all_last(self, obs) -> bool:
        rules = getattr(self, "rules", None)
        last = 0 if rules is not None and rules.game_length == "tonpuusen" else 1
        return obs.round_wind >= last and obs.dealer == 3

    def _standing(self, obs) -> str:
        """'lead' (first by LEAD+), 'last' or '' (only in the last hand)."""
        if not self._all_last(obs):
            return ""
        me = obs.scores[obs.player]
        others = sorted((obs.scores[q] for q in _others(obs)), reverse=True)
        if me - others[0] >= LEAD:
            return "lead"
        return "last" if me < others[-1] else ""

    def _threats(self, obs):
        if self._standing(obs) == "lead":
            return [q for q in _others(obs) if obs.riichi[q] or len(obs.melds[q]) >= 2]
        return super()._threats(obs)

    def _defending(self, obs, threats, s_now):
        stand = self._standing(obs)
        if stand == "lead":
            return bool(threats) and not obs.riichi[obs.player]
        if stand == "last":
            return False
        return super()._defending(obs, threats, s_now)

    def _pass_calls(self, obs, threats):
        stand = self._standing(obs)
        if stand:
            return stand == "lead" and bool(threats)
        return super()._pass_calls(obs, threats)


class Lookahead:
    needs_core = True  # tests skip it without the C++ core

    def __init__(self, *args, **kw) -> None:
        if _discard_eval is None:  # never silently play as the base bot under its name
            raise RuntimeError("lookahead bots need the C++ core (pip install ./cpp)")
        super().__init__(*args, **kw)

    def act(self, obs, mask):
        a = super().act(obs, mask)
        if a >= RIICHI or obs.phase == CALL:
            return a
        p = obs.player
        c, k = obs.counts[:], obs.keys[:]
        needed = 4 - len(obs.melds[p])
        s_now = shanten(c, k, needed)
        if s_now <= 0 or self._defending(obs, self._threats(obs), s_now):
            return a
        options = discard_options(mask)
        if len(options) < 2:
            return a
        closed = not obs.melds[p] or all(m[0] == 3 for m in obs.melds[p])
        unseen = self._unseen(obs)
        sh, uk = _discard_eval(c, needed, unseen, closed, -1)
        best_sh = min(sh[t] for t in options)
        cands = sorted((t for t in options if sh[t] == best_sh), key=lambda t: -uk[t])
        cands = cands[:LOOK_TOP]
        if len(cands) < 2:
            return a
        scored = []
        for t in cands:
            c[t] -= 1
            k[TYPE_SUIT[t]] -= TYPE_WEIGHT[t]
            score = 0
            for w in _ukeire_candidates(c, closed):
                if not unseen[w] or c[w] >= 4:
                    continue
                c[w] += 1
                k[TYPE_SUIT[w]] += TYPE_WEIGHT[w]
                if shanten(c, k, needed) < best_sh:
                    unseen[w] -= 1
                    sh2, uk2 = _discard_eval(c, needed, unseen, closed, -1)
                    unseen[w] += 1
                    low = min(sh2[x] for x in range(34) if c[x])
                    score += (unseen[w]) * max(uk2[x] for x in range(34) if c[x] and sh2[x] == low)
                c[w] -= 1
                k[TYPE_SUIT[w]] -= TYPE_WEIGHT[w]
            c[t] += 1
            k[TYPE_SUIT[t]] += TYPE_WEIGHT[t]
            scored.append((score, t))
        top = max(s for s, _t in scored)
        mine = next((t for t, x in options.items() if x == a), None)
        if mine is not None and any(s == top and t == mine for s, t in scored):
            return a  # the base choice is among the best: keep its tie-breaks
        return options[next(t for s, t in scored if s == top)]


# --- riichi-book-one + one rule --------------------------------------------------------------


def _desc(base: str, rule: str) -> str:
    return f"{base} plus {rule}"


BOOK = "riichi-book-one"
RULES = {
    "kabe": "kabe/one-chance danger reading",
    "mawashi": "side-steps (keeps safe-enough tiles that keep the hand moving) when folding",
    "lookahead": "two-step tile efficiency",
    "placement": "last-hand placement sense",
}


@register("book-kabe", 2, _desc(BOOK, RULES["kabe"]))
class BookKabe(Kabe, RiichiBookOne):
    pass


@register("book-mawashi", 2, _desc(BOOK, RULES["mawashi"]))
class BookMawashi(Mawashi, RiichiBookOne):
    pass


@register("book-lookahead", 2, _desc(BOOK, RULES["lookahead"]))
class BookLookahead(Lookahead, RiichiBookOne):
    pass


@register("book-placement", 2, _desc(BOOK, RULES["placement"]))
class BookPlacement(Placement, RiichiBookOne):
    pass


@register("book-plus", 2, f"{BOOK} with all four extras: kabe, mawashi, lookahead, placement")
class BookPlus(Lookahead, Placement, Mawashi, Kabe, RiichiBookOne):
    pass


# --- heuristic + one rule ---------------------------------------------------------------------


@register("heuristic-kabe", 2, _desc("heuristic", RULES["kabe"]))
class HeuristicKabe(Kabe, _Personality):
    pass


@register("heuristic-mawashi", 2, _desc("heuristic", RULES["mawashi"]))
class HeuristicMawashi(Mawashi, _Personality):
    pass


@register("heuristic-lookahead", 2, _desc("heuristic", RULES["lookahead"]))
class HeuristicLookahead(Lookahead, _Personality):
    pass


@register("heuristic-placement", 2, _desc("heuristic", RULES["placement"]))
class HeuristicPlacement(Placement, _Personality):
    pass


@register(
    "heuristic-plus", 2, "heuristic with all four extras: kabe, mawashi, lookahead, placement"
)
class HeuristicPlus(Lookahead, Placement, Mawashi, Kabe, _Personality):
    pass
