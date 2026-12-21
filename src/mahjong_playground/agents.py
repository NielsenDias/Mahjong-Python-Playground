"""Agent interface and built-in bots (#42, #43, #44).

An agent picks an action from the legal mask given its own :class:`Observation`.
Everything runs in-process (no serialization) to keep self-play fast.
"""

from .actions import (
    CHI_HIGH,
    CHI_LOW,
    CHI_MID,
    DISCARD_AKA,
    FIVES,
    KYUUSHU,
    PASS,
    PON,
    RIICHI,
    RON,
    SELF_KAN,
    TSUMO,
    mask_to_list,
)
from .config import DEFAULT_RULES, RuleConfig
from .engine import CALL, F_CALLED
from .hand import TYPE_SUIT, TYPE_WEIGHT, shanten
from .observation import Observation
from .rng import SplitMix64
from .scoring import CHI, meld_types

WIN_BITS = (1 << TSUMO) | (1 << RON)
DISCARD_BITS = (1 << 37) - 1
CHI_BITS = (1 << CHI_LOW) | (1 << CHI_MID) | (1 << CHI_HIGH)
_YAOCHUU = frozenset((0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33))

try:  # optional C++ core: scores every discard (shanten + ukeire) in one call (#77)
    from mahjong_core import discard_eval as _discard_eval
except ImportError:  # pragma: no cover - depends on the optional build
    _discard_eval = None


def discard_type(a: int) -> int:
    """Tile type discarded by discard action ``a`` (0..36)."""
    return FIVES[a - DISCARD_AKA] if a >= DISCARD_AKA else a


def dora_from_indicator(i: int) -> int:
    """Dora tile type for indicator type ``i``."""
    if i < 27:
        return i - i % 9 + (i % 9 + 1) % 9
    if i < 31:
        return 27 + (i - 26) % 4
    return 31 + (i - 30) % 3


def chi_types(t: int, action: int) -> tuple[int, int]:
    """The two hand tiles used by a chi on ``t``."""
    if action == CHI_LOW:
        return t + 1, t + 2
    if action == CHI_MID:
        return t - 1, t + 1
    return t - 2, t - 1


class Agent:
    """Base class. Subclasses implement :meth:`act`; the other hooks are optional.

    Events passed to :meth:`observe` (only if a subclass overrides it):

    - ``("round_start", -1, None)``
    - ``("action", seat, action)``: a public own-turn action (discard, riichi, kan, ...)
    - ``("call", seat, action)``: a call that took effect (chi/pon/daiminkan/ron)
    - ``("call_failed", seat, action)``: sent only to ``seat``; its call lost priority
    - ``("round_end", -1, RoundResult)``
    """

    name = "agent"
    #: decision details of the last ``act`` (shown by the GUI); optional
    last_info: dict | None = None

    def reset(self, seat: int, rules: RuleConfig = DEFAULT_RULES) -> None:
        """Called once before a game starts."""
        self.seat = seat
        self.rules = rules

    def act(self, obs: Observation, mask: int) -> int:
        raise NotImplementedError

    def observe(self, obs: Observation, event: tuple) -> None:
        pass


class _Rng:
    __slots__ = ("g",)

    def __init__(self, seed: int) -> None:
        self.g = SplitMix64(seed)

    def choice(self, items):
        return items[(self.g.next() * len(items)) >> 64]


class RandomAgent(Agent):
    """Uniformly random legal action, except it always wins when it can."""

    name = "random"

    def __init__(self, seed: int = 0) -> None:
        self.rng = _Rng(seed)

    def act(self, obs: Observation, mask: int) -> int:
        if mask & WIN_BITS:
            return TSUMO if mask >> TSUMO & 1 else RON
        return self.rng.choice(mask_to_list(mask))


# --- rule-based styles (#43) ---------------------------------------------------------

KEEP_CATEGORIES = {
    "honors": lambda t: t >= 27,
    "man": lambda t: t < 9,
    "pin": lambda t: 9 <= t < 18,
    "sou": lambda t: 18 <= t < 27,
    "terminals": lambda t: t in _YAOCHUU and t < 27,
    "simples": lambda t: t < 27 and t not in _YAOCHUU,
}
CALL_STYLES = ("never", "pon", "chi", "both")


