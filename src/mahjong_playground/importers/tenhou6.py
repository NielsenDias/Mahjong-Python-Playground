"""Import tenhou.net/6 JSON game records into a :class:`~mahjong_playground.log.GameLog`.

tenhou.net/6 JSON is the common exchange format of online riichi clients: Tenhou's own
replays, and the converters for Mahjong Soul (tensoul, the log-download userscript) and
Riichi City (CityLogs) produce it.

The record lists, per round, each seat's starting hand, draws ("takes") and discards.
From these we rebuild the round's wall (unknown tiles fill the rest), work out the turn
order, and replay every action through the engine with legality checks. The result is
an ordinary log with scripted rounds: it replays in the GUI, feeds ``stats``, and so on.
Score differences between the record and our engine (rule variants) are reported as
warnings; the next round always starts from the record's scores.

Format notes (tile codes): 11-19 man, 21-29 pin, 31-39 sou, 41-47 ESWN + haku hatsu
chun, 51/52/53 red 5m/5p/5s, 60 = tsumogiri. Calls in takes: ``c`` chi, ``p`` pon,
``m`` daiminkan; in discards: ``r`` riichi, ``a`` ankan, ``k`` kakan. The letter's
position tells the source seat; after a daiminkan the discard column holds a 0.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace

from ..actions import (
    CHI_HIGH,
    CHI_LOW,
    CHI_MID,
    DAIMINKAN,
    DISCARD_AKA,
    KYUUSHU,
    PASS,
    PON,
    RIICHI,
    RON,
    SELF_KAN,
    TSUMO,
)  # fmt: skip
from ..config import RuleConfig
from ..engine import (
    CALL,
    DEAD_START,
    DORA_INDICATORS,
    LIVE_START,
    RINSHAN,
    ROUND_END,
    SELF,
    URA_INDICATORS,
)
from ..game import Game
from ..log import GameLog

FIVES = (4, 13, 22)
WIN = "和了"
KYUUSHU_NAMES = ("九種九牌", "Kyuushu kyuuhai", "kyuushukyuuhai")
TRIPLE_RON_NAMES = ("三家和了", "Sanchahou")


class ImportError_(ValueError):  # noqa: N801 (avoid shadowing the builtin)
    """The record is malformed or does not replay under our rules."""


@dataclass
class ImportResult:
    log: GameLog
    warnings: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    # per round: which of the 136 wall positions the record shows (#132)
    known: list[list[bool]] = field(default_factory=list)


# --- tiles ----------------------------------------------------------------------------


def tile_type(code: int) -> tuple[int, bool]:
    """tenhou code -> (tile type 0..33, is red five)."""
    if code in (51, 52, 53):
        return FIVES[code - 51], True
    suit, num = divmod(code, 10)
    if suit in (1, 2, 3) and 1 <= num <= 9:
        return 9 * (suit - 1) + num - 1, False
    if suit == 4 and 1 <= num <= 7:
        return 27 + num - 1, False
    raise ImportError_(f"bad tile code {code!r}")


def _codes(s: str) -> list[int]:
    digits = re.sub(r"[a-z]", "", s)
    if len(digits) % 2:
        raise ImportError_(f"bad meld string {s!r}")
    return [int(digits[i : i + 2]) for i in range(0, len(digits), 2)]


def _letter(s: str) -> tuple[str, int]:
    m = re.search(r"[a-z]", s)
    if not m:
        raise ImportError_(f"bad meld string {s!r}")
    return m.group(), m.start()


@dataclass
class Naki:
    kind: str  # "chi" "pon" "daiminkan" (takes) / "ankan" "kakan" "riichi" (discards)
    src: int  # relative source: 3 kamicha, 2 toimen, 1 shimocha (0 for own)
    called: int  # tile code of the called (or added / riichi) tile
    tiles: list[int]


def parse_take_call(s: str) -> Naki:
    letter, pos = _letter(s)
    codes = _codes(s)
    if letter == "c" and pos == 0 and len(codes) == 3:
        return Naki("chi", 3, codes[0], codes)
    if letter == "p" and len(codes) == 3 and pos in (0, 2, 4):
        return Naki("pon", {0: 3, 2: 2, 4: 1}[pos], codes[pos // 2], codes)
    if letter == "m" and len(codes) == 4 and pos in (0, 2, 6):
        return Naki("daiminkan", {0: 3, 2: 2, 6: 1}[pos], codes[pos // 2], codes)
    raise ImportError_(f"unknown call {s!r}")


def parse_discard_str(s: str) -> Naki:
    letter, pos = _letter(s)
    codes = _codes(s)
    if letter == "r" and pos == 0 and len(codes) == 1:
        return Naki("riichi", 0, codes[0], codes)
    if letter == "a" and len(codes) == 4:
        return Naki("ankan", 0, codes[-1], codes)
    if letter == "k" and len(codes) == 4:
        return Naki("kakan", 0, codes[pos // 2], codes)
    raise ImportError_(f"unknown discard entry {s!r}")


# --- turn order -----------------------------------------------------------------------


class _Desync(Exception):
    pass


def _simulate(haipai, takes, discards, dealer):
    """Recover the event order of one round: draws, discards, calls, kans, riichi.

    Calls are ambiguous only when a player's next take is a call on a tile the current
    discarder throws now *and* could throw again later; we backtrack over those.
    Returns a list of events ending exactly where every column is consumed.
    """
    n_takes = [len(t) for t in takes]
    n_disc = [len(d) for d in discards]

    def done(ti, di):
        return ti == n_takes and di == n_disc

    def run(ti, di, events, p, mode, last):
        # mode: "draw" | "rinshan" | "called" (call consumed, discard next)
        ti, di, events, last = list(ti), list(di), list(events), list(last)
        while True:
            if mode in ("draw", "rinshan"):
                if ti[p] >= n_takes[p]:
                    return events if done(ti, di) else None
                tk = takes[p][ti[p]]
                if not isinstance(tk, int):
                    return None
                ti[p] += 1
                last[p] = tk
                events.append(("draw", p, tk, mode == "rinshan"))
            if di[p] >= n_disc[p]:
                if done(ti, di):
                    return events + [("end_self", p)]
                return None
            d = discards[p][di[p]]
            di[p] += 1
            if isinstance(d, str):
                nk = parse_discard_str(d)
                if nk.kind in ("ankan", "kakan"):
                    events.append((nk.kind, p, tile_type(nk.called)[0]))
                    if done(ti, di):  # robbed (chankan)
                        return events + [("end_call", p)]
                    mode = "rinshan"
                    continue
                events.append(("riichi", p))
                d = nk.called
            if d == 60:
                d = last[p]
            if d == 0 or not isinstance(d, int):
                return None
            events.append(("discard", p, d))
            if done(ti, di):
                return events + [("end_call", p)]
            cands = []
            for q in range(4):
                if q == p or ti[q] >= n_takes[q] or not isinstance(takes[q][ti[q]], str):
                    continue
                nk = parse_take_call(takes[q][ti[q]])
                if (q + nk.src) % 4 == p and nk.called == d:
                    cands.append((0 if nk.kind != "chi" else 1, q, nk))
            if not cands:
                p, mode = (p + 1) % 4, "draw"
                continue
            cands.sort(key=lambda c: c[0])
            for _, q, nk in cands:
                ti2, di2 = list(ti), list(di)
                ti2[q] += 1
                ev = events + [("call", q, nk.kind, nk.called, nk.tiles)]
                if nk.kind == "daiminkan":
                    if di2[q] >= n_disc[q] or discards[q][di2[q]] != 0:
                        continue
                    di2[q] += 1
                    r = run(ti2, di2, ev, q, "rinshan", last)
                else:
                    r = run(ti2, di2, ev, q, "called", last)
                if r is not None:
                    return r
            p, mode = (p + 1) % 4, "draw"  # nobody called this discard after all

    events = run([0] * 4, [0] * 4, [], dealer, "draw", [0] * 4)
    if events is None:
        raise _Desync("could not order the round's draws, discards and calls")
    return events


# --- wall -----------------------------------------------------------------------------


class _Ids:
    def __init__(self, aka: bool):
        self.aka = aka
        self.free = [[1, 2, 3] if aka and t in FIVES else [0, 1, 2, 3] for t in range(34)]
        self.red_free = [True, True, True]

    def take(self, code: int) -> int:
        t, red = tile_type(code)
        if red and self.aka:
            s = FIVES.index(t)
            if not self.red_free[s]:
                raise _Desync(f"two red fives of one suit ({code})")
            self.red_free[s] = False
            return t * 4
        if not self.free[t]:
            if t in FIVES and self.aka and self.red_free[FIVES.index(t)]:
                # a "plain" five beyond three copies is the red one (records without reds)
                self.red_free[FIVES.index(t)] = False
                return t * 4
            raise _Desync(f"more than four copies of tile {code}")
        return t * 4 + self.free[t].pop(0)


def _build_wall(haipai, events, dora, ura, aka) -> tuple[list[int], list[bool]]:
    """The round's wall in engine layout, and which positions the record shows (the
    rest are filled with the unused tile ids in a fixed order)."""
    ids = _Ids(aka)
    wall: list[int | None] = [None] * 136
    for p in range(4):
        if len(haipai[p]) != 13:
            raise _Desync(f"seat {p} starts with {len(haipai[p])} tiles")
        for i, c in enumerate(haipai[p]):
            wall[13 * p + i] = ids.take(c)
    live, rinshan = LIVE_START, 0
    for ev in events:
        if ev[0] != "draw":
            continue
        if ev[3]:
            if rinshan >= 4:
                raise _Desync("more than four kans")
            wall[RINSHAN[rinshan]] = ids.take(ev[2])
            rinshan += 1
        else:
            if live >= DEAD_START - rinshan:
                raise _Desync("more draws than the live wall holds")
            wall[live] = ids.take(ev[2])
            live += 1
    if len(dora) > 5 or len(ura) > 5:
        raise _Desync("more than five dora indicators")
    for i, c in enumerate(dora):
        wall[DORA_INDICATORS[i]] = ids.take(c)
    for i, c in enumerate(ura):
        wall[URA_INDICATORS[i]] = ids.take(c)
    known = [x is not None for x in wall]
    rest = sorted(set(range(136)) - {x for x in wall if x is not None})
    it = iter(rest)
    return [x if x is not None else next(it) for x in wall], known


# --- rules ----------------------------------------------------------------------------


def infer_rules(record: dict, base: RuleConfig | None = None) -> RuleConfig:
    """Rules from the record: game length, red fives, triple ron, kokushi on ankan."""
    rule = record.get("rule") or {}
    disp = str(rule.get("disp", ""))
    if "三" in disp or "3-Player" in disp or "3P" in disp:
        raise ImportError_("three-player games are not supported")
    red_in_log = any(c in (51, 52, 53) for c in _all_codes(record))
    aka = bool(rule.get("aka") or rule.get("aka51") or rule.get("aka52") or rule.get("aka53")
               or red_in_log)  # fmt: skip
    east = "東" in disp or "East" in disp or "Tonpuu" in disp
    triple = any(_winners(rnd) and len(_winners(rnd)) >= 3 for rnd in record.get("log", []))
    base = base or RuleConfig()
    return replace(
        base,
        aka=aka,
        game_length="tonpuusen" if east else "hanchan",
        multiple_ron="all" if triple else base.multiple_ron,
    )


def _all_codes(record):
    for rnd in record.get("log", []):
        for col in rnd[4:-1]:
            for x in col:
                if isinstance(x, int):
                    yield x
                elif isinstance(x, str):
                    yield from _codes(x)


def _winners(rnd) -> list[tuple[int, int]]:
    """[(winner, from)] of a round's result (from == winner for tsumo)."""
    res = rnd[-1]
    if not res or res[0] != WIN:
        return []
    out = []
    for i in range(2, len(res), 2):
        det = res[i]
        if isinstance(det, list) and len(det) >= 2:
            out.append((int(det[0]), int(det[1])))
    return out


