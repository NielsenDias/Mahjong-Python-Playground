"""Import Tenhou's own game records (mjlog XML) (#129).

``https://tenhou.net/0/log/?<id>`` serves every Tenhou game as mjlog XML, with no login.
We convert it to a tenhou.net/6 record and reuse :func:`~.tenhou6.import_tenhou6`.
Records since about 2010 carry the shuffle seed, which gives every round's complete
wall (:mod:`.tenhou_wall`): those games get full-wall favour, not an estimate.

mjlog in short: ``INIT`` starts a round (``seed="kyoku,honba,sticks,dice0,dice1,dora"``,
``ten``, ``oya``, ``hai0..3``); ``T/U/V/W<id>`` draws and ``D/E/F/G<id>`` discards of
seats 0-3; ``N who m`` calls (Tenhou's meld bit layout); ``REACH who step=1`` before a
riichi discard; ``DORA hai`` a new kan dora; ``AGARI`` / ``RYUUKYOKU`` end the round.
Tile ids are the engine's (``id // 4`` is the type, 16/52/88 the red fives).
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from urllib.parse import unquote

from ..config import RuleConfig
from .tenhou6 import ImportError_, ImportResult, import_tenhou6
from .tenhou_wall import seed_walls, yama_to_engine

_RED = (16, 52, 88)
_SEED = re.compile(r"mt19937ar-sha512-n288-base64,(.+)")
_DRAW = {"T": 0, "U": 1, "V": 2, "W": 3}
_DISCARD = {"D": 0, "E": 1, "F": 2, "G": 3}
_DRAWS = {None: "流局", "yao9": "九種九牌", "reach4": "四家立直", "ron3": "三家和了",
          "kan4": "四槓散了", "kaze4": "四風連打", "nm": "流し満貫"}  # fmt: skip


def code(tile: int, aka: bool) -> int:
    """Engine / Tenhou tile id -> tenhou.net/6 tile code."""
    if aka and tile in _RED:
        return 51 + _RED.index(tile)
    t = tile // 4
    return 41 + t - 27 if t >= 27 else 11 + 10 * (t // 9) + t % 9


def _meld(m: int) -> tuple[str, int, list[int]]:
    """Tenhou meld bits -> (kind, source seat offset, tile ids). Chi / pon / daiminkan list
    the called tile first; kakan lists the added tile first."""
    src = m & 3
    if m & 4:  # chi
        t, r = divmod(m >> 10, 3)
        base = (t // 7) * 9 + t % 7
        ids = [(base + i) * 4 + ((m >> (3 + 2 * i)) & 3) for i in range(3)]
        return "chi", src, [ids[r]] + ids[:r] + ids[r + 1 :]
    if m & 24:  # pon (bit 3) or kakan (bit 4)
        t, r = divmod(m >> 9, 3)
        unused = (m >> 5) & 3
        ids = [t * 4 + i for i in range(4) if i != unused]
        if m & 8:
            return "pon", src, [ids[r]] + ids[:r] + ids[r + 1 :]
        return "kakan", src, [t * 4 + unused] + ids
    hai = m >> 8  # kan: the called tile (daiminkan) or the last one (ankan)
    ids = [hai] + [hai // 4 * 4 + i for i in range(4) if hai // 4 * 4 + i != hai]
    return ("daiminkan" if src else "ankan"), src, ids


def _call_string(kind: str, src: int, codes: list[int]) -> str:
    c = [f"{x:02d}" for x in codes]
    if kind == "chi":
        return "c" + "".join(c)
    if kind == "pon":  # the letter's place names the source: kamicha 0, toimen 2, shimocha 4
        at = {3: 0, 2: 1, 1: 2}[src]
        return "".join(c[1 : at + 1]) + "p" + c[0] + "".join(c[at + 1 :])
    if kind == "daiminkan":
        at = {3: 0, 2: 1, 1: 3}[src]
        return "".join(c[1 : at + 1]) + "m" + c[0] + "".join(c[at + 1 :])
    if kind == "ankan":
        return "".join(c[1:]) + "a" + c[0]
    return "k" + "".join(c)  # kakan: the added tile first


def _deltas(sc: str) -> list[int]:
    v = [int(x) for x in sc.split(",")]
    return [v[2 * p + 1] * 100 for p in range(4)]


def mjlog_to_tenhou6(xml: str) -> tuple[dict, str | None]:
    """The tenhou.net/6 record of an mjlog, and its shuffle seed (``None`` if absent)."""
    try:
        root = ET.fromstring(xml.strip())
    except ET.ParseError as e:
        raise ImportError_(f"not a Tenhou mjlog: {e}") from None
    if root.tag != "mjloggm":
        raise ImportError_("not a Tenhou mjlog (no <mjloggm> root)")
    go = root.find("GO")
    flags = int(go.get("type", "0")) if go is not None else 0
    if flags & 0x10:
        raise ImportError_("three-player games are not supported")
    aka = not flags & 0x02
    un = root.find("UN")
    names = [unquote(un.get(f"n{p}", "")) if un is not None else "" for p in range(4)]
    sh = root.find("SHUFFLE")
    m = _SEED.match(sh.get("seed", "")) if sh is not None else None
    seed = m.group(1) if m else None

    try:
        log = _rounds(root, aka)
    except (AttributeError, ValueError, TypeError, KeyError, IndexError) as e:
        raise ImportError_(f"damaged Tenhou mjlog: {e}") from None
    if not log:
        raise ImportError_("the mjlog has no rounds")
    first = ("東" if not flags & 0x08 else "南") + ("喰赤" if aka else "喰")
    record = {"name": names, "log": log, "title": ["", ""], "ref": "",
              "rule": {"disp": first, "aka": int(aka)}}  # fmt: skip
    return record, seed


def _rounds(root, aka: bool) -> list[list]:
    """The tenhou.net/6 ``log`` rounds of an mjlog root element."""
    log: list[list] = []
    rnd: list | None = None
    for el in root:
        tag = el.tag
        if tag == "INIT":
            s = [int(x) for x in el.get("seed").split(",")]
            hands = [[int(x) for x in el.get(f"hai{p}").split(",")] for p in range(4)]
            rnd = [[s[0], s[1], s[2]], [int(x) * 100 for x in el.get("ten").split(",")],
                   [code(s[5], aka)], []]  # fmt: skip
            for p in range(4):
                rnd += [sorted(code(t, aka) for t in hands[p]), [], []]
            rnd.append([])
            log.append(rnd)
            drawn: list[int | None] = [None] * 4
            riichi = [False] * 4
            continue
        if rnd is None:
            continue
        if tag[0] in _DRAW and tag[1:].isdigit():
            p, t = _DRAW[tag[0]], int(tag[1:])
            rnd[5 + 3 * p].append(code(t, aka))
            drawn[p] = t
        elif tag[0] in _DISCARD and tag[1:].isdigit():
            p, t = _DISCARD[tag[0]], int(tag[1:])
            d = 60 if t == drawn[p] else code(t, aka)
            rnd[6 + 3 * p].append(f"r{d:02d}" if riichi[p] else d)
            drawn[p], riichi[p] = None, False
        elif tag == "N":
            p = int(el.get("who"))
            kind, src, ids = _meld(int(el.get("m")))
            s = _call_string(kind, src, [code(t, aka) for t in ids])
            if kind in ("chi", "pon", "daiminkan"):
                rnd[5 + 3 * p].append(s)
                if kind == "daiminkan":
                    rnd[6 + 3 * p].append(0)
            else:
                rnd[6 + 3 * p].append(s)
            drawn[p] = None
        elif tag == "REACH" and el.get("step") == "1":
            riichi[int(el.get("who"))] = True
        elif tag == "DORA":
            rnd[2].append(code(int(el.get("hai")), aka))
        elif tag == "AGARI":
            who, frm = int(el.get("who")), int(el.get("fromWho"))
            res = rnd[16] or ["和了"]
            res += [_deltas(el.get("sc")), [who, frm, who, ""]]
            rnd[16] = res
            if el.get("doraHaiUra") and not rnd[3]:
                rnd[3] = [code(int(x), aka) for x in el.get("doraHaiUra").split(",")]
        elif tag == "RYUUKYOKU":
            rnd[16] = [_DRAWS.get(el.get("type"), "流局"), _deltas(el.get("sc"))]
    return log


def import_mjlog(xml: str, rules: RuleConfig | None = None, ref: str = "") -> ImportResult:
    """Import an mjlog; with a shuffle seed, every round's wall is complete."""
    record, seed = mjlog_to_tenhou6(xml)
    record["ref"] = ref
    walls = None
    if seed is not None:
        try:
            raw = seed_walls(seed, len(record["log"]))
        except (ValueError, struct.error) as e:  # binascii.Error is a ValueError
            raise ImportError_(f"the mjlog's shuffle seed is damaged: {e}") from None
        walls = [yama_to_engine(y, rnd[0][0] % 4) for (y, _), rnd in zip(raw, record["log"],
                                                                        strict=True)]  # fmt: skip
    r = import_tenhou6(record, rules, walls=walls)
    r.log.source.update(format="mjlog", ref=ref)
    if walls is not None:
        r.log.source["wall"] = "tenhou-seed"
    return r