class RuleBasedAgent(Agent):
    """Fixed-style bot for baselines and tests.

    ``calls``: "never" | "pon" | "chi" | "both"; ``keep``: a :data:`KEEP_CATEGORIES` key
    (discard everything else first) or None; ``tsumogiri``: discard the drawn tile
    whenever possible. Always wins when it can, never kans, never calls kyuushu.
    """

    def __init__(
        self,
        calls: str = "never",
        keep: str | None = None,
        tsumogiri: bool = False,
        riichi: bool = True,
        seed: int = 0,
    ) -> None:
        if calls not in CALL_STYLES:
            raise ValueError(f"calls: {calls!r}")
        if keep is not None and keep not in KEEP_CATEGORIES:
            raise ValueError(f"keep: {keep!r}")
        self.calls = calls
        self.keep = KEEP_CATEGORIES[keep] if keep else None
        self.tsumogiri = tsumogiri
        self.riichi = riichi
        self.rng = _Rng(seed)
        parts = [f"calls={calls}"]
        if keep:
            parts.append(f"keep={keep}")
        if tsumogiri:
            parts.append("tsumogiri")
        self.name = "rule(" + ",".join(parts) + ")"

    def act(self, obs: Observation, mask: int) -> int:
        if mask & WIN_BITS:
            return TSUMO if mask >> TSUMO & 1 else RON
        if obs.phase == CALL:
            if self.calls in ("pon", "both") and mask >> PON & 1:
                return PON
            if self.calls in ("chi", "both") and mask & CHI_BITS:
                for a in (CHI_LOW, CHI_MID, CHI_HIGH):
                    if mask >> a & 1:
                        return a
            return PASS
        if self.riichi and mask >> RIICHI & 1:
            return RIICHI
        discards = mask_to_list(mask & DISCARD_BITS)
        if self.tsumogiri and obs.drawn >= 0:
            d = obs.drawn
            t = d >> 2
            a = DISCARD_AKA + t // 9 if (obs.aka and d in (16, 52, 88)) else t
            if a in discards:
                return a
        if self.keep is not None:
            keep = self.keep
            others = [a for a in discards if not keep(discard_type(a))]
            if others:
                discards = others
        return self.rng.choice(discards)


# --- heuristic agent (#44) -----------------------------------------------------------


def _ukeire_candidates(c: list[int], closed: bool) -> list[int]:
    """Tile types that can possibly lower shanten: neighbours of held tiles (+ yaochuu)."""
    out = set()
    for t in range(34):
        if not c[t]:
            continue
        out.add(t)
        if t < 27:
            r = t % 9
            for d in (-2, -1, 1, 2):
                if 0 <= r + d <= 8:
                    out.add(t + d)
    if closed:
        out |= _YAOCHUU
    return sorted(out)