def _result_deltas(rnd) -> list[list[int]]:
    res = rnd[-1]
    return [x for x in res[1:] if isinstance(x, list) and len(x) == 4 and
            all(isinstance(v, int) for v in x)]  # fmt: skip


# --- import ---------------------------------------------------------------------------


def _chi_action(called: int, tiles: list[int]) -> int:
    t = tile_type(called)[0]
    low = min(tile_type(c)[0] for c in tiles)
    return (CHI_LOW, CHI_MID, CHI_HIGH)[t - low]


def _discard_action(st, p: int, code: int) -> int:
    t, red = tile_type(code)
    if red and st.rules.aka and st.aka[p] >> FIVES.index(t) & 1:
        return DISCARD_AKA + FIVES.index(t)
    return t


_RED = (16, 52, 88)


def _agrees(built: list[int], seen: list[bool], full: list[int], aka: bool) -> bool:
    """Does a complete wall hold every tile the record shows? Starting hands compare as
    multisets (records list them sorted), the rest position by position."""

    def key(t: int) -> tuple[int, bool]:
        return t // 4, aka and t in _RED

    for p in range(4):
        hand = slice(13 * p, 13 * p + 13)
        if sorted(map(key, built[hand])) != sorted(map(key, full[hand])):
            return False
    return all(key(a) == key(b) for a, b, k in zip(built[52:], full[52:], seen[52:], strict=True)
               if k)  # fmt: skip


