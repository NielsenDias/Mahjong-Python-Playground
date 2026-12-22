"""Rule checks of the move review: danger against riichi and tile efficiency.

The playouts (``review.py``) compare expected placement, which one discard rarely moves
by much; the owner found clear errors left unmarked. These checks catch the textbook
ones directly, from what the player could see:

- **Against a riichi** (the player not in riichi and not tenpai after the best discard;
  the network rates the move below ``VETO_P``):
  throwing a live tile (danger ``LIVE`` or more) while a genbutsu was in hand is a
  blunder from two or more tiles away from tenpai, a mistake from one away; throwing a
  live tile when a tile of danger ``SAFE_ENOUGH`` or less was in hand, or a dangerous
  one (``RISKY``) while far, is a mistake. Efficiency is not judged then: folding
  breaks hands on purpose.
- **Otherwise** (closed hands only: an open hand needs its yaku more than its shape; the
  network rates the move below ``VETO_EFFICIENCY_P``): breaking tenpai when a discard
  kept it is a blunder; going back in shanten (from two or fewer away) is a mistake;
  at the same shanten, keeping at most ``ACCEPT_MISTAKE`` of the best discard's
  acceptance (and ``ACCEPT_LOSS`` tiles fewer) is a mistake, at most
  ``ACCEPT_BLUNDER`` (``ACCEPT_BLUNDER_LOSS`` tiles fewer) a blunder.

Danger per riichi player (the heuristic bot's scale): 0 genbutsu; honours 1 (at most one
left) or 3; terminals 2 suji / 6 live; 2378 4 suji / 8 live; 456 5 both suji, 8 one,
10 live. Several riichi players: the highest. ``review.screen`` applies the network
vetoes (never its top move), so deliberate value plays are not punished. Tuned on
Tenhou Houou games (about 1.6 marks per player per game) against a random discarder
(about 26).
"""

from __future__ import annotations

from ..hand import shanten, suit_keys

try:
    from mahjong_core import discard_eval as _discard_eval
except ImportError:  # pragma: no cover - pure Python fallback
    _discard_eval = None

LIVE = 8
RISKY = 6
SAFE_ENOUGH = 3
ACCEPT_MISTAKE = 0.6
ACCEPT_LOSS = 8
ACCEPT_BLUNDER = 1 / 3
ACCEPT_BLUNDER_LOSS = 16
VETO_P = 0.20  # danger marks: the network gives the move less than this
VETO_EFFICIENCY_P = 0.10  # efficiency marks (players leave shape for value more often)


def _name(t: int) -> str:
    return f"{t % 9 + 1}{'mpsz'[t // 9]}"


def danger(t: int, ponds: list[int], unseen: list[int]) -> int:
    """How dangerous tile type ``t`` is against riichi players with these ponds (bit masks
    of discarded types): the highest over them."""
    worst = 0
    for pond in ponds:
        if pond >> t & 1:
            d = 0
        elif t >= 27:
            d = 1 if unseen[t] <= 1 else 3
        else:
            r = t % 9
            low = r >= 3 and pond >> (t - 3) & 1
            high = r <= 5 and pond >> (t + 3) & 1
            if r in (0, 8):
                d = 2 if (low or high) else 6
            elif r in (1, 2, 6, 7):
                d = 4 if (low or high) else 8
            else:
                d = 5 if (low and high) else (8 if (low or high) else 10)
        worst = max(worst, d)
    return worst


def evaluate(counts: list[int], needed: int, unseen: list[int], closed: bool,
             options: list[int]) -> dict[int, tuple[int, int]]:  # fmt: skip
    """Tile type -> (shanten after discarding it, acceptance of that hand)."""
    if _discard_eval is not None:
        want = 0
        for t in options:
            want |= 1 << t
        sh, uk = _discard_eval(list(counts), needed, list(unseen), closed, want)
        return {t: (sh[t], max(uk[t], 0)) for t in options}
    from ..agents import HeuristicAgent

    c = list(counts)
    out = {}
    for t in options:
        c[t] -= 1
        k = suit_keys(c)
        s = shanten(c, k, needed)
        out[t] = (s, HeuristicAgent._ukeire(c, k, needed, s, unseen, closed) if s >= 0 else 0)
        c[t] += 1
    return out