class HeuristicAgent(Agent):
    """Shanten-minimizing bot with ukeire tie-breaks and basic riichi defense.

    - Discards to minimize shanten, then maximize ukeire (unseen tiles that improve).
    - Riichi as soon as tenpai (closed), choosing the wait with the most unseen tiles.
    - Pons yakuhai; once the hand has a yakuhai meld, calls anything that lowers shanten.
    - Folds (genbutsu > suji/honors > rest) when someone else is in riichi and its own
      hand is more than ``fold_shanten`` tiles from tenpai (default: folds from two away).
    """

    name = "heuristic"

    def __init__(self, fold_shanten: int = 1, explain: bool = False) -> None:
        self.fold_shanten = fold_shanten
        self.explain = explain

    # -- helpers --

    @staticmethod
    def _unseen(obs: Observation) -> list[int]:
        u = [4 - n for n in obs.counts]
        for ds in obs.discards:
            for d in ds:
                if not d & F_CALLED:  # called tiles are counted in the meld
                    u[d & 63] -= 1
        for ms in obs.melds:
            for kind, t, _f, _r in ms:
                for x in meld_types(kind, t):
                    u[x] -= 1
        for tid in obs.dora_indicators:
            u[tid >> 2] -= 1
        return u

    def _yakuhai(self, obs: Observation, t: int) -> bool:
        return t >= 31 or t == 27 + obs.seat_wind or t == 27 + obs.round_wind

    def _has_yaku_meld(self, obs: Observation) -> bool:
        return any(
            kind != CHI and self._yakuhai(obs, t) for kind, t, _f, _r in obs.melds[obs.player]
        )

    @staticmethod
    def _ukeire(c, k, needed, s0, unseen, closed) -> int:
        n = 0
        for t in _ukeire_candidates(c, closed):
            if not unseen[t] or c[t] >= 4:
                continue
            s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
            c[t] += 1
            k[s] += w
            if shanten(c, k, needed) < s0:
                n += unseen[t]
            c[t] -= 1
            k[s] -= w
        return n

    def _danger(self, obs: Observation, t: int, threats: list[int], unseen: list[int]) -> int:
        total = 0
        for q in threats:
            pond = 0
            for d in obs.discards[q]:
                pond |= 1 << (d & 63)
            if pond >> t & 1:
                continue  # genbutsu
            if t >= 27:
                total += 1 if unseen[t] <= 1 else 3
                continue
            r = t % 9
            low = r >= 3 and pond >> (t - 3) & 1
            high = r <= 5 and pond >> (t + 3) & 1
            if r in (0, 8):
                total += 2 if (low or high) else 6
            elif r in (1, 2, 6, 7):
                total += 4 if (low or high) else 8
            else:
                total += 5 if (low and high) else (8 if (low or high) else 10)
        return total

    # -- overridable policy hooks (used by the Elo World personalities) --

    def _threats(self, obs: Observation) -> list[int]:
        """Opponents to defend against (default: those in riichi)."""
        p = obs.player
        return [q for q in range(4) if q != p and obs.riichi[q]]

    def _defending(self, obs: Observation, threats: list[int], s_now: int) -> bool:
        """Fold this turn? ``s_now`` is the shanten of the 14-tile hand."""
        return bool(threats) and s_now - 1 >= self.fold_shanten and not obs.riichi[obs.player]

    def _riichi_ok(self, obs: Observation) -> bool:
        return True

    def _pass_calls(self, obs: Observation, threats: list[int]) -> bool:
        """Skip every call this window (default: whenever someone is in riichi)."""
        return bool(threats)

    # -- decision --

    def act(self, obs: Observation, mask: int) -> int:
        if mask & WIN_BITS:
            return TSUMO if mask >> TSUMO & 1 else RON
        p = obs.player
        threats = self._threats(obs)
        if obs.phase == CALL:
            return self._call(obs, mask, threats)
        if mask >> KYUUSHU & 1:
            return KYUUSHU
        c = obs.counts[:]
        k = obs.keys[:]
        needed = 4 - len(obs.melds[p])
        closed = not obs.melds[p] or all(m[0] == 3 for m in obs.melds[p])  # only ankan
        s_now = shanten(c, k, needed)
        defending = self._defending(obs, threats, s_now)

        if not defending and mask >> RIICHI & 1 and self._riichi_ok(obs):
            return RIICHI
        if not defending:
            kan = self._kan(obs, mask, c, k, needed, s_now)
            if kan is not None:
                return kan
        discards = mask_to_list(mask & DISCARD_BITS)
        if len(discards) == 1:
            return discards[0]
        unseen = self._unseen(obs)
        # native: shanten of every discard now, ukeire of the lowest-shanten ones (the usual
        # ties); defending ties can include higher shanten and are fetched below
        table = _discard_eval(c, needed, unseen, closed, -1 if not defending else 0) \
            if _discard_eval else None  # fmt: skip
        best = None
        best_key = None
        info = [] if self.explain else None
        for a in discards:
            t = discard_type(a)
            s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
            c[t] -= 1
            k[s] -= w
            sh = table[0][t] if table else shanten(c, k, needed)
            danger = self._danger(obs, t, threats, unseen) if threats else 0
            key = (danger, sh, 0, self._value(obs, t, a)) if defending else (sh, 0, 0, 0)
            c[t] += 1
            k[s] += w
            cand = (key, a, t, sh, danger)
            if info is not None:
                info.append(cand)
            if best_key is None or key < best_key:
                best_key, best = key, [cand]
            elif key == best_key:
                best.append(cand)
        if len(best) > 1:  # tie-break by ukeire, then by tile value
            ranked = []
            if table and any(table[1][t] < 0 for _k, _a, t, _s, _d in best):
                want = 0
                for _k, _a, t, _s, _d in best:
                    want |= 1 << t
                table = _discard_eval(c, needed, unseen, closed, want)
            for key, a, t, sh, _danger in best:
                if table:
                    uk = table[1][t]
                else:
                    s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
                    c[t] -= 1
                    k[s] -= w
                    uk = self._ukeire(c, k, needed, sh, unseen, closed) if sh >= 0 else 0
                    c[t] += 1
                    k[s] += w
                ranked.append(((key[0], key[1], -uk, self._value(obs, t, a)), a, uk))
            ranked.sort()
            choice = ranked[0][1]
            if info is not None:
                self.last_info = {
                    "shanten": s_now,
                    "defending": defending,
                    "candidates": [
                        {"action": a, "ukeire": uk, "key": list(kk)} for kk, a, uk in ranked
                    ],
                }
            return choice
        if info is not None:
            cand = {"action": best[0][1], "key": list(best_key)}
            self.last_info = {"shanten": s_now, "defending": defending, "candidates": [cand]}
        return best[0][1]

    def _value(self, obs: Observation, t: int, a: int) -> int:
        """Keep value of a tile: lower is discarded first among equals."""
        if t >= 27:
            v = 2 if self._yakuhai(obs, t) else 0
        elif t in _YAOCHUU:
            v = 1
        elif t % 9 in (1, 7):
            v = 3
        else:
            v = 4
        if a >= DISCARD_AKA:
            v += 5
        for tid in obs.dora_indicators:
            if dora_from_indicator(tid >> 2) == t:
                v += 5
        return v

    def _kan(self, obs, mask, c, k, needed, s_now):
        for a in mask_to_list(mask >> SELF_KAN & ((1 << 34) - 1)):
            t = a
            s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
            if c[t] == 4:  # ankan
                c[t] -= 4
                k[s] -= 4 * w
                sh = shanten(c, k, needed - 1)
                c[t] += 4
                k[s] += 4 * w
            else:  # shouminkan: the tile leaves the hand, meld count unchanged
                c[t] -= 1
                k[s] -= w
                sh = shanten(c, k, needed)
                c[t] += 1
                k[s] += w
            # compare against the best 3n+1 shanten after a discard (= s_now for 3n+2)
            if sh <= s_now:
                return SELF_KAN + t
        return None

    def _call(self, obs: Observation, mask: int, threats: list[int]) -> int:
        if self._pass_calls(obs, threats) or not mask & ((1 << PON) | CHI_BITS):
            return PASS
        p = obs.player
        t = obs.call_tile
        c = obs.counts[:]
        k = obs.keys[:]
        needed = 4 - len(obs.melds[p])
        s_now = shanten(c, k, needed)
        has_yaku = self._has_yaku_meld(obs)
        if mask >> PON & 1:
            if self._yakuhai(obs, t) and c[t] >= 2:
                return PON
            if has_yaku:
                s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
                c[t] -= 2
                k[s] -= 2 * w
                sh = shanten(c, k, needed - 1)
                c[t] += 2
                k[s] += 2 * w
                if sh < s_now:
                    return PON
        if has_yaku and mask & CHI_BITS:
            for a in (CHI_LOW, CHI_MID, CHI_HIGH):
                if not mask >> a & 1:
                    continue
                x, y = chi_types(t, a)
                for u in (x, y):
                    c[u] -= 1
                    k[TYPE_SUIT[u]] -= TYPE_WEIGHT[u]
                sh = shanten(c, k, needed - 1)
                for u in (x, y):
                    c[u] += 1
                    k[TYPE_SUIT[u]] += TYPE_WEIGHT[u]
                if sh < s_now:
                    return a
        return PASS
