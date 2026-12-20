"""Textbook players: bots that follow a strategy book's advice.

``riichi-book-one`` plays by the main rules of thumb in Daina Chiba's *Riichi Book 1*:

- **Efficiency.** Discard for the most tile acceptance. Among equal discards, cut lone
  guest winds first, then terminals, then the rest. Keep dora and red fives.
- **Riichi.** Declare riichi as soon as a closed hand is tenpai. Stay silent (dama) only
  when the hand already has a yaku and is worth about a mangan without riichi.
- **Calls.** Pon value honors. Open the hand for tanyao when it is nearly all simples and
  the call makes it faster. Never call into a hand with no yaku.
- **Push or fold** against a riichi or a dangerous open hand:
  - Fold from two or more away from tenpai.
  - At one away, push only an expensive hand (three or more dora) early in the hand.
  - When tenpai, push with a good wait or an expensive hand. With a bad, cheap wait,
    push early and fold late. Fold more readily against the dealer.
  - Safe tiles are chosen genbutsu first, then suji and honors that are mostly visible.
"""

from ...actions import CHI_HIGH, CHI_LOW, CHI_MID, PASS, PON
from ...agents import HeuristicAgent, chi_types
from ...hand import TYPE_SUIT, TYPE_WEIGHT, shanten, waits
from ...scoring import meld_types
from ..registry import register
from .base import dora_types

SIMPLE = frozenset(t for t in range(27) if t % 9 not in (0, 8))
GOOD_WAIT = 6  # unseen winning tiles for a "good" wait (a fresh ryanmen has 8)
LATE = 12  # own discards after which a cheap, bad-wait tenpai folds


def _own_discards(obs) -> int:
    return len(obs.discards[obs.player])


@register(
    "riichi-book-one",
    2,
    "Plays by Riichi Book 1: efficiency, riichi by default, push/fold by wait and value",
)
class RiichiBookOne(HeuristicAgent):
    name = "riichi-book-one"

    def __init__(self, seed: int = 0) -> None:
        super().__init__()

    # -- hand reading helpers --

    def _dora_count(self, obs) -> int:
        dt = dora_types(obs)
        p = obs.player
        n = sum(obs.counts[t] for t in dt) + bin(obs.aka).count("1")
        for kind, t, _f, red in obs.melds[p]:
            n += sum(1 for x in meld_types(kind, t) if x in dt) + (1 if red else 0)
        return n

    def _closed(self, obs) -> bool:
        return all(m[0] == 3 for m in obs.melds[obs.player])

    def _tanyao_shape(self, obs, slack: int = 0) -> bool:
        """At most ``slack`` terminal/honor tiles in hand and only simple melds."""
        p = obs.player
        if any(m[1] not in SIMPLE or (m[0] == 0 and m[1] % 9 in (0, 6)) for m in obs.melds[p]):
            return False  # chi 123 / 789 contain terminals
        return sum(n for t, n in enumerate(obs.counts) if t not in SIMPLE) <= slack

    def _yakuhai_set(self, obs) -> bool:
        return any(obs.counts[t] >= 3 and self._yakuhai(obs, t) for t in range(27, 34)) or \
            self._has_yaku_meld(obs)  # fmt: skip

    def _best_wait(self, obs) -> int:
        """Most unseen winning tiles over the discards that keep the hand tenpai."""
        c, k = obs.counts[:], obs.keys[:]
        needed = 4 - len(obs.melds[obs.player])
        closed = not obs.melds[obs.player]
        unseen = self._unseen(obs)
        best = 0
        for t in range(34):
            if not c[t]:
                continue
            s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
            c[t] -= 1
            k[s] -= w
            if shanten(c, k, needed) == 0:
                best = max(best, sum(unseen[x] for x in waits(c, k, closed)))
            c[t] += 1
            k[s] += w
        return best

    # -- policy hooks --

    def _threats(self, obs):
        p = obs.player
        late = _own_discards(obs) >= 9
        out = []
        for q in range(4):
            if q == p:
                continue
            melds = obs.melds[q]
            loud = any(m[0] != 0 and self._yakuhai(obs, m[1]) for m in melds)
            if obs.riichi[q] or len(melds) >= 3 or (late and len(melds) >= 2 and
                                                    (q == obs.dealer or loud)):  # fmt: skip
                out.append(q)
        return out

    def _defending(self, obs, threats, s_now):
        if not threats or obs.riichi[obs.player]:
            return False
        if s_now >= 2:
            return True
        dora = self._dora_count(obs)
        turn = _own_discards(obs)
        vs_dealer = obs.dealer in threats
        if s_now == 1:
            return not (dora >= 3 and turn < 10 and not vs_dealer)
        if s_now <= 0:
            expensive = dora >= 2 or (dora >= 1 and self._yakuhai_set(obs))
            if self._best_wait(obs) >= GOOD_WAIT or expensive:
                return False
            return turn >= (LATE - 3 if vs_dealer else LATE)
        return False

    def _riichi_ok(self, obs):
        if self._best_wait(obs) == 0:
            return False  # every winning tile is gone
        has_yaku = self._tanyao_shape(obs, slack=1) or self._yakuhai_set(obs)
        return not (has_yaku and self._dora_count(obs) >= 3)

    def _pass_calls(self, obs, threats):
        return bool(threats) and self._defending(obs, threats, obs.shanten())

    def _call(self, obs, mask, threats):
        a = super()._call(obs, mask, threats)
        if a != PASS or self._pass_calls(obs, threats):
            return a
        t = obs.call_tile
        if t not in SIMPLE or not self._tanyao_shape(obs, slack=1):
            return PASS
        p = obs.player
        c, k = obs.counts[:], obs.keys[:]
        needed = 4 - len(obs.melds[p])
        s_now = shanten(c, k, needed)
        if s_now > 2 or (self._closed(obs) and s_now <= 1 and self._dora_count(obs) == 0
                         and not obs.melds[p]):  # fmt: skip
            return PASS  # a cheap closed 1-shanten hand would rather riichi
        options = []
        if mask >> PON & 1:
            options.append((PON, (t, t)))
        for ca in (CHI_LOW, CHI_MID, CHI_HIGH):
            if mask >> ca & 1:
                x, y = chi_types(t, ca)
                if x in SIMPLE and y in SIMPLE:
                    options.append((ca, (x, y)))
        best, best_sh = PASS, s_now
        for ca, used in options:
            for u in used:
                c[u] -= 1
                k[TYPE_SUIT[u]] -= TYPE_WEIGHT[u]
            sh = shanten(c, k, needed - 1)
            for u in used:
                c[u] += 1
                k[TYPE_SUIT[u]] += TYPE_WEIGHT[u]
            if sh < best_sh:
                best, best_sh = ca, sh
        return best