def judge_discard(counts: list[int], needed: int, closed: bool, unseen: list[int],
                  ponds: list[int], played: int, options: list[int]) -> dict | None:  # fmt: skip
    """A rule mark for discarding ``played`` from this 14-tile hand, or ``None``.

    ``ponds``: discards of the opponents in riichi (bit masks); empty when nobody is.
    ``options``: the tile types that could be discarded. Returns ``{"label", "reason",
    "better"}`` (``better``: a tile type that was the right discard)."""
    if played not in options or len(options) < 2:
        return None
    ev = evaluate(counts, needed, unseen, closed, options)
    s_best = min(s for s, _u in ev.values())
    if ponds:
        if s_best <= 0:
            return None  # tenpai: pushing is fine
        dang = {t: danger(t, ponds, unseen) for t in options}
        dp = dang[played]
        safest = min(options, key=lambda t: (dang[t], ev[t][0], -ev[t][1]))
        ds = dang[safest]
        label = None
        if dp >= LIVE and ds == 0:
            label = "blunder" if s_best >= 2 else "mistake"
        elif (dp >= LIVE and ds <= SAFE_ENOUGH) or (dp >= RISKY and ds == 0 and s_best >= 2):
            label = "mistake"
        if label is None:
            return None
        far = f"{s_best} away from tenpai"
        safe = "a genbutsu" if ds == 0 else "a much safer tile"
        kind = "a live tile" if dp >= LIVE else "a dangerous tile"
        why = f"{kind} against riichi while {far}; {_name(safest)} was {safe}"
        return {"label": label, "better": safest, "kind": "danger", "reason": why}
    if not closed:
        return None  # an open hand needs its yaku more than its shape
    sp, up = ev[played]
    best = min(options, key=lambda t: (ev[t][0], -ev[t][1]))
    if sp > s_best:
        if s_best == 0:
            return {"label": "blunder", "better": best, "kind": "efficiency",
                    "reason": f"broke tenpai; {_name(best)} kept it"}  # fmt: skip
        if s_best <= 2:
            return {"label": "mistake", "better": best, "kind": "efficiency",
                    "reason": f"went back to {sp}-shanten; {_name(best)} stayed "
                              f"{s_best}-shanten"}  # fmt: skip
        return None
    ub = ev[best][1]
    loss = ub - up
    if loss >= ACCEPT_BLUNDER_LOSS and up <= ub * ACCEPT_BLUNDER:
        label = "blunder"
    elif loss >= ACCEPT_LOSS and up <= ub * ACCEPT_MISTAKE:
        label = "mistake"
    else:
        return None
    what = "winning tiles" if s_best == 0 else "tiles that improve the hand"
    return {"label": label, "better": best, "kind": "efficiency",
            "reason": f"{up} {what} instead of {ub} with {_name(best)}"}  # fmt: skip


def judge_state(st, p: int, action: int, mask: int) -> dict | None:
    """``judge_discard`` for a discard decision of seat ``p`` in an engine state."""
    from ..actions import DISCARD_AKA
    from ..agents import HeuristicAgent, discard_type
    from ..observation import Observation

    if action >= DISCARD_AKA + 3:
        return None
    options = sorted({discard_type(a) for a in range(DISCARD_AKA + 3) if mask >> a & 1})
    obs = Observation(st, p)
    counts = list(obs.counts)
    if sum(counts) % 3 != 2:
        return None
    melds = obs.melds[p]
    closed = not melds or all(m[0] == 3 for m in melds)
    unseen = HeuristicAgent._unseen(obs)
    ponds = []
    if not obs.riichi[p]:
        for q in range(4):
            if q != p and obs.riichi[q]:
                pond = 0
                for d in obs.discards[q]:
                    pond |= 1 << (d & 63)
                ponds.append(pond)
    return judge_discard(counts, 4 - len(melds), closed, unseen, ponds,
                         discard_type(action), options)  # fmt: skip


__all__ = ["VETO_EFFICIENCY_P", "VETO_P", "danger", "evaluate", "judge_discard", "judge_state"]