def import_tenhou6(record: dict | str, rules: RuleConfig | None = None,
                   walls: list[list[int]] | None = None) -> ImportResult:  # fmt: skip
    """Convert a tenhou.net/6 record (dict or JSON string) into a GameLog.

    ``walls``: complete walls (engine layout) known from elsewhere, one per round, e.g.
    rebuilt from a Tenhou shuffle seed. Every tile the record shows must agree with them."""
    if isinstance(record, str):
        record = json.loads(record)
    if not isinstance(record, dict) or not isinstance(record.get("log"), list):
        raise ImportError_("not a tenhou.net/6 record (no 'log' list)")
    rules = infer_rules(record, rules)
    warnings: list[str] = []
    rounds = []
    plans = []
    known = []
    for i, rnd in enumerate(record["log"]):
        if len(rnd) < 17:
            raise ImportError_(f"round {i}: expected 17 entries, got {len(rnd)}")
        (kyoku, honba, sticks), scores, dora, ura = rnd[0], rnd[1], rnd[2], rnd[3]
        haipai = [rnd[4 + 3 * p] for p in range(4)]
        takes = [rnd[5 + 3 * p] for p in range(4)]
        discards = [rnd[6 + 3 * p] for p in range(4)]
        label = f"{'ESWN'[kyoku // 4 % 4]}{kyoku % 4 + 1}-{honba}"
        try:
            events = _simulate(haipai, takes, discards, kyoku % 4)
            if any(e[0] == "ankan" for e in events[-2:]) and events[-1][0] == "end_call":
                rules = replace(rules, kokushi_chankan_ankan=True)
            wall, seen = _build_wall(haipai, events, dora, ura, rules.aka)
        except _Desync as e:
            raise ImportError_(f"round {label}: {e}") from None
        if walls is not None:
            full = walls[i]
            if not _agrees(wall, seen, full, rules.aka):
                raise ImportError_(f"round {label}: the shuffle seed does not match the record")
            wall, seen = list(full), [True] * 136
        rounds.append({"wall": wall, "dealer": kyoku % 4, "round_wind": kyoku // 4 % 4,
                       "honba": honba, "sticks": sticks, "scores": list(scores)})  # fmt: skip
        plans.append((label, events, rnd))
        known.append(seen)

    names = [str(n) for n in record.get("name", [])][:4]
    log = GameLog(seed=0, rules=rules, rounds=rounds, agents=names,
                  source={"format": "tenhou6", "ref": record.get("ref", ""),
                          "title": record.get("title", "")})  # fmt: skip
    game = Game(rules, 0, rounds=rounds)
    for label, events, rnd in plans:
        try:
            _drive(game, log, events, rnd)
        except (_Desync, ValueError) as e:
            raise ImportError_(f"round {label}: {e}") from None
        r = game.history[-1][3]
        want = _result_deltas(rnd)
        got = list(r.deltas)
        if want:
            total = [sum(d[q] for d in want) for q in range(4)]
            if total != got:
                warnings.append(f"round {label}: score change {got} here, {total} in the record")
    return ImportResult(log=log, warnings=warnings, names=names, known=known)


