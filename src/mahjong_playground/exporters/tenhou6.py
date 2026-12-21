"""Export a :class:`~mahjong_playground.log.GameLog` as tenhou.net/6 JSON (#71).

The inverse of :mod:`..importers.tenhou6`, so playground games can be reviewed with
Mortal / NAGA / mjai-reviewer or opened in any client that reads tenhou.net/6 records.
Only completed rounds are written (an unfinished round has no result).

Per round: ``[kyoku, honba, sticks]``, start scores, dora indicators, ura indicators
(only when a winner is in riichi), then per seat the starting hand, the takes (draws as
tile codes, calls as strings) and the discards (codes, 60 = tsumogiri, ``r`` riichi,
``a`` / ``k`` kans, 0 after an open kan), and the result.

Multiple ron: the round's total score change is written with the first winner and zero
changes with the others; the per-winner details are all present.
"""

from ..actions import CHI_LOW, DAIMINKAN, KYUUSHU, PASS, PON, RIICHI, SELF_KAN, TSUMO
from ..agents import chi_types
from ..engine import CALL, F_RED, F_TSUMOGIRI, M_DAIMINKAN, M_PON, SELF
from ..log import GameLog

FIVES = (4, 13, 22)
RED_IDS = (16, 52, 88)
RESULT_NAMES = {
    "ryuukyoku": "流局",
    "nagashi_mangan": "流し満貫",
    "kyuushu": "九種九牌",
    "suufon_renda": "四風連打",
    "suucha_riichi": "四家立直",
    "suukaikan": "四槓散了",
    "sanchahou": "三家和了",
}


