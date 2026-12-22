"""Import Mahjong Soul game records saved by the userscript (#129, #132).

``web/static/majsoul-capture.user.js`` saves the game server's answer to a replay request
as ``{"format": "majsoul-raw", "response": <base64>}`` (plus ``"data"`` when an older
record lives in a separate file). That answer is protobuf (Mahjong Soul's ``liqi``
messages); this module reads the few fields it needs with a small wire-format decoder,
so nothing beyond the standard library is required (the website runs it in Pyodide).

The record is turned into a tenhou.net/6 record and imported with
:func:`~.tenhou6.import_tenhou6`, like Tenhou's mjlog. Every round carries its whole wall
(``paishan``, :mod:`.paishan`), so imported games have complete walls; each wall is checked
against the round's hash (sha256 of paishan + salt, or the older md5) first.

Messages read (field numbers as found in records):

- ``ResGameRecord``: 3 ``head`` (``RecordGame``: 1 uuid, 5 config with 2.1 mode, 11
  accounts with 2 seat and 3 nickname), 4 ``data``, 5 ``data_url``.
- ``GameDetailRecords``: 1 ``records`` (older) or 3 ``actions`` whose 3 ``result`` is a
  wrapped record (newer).
- ``RecordNewRound``: 1 chang, 2 ju, 3 ben, 4 dora (older), 5 scores, 6 liqibang, 7-10
  tiles0-3, 13 md5, 14 paishan, 16 doras, 22 sha256, 25 salt.
- ``RecordDealTile``: 1 seat, 2 tile. ``RecordDiscardTile``: 1 seat, 2 tile, 3 is_liqi,
  5 moqie, 9 is_wliqi. ``RecordChiPengGang``: 1 seat, 2 type (0 chi, 1 pon, 2 kan),
  3 tiles, 4 froms. ``RecordAnGangAddGang``: 1 seat, 2 type (2 added, 3 closed), 3 tile.
- ``RecordHule``: 1 hules (4 seat, 5 zimo, 9 li_doras), 3 delta_scores.
  ``RecordNoTile``: 1 liujumanguan. ``RecordLiuJu``: 1 type.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json

from ..config import RuleConfig
from .mjlog import _call_string, code
from .paishan import parse_wall_text
from .tenhou6 import ImportError_, ImportResult, import_tenhou6

_ABORTS = {1: "九種九牌", 2: "四風連打", 3: "四槓散了", 4: "四家立直", 5: "三家和了"}
_THREE_PLAYER_MODES = range(11, 20)


# --- protobuf wire format -------------------------------------------------------------


def _varint(b: bytes, i: int) -> tuple[int, int]:
    x = s = 0
    while True:
        c = b[i]
        i += 1
        x |= (c & 127) << s
        s += 7
        if c < 128:
            return x, i


def _msg(b: bytes) -> dict[int, list]:
    """Field number -> values (ints for varints, bytes for everything else)."""
    out: dict[int, list] = {}
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        f, w = key >> 3, key & 7
        if w == 0:
            v, i = _varint(b, i)
        elif w == 2:
            n, i = _varint(b, i)
            v = b[i : i + n]
            if len(v) != n:
                raise ValueError("truncated message")
            i += n
        elif w == 5:
            v, i = b[i : i + 4], i + 4
        elif w == 1:
            v, i = b[i : i + 8], i + 8
        else:
            raise ValueError(f"unknown wire type {w}")
        out.setdefault(f, []).append(v)
    return out


def _int(m: dict, f: int, default: int = 0) -> int:
    v = m.get(f)
    return v[0] if v and isinstance(v[0], int) else default


def _str(m: dict, f: int) -> str:
    v = m.get(f)
    return v[0].decode() if v and isinstance(v[0], bytes) else ""


def _strs(m: dict, f: int) -> list[str]:
    return [x.decode() for x in m.get(f, []) if isinstance(x, bytes)]


def _packed(m: dict, f: int) -> list[int]:
    """A repeated int32 field, packed or not (negative values are 64-bit varints)."""
    out: list[int] = []
    for v in m.get(f, []):
        if isinstance(v, int):
            out.append(v)
            continue
        i = 0
        while i < len(v):
            x, i = _varint(v, i)
            out.append(x)
    return [x - (1 << 64) if x >= 1 << 63 else x for x in out]


def _unwrap(b: bytes) -> tuple[str, bytes]:
    """``Wrapper{1: name, 2: data}`` -> (name without ``.lq.``, data)."""
    m = _msg(b)
    return _str(m, 1).removeprefix(".lq."), (m.get(2) or [b""])[0]


# --- the record -----------------------------------------------------------------------


def read_raw(obj: dict) -> dict:
    """Decode a userscript file into ``{"uuid", "mode", "names", "rounds"}``; each round is
    ``{"new": RecordNewRound fields, "events": [(name, fields)], "paishan", "hash_ok"}``."""
    if not isinstance(obj, dict) or obj.get("format") != "majsoul-raw":
        raise ImportError_("not a Mahjong Soul file saved by the userscript")
    try:
        resp = base64.b64decode(obj["response"], validate=True)
        _, body = _unwrap(resp)
        res = _msg(body)
        head = _msg((res.get(3) or [b""])[0])
        data = (res.get(4) or [b""])[0]
        if not data and obj.get("data"):
            data = base64.b64decode(obj["data"], validate=True)
        if not data:
            raise ImportError_(
                "the file has no game data"
                + (f" ({obj['data_error']})" if obj.get("data_error") else "")
            )
        name, detail = _unwrap(data)
        if name != "GameDetailRecords":
            raise ImportError_(f"unexpected game data ({name or 'unnamed'})")
        det = _msg(detail)
        wrapped = list(det.get(1, []))
        for a in det.get(3, []):
            am = _msg(a)
            if am.get(3):
                wrapped.append(am[3][0])
        events = [_unwrap(w) for w in wrapped]
    except (KeyError, IndexError, ValueError, TypeError, binascii.Error) as e:
        if isinstance(e, ImportError_):
            raise
        raise ImportError_(f"damaged Mahjong Soul file: {e}") from None

    names = [""] * 4
    for acc in head.get(11, []):
        am = _msg(acc)
        seat = _int(am, 2)
        if 0 <= seat < 4:
            names[seat] = _str(am, 3)
    cfg = _msg((head.get(5) or [b""])[0])
    mode = _int(_msg((cfg.get(2) or [b""])[0]), 1)

    rounds: list[dict] = []
    for name, b in events:
        m = _msg(b)
        if name == "RecordNewRound":
            ps = _str(m, 14)
            sha, salt, md5 = _str(m, 22), _str(m, 25), _str(m, 13)
            if sha:
                ok = hashlib.sha256((ps + salt).encode()).hexdigest() == sha
            elif md5:
                ok = hashlib.md5(ps.encode()).hexdigest() == md5
            else:
                ok = None  # nothing to check against
            rounds.append({"new": m, "events": [], "paishan": ps, "hash_ok": ok})
        elif rounds:
            rounds[-1]["events"].append((name, m))
    if not rounds:
        raise ImportError_("the Mahjong Soul record has no rounds")
    return {"uuid": _str(head, 1) or obj.get("uuid", ""), "mode": mode, "names": names,
            "rounds": rounds}  # fmt: skip


def _round(r: dict, aka: bool) -> tuple[list, list[int]]:
    """One round -> (tenhou.net/6 round, engine-layout wall)."""
    m = r["new"]
    chang, ju, ben, sticks = _int(m, 1), _int(m, 2), _int(m, 3), _int(m, 6)
    dealer = ju % 4
    ps = r["paishan"]
    if len(ps) != 272:
        raise ImportError_("a round without its wall (paishan); the record is too old or "
                           "damaged")  # fmt: skip
    wall, _ = parse_wall_text(ps, "majsoul", dealer)
    if r["hash_ok"] is False:
        raise ImportError_(f"round {'ESWN'[chang % 4]}{ju + 1}: the wall does not match the "
                           "round's hash")  # fmt: skip
    if any(not m.get(7 + s) for s in range(4)):
        raise ImportError_("three-player games are not supported")

    def c(t: str) -> int:
        return code(parse_wall_text_tile(t), aka)

    scores = _packed(m, 5)
    haipai = [sorted(code(t, aka) for t in wall[13 * p : 13 * p + 13]) for p in range(4)]
    takes: list[list] = [[] for _ in range(4)]
    discards: list[list] = [[] for _ in range(4)]
    takes[dealer].append(code(wall[52], aka))
    pons: dict[tuple[int, int], list[int]] = {}
    last_from = dealer
    kans = 0
    result: list = []
    ura: list[int] = []
    for name, e in r["events"]:
        seat = _int(e, 1)
        if name == "RecordDealTile":
            takes[seat].append(c(_str(e, 2)))
        elif name == "RecordDiscardTile":
            t = _str(e, 2)
            d = 60 if _int(e, 5) else c(t)
            riichi = _int(e, 3) or _int(e, 9)
            discards[seat].append(f"r{d:02d}" if riichi else d)
            last_from = seat
        elif name == "RecordChiPengGang":
            kind = {0: "chi", 1: "pon", 2: "daiminkan"}.get(_int(e, 2))
            if kind is None:
                raise ImportError_(f"unknown call type {_int(e, 2)}")
            tiles, froms = _strs(e, 3), _packed(e, 4)
            k = next(i for i, f in enumerate(froms) if f != seat)
            codes = [c(tiles[k])] + [c(t) for i, t in enumerate(tiles) if i != k]
            src = (froms[k] - seat) % 4
            takes[seat].append(_call_string(kind, src, codes))
            if kind == "pon":
                pons[(seat, parse_wall_text_tile(tiles[0]) >> 2)] = codes
            if kind == "daiminkan":
                discards[seat].append(0)
                kans += 1
        elif name == "RecordAnGangAddGang":
            t = _str(e, 3)
            tid = parse_wall_text_tile(t)
            if _int(e, 2) == 3:  # closed kan: the four tiles of the type, red five last
                ids = [tid >> 2 << 2 | i for i in range(4)]
                codes = sorted(code(x, aka) for x in ids)
                discards[seat].append(_call_string("ankan", 0, [codes[-1]] + codes[:-1]))
            else:
                base = pons.get((seat, tid >> 2))
                if base is None:
                    raise ImportError_("an added kan without its pon")
                discards[seat].append(_call_string("kakan", 0, [c(t)] + base))
            kans += 1
            last_from = seat
        elif name == "RecordHule":
            hules = [_msg(h) for h in e.get(1, [])]
            deltas = _packed(e, 3)
            result = ["和了"]
            for i, h in enumerate(hules):
                who = _int(h, 4)
                frm = who if _int(h, 5) else last_from
                result += [deltas if i == 0 else [0, 0, 0, 0], [who, frm, who, ""]]
                if not ura and h.get(9):
                    ura = [c(t) for t in _strs(h, 9)]
        elif name == "RecordNoTile":
            result = ["流し満貫" if _int(e, 1) else "流局"]
        elif name == "RecordLiuJu":
            result = [_ABORTS.get(_int(e, 1), "流局")]
    dora = [code(wall[126 + 2 * i], aka) for i in range(min(kans, 4) + 1)]
    rnd = [[chang * 4 + ju, ben, sticks], scores, dora, ura]
    for p in range(4):
        rnd += [haipai[p], takes[p], discards[p]]
    rnd.append(result)
    return rnd, wall


def parse_wall_text_tile(t: str) -> int:
    """A Mahjong Soul tile name (``5m``, ``0m`` red five) -> a tile id of that tile."""
    if len(t) != 2 or t[0] not in "0123456789" or t[1] not in "mpsz":
        raise ImportError_(f"bad tile {t!r}")
    n, suit = int(t[0]), "mpsz".index(t[1])
    if n == 0:
        return (16, 52, 88)[suit]
    tid = (suit * 9 + n - 1) * 4
    return tid + 1 if n == 5 and suit < 3 else tid  # a plain five is never the red id


def majsoul_to_tenhou6(obj: dict) -> tuple[dict, list[list[int]]]:
    """(tenhou.net/6 record, engine-layout walls) of a userscript file."""
    raw = read_raw(obj)
    if raw["mode"] in _THREE_PLAYER_MODES:
        raise ImportError_("three-player games are not supported")
    aka = any("0" in r["paishan"][0::2] for r in raw["rounds"])
    log, walls = [], []
    try:
        for r in raw["rounds"]:
            rnd, wall = _round(r, aka)
            log.append(rnd)
            walls.append(wall)
    except (ValueError, StopIteration, IndexError) as e:
        if isinstance(e, ImportError_):
            raise
        raise ImportError_(f"damaged Mahjong Soul record: {e}") from None
    disp = ("東" if raw["mode"] in (1, 11) else "南") + ("喰赤" if aka else "喰")
    record = {"name": raw["names"], "log": log, "title": ["Mahjong Soul", raw["uuid"]],
              "ref": raw["uuid"], "rule": {"disp": disp, "aka": int(aka)}}  # fmt: skip
    return record, walls


def import_majsoul(obj: dict | str, rules: RuleConfig | None = None) -> ImportResult:
    """Import a userscript file (dict or JSON text); every round's wall is complete."""
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except json.JSONDecodeError as e:
            raise ImportError_(f"not a Mahjong Soul file: {e}") from None
    record, walls = majsoul_to_tenhou6(obj)
    r = import_tenhou6(record, rules, walls=walls)
    r.log.source.update(format="majsoul", ref=record["ref"], wall="paishan")
    return r