def _drive(game: Game, log: GameLog, events: list, rnd: list) -> None:
    st = game.state
    winners = _winners(rnd)
    ron_winners = {w for w, f in winners if w != f}
    status = rnd[-1][0] if rnd[-1] else ""
    k = 0
    start_rounds = len(game.history)

    def step(p, a):
        log.record(p, a)
        game.step(p, a)

    while len(game.history) == start_rounds:
        if st.phase == ROUND_END:
            raise _Desync("round ended early")
        while k < len(events) and events[k][0] == "draw":
            k += 1
        ev = events[k] if k < len(events) else None
        if st.phase == SELF:
            p = st.to_act()[0]
            if ev is None or ev[1] != p:
                raise _Desync(f"seat {p} to act, record has {ev}")
            kind = ev[0]
            if kind == "discard":
                step(p, _discard_action(st, p, ev[2]))
            elif kind == "riichi":
                step(p, RIICHI)
            elif kind in ("ankan", "kakan"):
                step(p, SELF_KAN + ev[2])
            elif kind == "end_self":
                if any(w == f == p for w, f in winners):
                    step(p, TSUMO)
                elif status in KYUUSHU_NAMES:
                    step(p, KYUUSHU)
                else:
                    raise _Desync(f"record stops at seat {p}'s turn ({status or 'no result'})")
            else:
                raise _Desync(f"unexpected {kind} in seat {p}'s turn")
            k += 1
        elif st.phase == CALL:
            caller = ev if ev is not None and ev[0] == "call" else None
            ending = ev is not None and ev[0] == "end_call"
            for p in list(st.to_act()):
                if len(game.history) != start_rounds or st.phase != CALL:
                    break
                mask = st.legal_actions(p)
                if caller is not None and p == caller[1]:
                    kind = caller[2]
                    a = (PON if kind == "pon" else DAIMINKAN if kind == "daiminkan"
                         else _chi_action(caller[3], caller[4]))  # fmt: skip
                elif ending and (
                    p in ron_winners or (status in TRIPLE_RON_NAMES and mask >> RON & 1)
                ):
                    a = RON
                else:
                    a = PASS
                step(p, a)
            if caller is not None or ending:
                k += 1
        else:
            raise _Desync(f"unexpected phase {st.phase}")