def type_code(t: int, red: bool = False) -> int:
    """Tile type (+ red flag) -> tenhou code (11-19 man, 21-29 pin, 31-39 sou, 41-47
    honors, 51-53 red fives)."""
    if red and t in FIVES:
        return 51 + FIVES.index(t)
    if t >= 27:
        return 41 + t - 27
    return (t // 9 + 1) * 10 + t % 9 + 1


def id_code(tid: int, aka: bool) -> int:
    return type_code(tid >> 2, aka and tid in RED_IDS)


def _codes(*codes: int) -> str:
    return "".join(str(c) for c in codes)


def _meld_codes(t: int, n: int, red: bool) -> list[int]:
    """``n`` copies of type ``t``, the first one red if ``red``."""
    return [type_code(t, red and i == 0) for i in range(n)]


class _Round:
    def __init__(self, st, kyoku: int, honba: int, sticks: int) -> None:
        aka = st.rules.aka
        self.aka = aka
        self.head = [[kyoku, honba, sticks], list(st.scores)]
        self.haipai = [sorted((id_code(x, aka) for x in st.wall[13 * p : 13 * p + 13]),
                              key=lambda c: (c % 50 if c > 50 else c, c > 50))
                       for p in range(4)]  # fmt: skip
        self.takes: list[list] = [[] for _ in range(4)]
        self.discards: list[list] = [[] for _ in range(4)]
        self.pons: dict[tuple[int, int], tuple[int, list[int]]] = {}  # (seat, t) -> (pos, codes)
        self.seen_draw = None
        self.riichi_pending = [False] * 4

    def note_draw(self, st) -> None:
        p = st.turn
        tid = st.drawn[p]
        key = (p, st.live_pos, st.kans)
        if tid >= 0 and key != self.seen_draw:
            self.takes[p].append(id_code(tid, self.aka))
            self.seen_draw = key

    def record(self, pre, post, p: int, a: int) -> None:
        """One step ``(p, a)`` taken from state ``pre`` to state ``post``."""
        if pre.phase == CALL:
            # the call takes effect on the window's last answer, whoever gives it
            q = next((q for q in range(4) if len(post.melds[q]) > len(pre.melds[q])), -1)
            if q >= 0:
                self._call(pre, post, q)
        elif a == RIICHI:
            self.riichi_pending[p] = True
        elif a < RIICHI:  # discard
            d = post.discards[p][-1]
            code = 60 if d & F_TSUMOGIRI else type_code(d & 63, bool(d & F_RED))
            if self.riichi_pending[p]:
                self.riichi_pending[p] = False
                self.discards[p].append(f"r{code}")
            else:
                self.discards[p].append(code)
        elif SELF_KAN <= a < SELF_KAN + 34:
            t = a - SELF_KAN
            if pre.counts[p][t] == 4:
                red = self.aka and t in FIVES and pre.aka[p] >> FIVES.index(t) & 1
                c = _meld_codes(t, 4, bool(red))
                self.discards[p].append(_codes(*c[:3]) + "a" + _codes(c[3]))
            else:
                pos, codes = self.pons[(p, t)]
                red = self.aka and t in FIVES and pre.aka[p] >> FIVES.index(t) & 1
                added = type_code(t, bool(red))
                before = _codes(*codes[:pos])
                self.discards[p].append(before + "k" + _codes(added, *codes[pos:]))

    def _call(self, pre, post, q: int) -> None:
        kind, t, rel, red = post.melds[q][-1]
        a = {M_PON: PON, M_DAIMINKAN: DAIMINKAN}.get(kind)
        if a is None:  # chi: the meld's lowest tile vs the called tile
            a = CHI_LOW + pre.window_tile - t
        called = type_code(pre.window_tile, bool(pre.window_red))
        own_red = bool(red) and not pre.window_red
        if a == PON or a == DAIMINKAN:
            n = 2 if a == PON else 3
            own = _meld_codes(t, n, own_red)
            pos = {3: 0, 2: 1, 1: n}[rel]  # kamicha first, toimen middle, shimocha last
            letter = "p" if a == PON else "m"
            codes = own[:pos] + [called] + own[pos:]
            self.takes[q].append(_codes(*own[:pos]) + letter + _codes(called, *own[pos:]))
            if a == PON:
                self.pons[(q, t)] = (pos, codes)
            else:
                self.discards[q].append(0)
        else:
            x, y = chi_types(pre.window_tile, a)
            fives_left = own_red
            own = []
            for u in sorted((x, y)):
                r = fives_left and u in FIVES
                fives_left = fives_left and not r
                own.append(type_code(u, r))
            self.takes[q].append("c" + _codes(called, *own))

    def finish(self, final, r) -> list:
        aka = self.aka
        dora = [id_code(x, aka) for x in final.dora_indicators]
        winners_riichi = any(final.riichi[w] for w in r.winners)
        ura = [id_code(x, aka) for x in final.ura_indicators] if winners_riichi else []
        out = [*self.head, dora, ura]
        for p in range(4):
            out += [self.haipai[p], self.takes[p], self.discards[p]]
        out.append(_result(final, r))
        return out


def _result(final, r) -> list:
    if r.kind in ("tsumo", "ron"):
        res: list = ["和了"]
        for i, (w, h) in enumerate(zip(r.winners, r.hands, strict=True)):
            res.append(list(r.deltas) if i == 0 else [0, 0, 0, 0])
            src = w if r.kind == "tsumo" else r.loser
            pao = final.pao[w] if final.pao[w] >= 0 else w
            cost = h.get("cost", {})
            pts = cost.get("total", cost.get("main", 0))
            label = f"{h['fu']}符{h['han']}飜{pts}点" if h.get("han") else f"{pts}点"
            res.append([w, src, pao, label, *h.get("yaku", [])])
        return res
    return [RESULT_NAMES.get(r.kind, r.kind), list(r.deltas)]


def export_tenhou6(log: GameLog) -> dict:
    """The completed rounds of ``log`` as a tenhou.net/6 record (a JSON-ready dict)."""
    rules = log.rules
    g = log.new_game()
    rounds = []
    rnd = _Round(g.state, g.round_wind * 4 + g.kyoku, g.honba, g.sticks)
    for x in log.actions:
        p, a = x >> 7, x & 127
        st = g.state
        if st.phase == SELF:
            rnd.note_draw(st)
        pre = st.clone()
        res = g.step(p, a)
        if res is None:
            rnd.record(pre, g.state, p, a)
            continue
        final = pre.clone()
        final.step(p, a, validate=False)
        if a not in (TSUMO, KYUUSHU):
            rnd.record(pre, final, p, a)
        rounds.append(rnd.finish(final, res))
        if not g.over:
            rnd = _Round(g.state, g.round_wind * 4 + g.kyoku, g.honba, g.sticks)
    disp = (
        ("般東" if rules.game_length == "tonpuusen" else "般南")
        + "喰"
        + ("赤" if rules.aka else "")
    )
    names = list(log.agents)[:4] if log.agents else ["", "", "", ""]
    return {
        "title": ["Mahjong playground", f"seed {log.seed}"],
        "name": names,
        "rule": {"disp": disp, "aka": 1 if rules.aka else 0},
        "log": rounds,
    }
