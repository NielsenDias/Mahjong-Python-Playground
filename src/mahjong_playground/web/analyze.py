"""Analyze tab: pasted walls and game logs -> who the walls favoured (#132).

``analyze(text, opts)`` detects what was pasted (in this order):

0. a game link or ID (Tenhou, Riichi City, Mahjong Soul; #129): fetched first, then read
   as below; Tenhou mjlog XML (pasted or fetched) gets complete walls from its shuffle
   seed;
1. a JSON list of 136 ints: a wall in engine layout;
2. a JSON object with a ``log`` list, a JSON list of them, or several pasted one after
   another: tenhou.net/6 games (Tenhou; Mahjong Soul and Riichi City via converters);
3. a JSON object with ``actions``: a playground log;
4. JSON lines or a list of objects with ``type``: mjai (one or more games);
5. anything else: a 136-tile string (Mahjong Soul ``paishan`` order by default).

and returns, per game and round, the per-seat starting stats and wall favour
(:mod:`..favour`), per-game totals, and per account (player name across the games) a
fair-deal test on starting hands. Offline analysis of finished games: it reads the full
engine state, nothing here is an agent.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace

from .. import favour, odds
from ..config import DEFAULT_RULES
from ..importers import ImportError_, import_majsoul, import_mjlog, import_tenhou6
from ..importers.fetch import fetch_record, parse_ref
from ..importers.mjai import import_mjai
from ..importers.paishan import MAJSOUL_VERIFIED, parse_wall_text
from ..log import GameLog
from ..tiles import tiles_to_string

MAX_GAMES = 20
WINDS = "ESWN"
_fetch = fetch_record  # module alias: tests replace it (no network in tests)
_BAD = (ImportError_, ValueError, KeyError, IndexError, TypeError, AttributeError)


def _values(text: str) -> list:
    """Every JSON value in ``text`` (one, or several pasted one after another)."""
    dec = json.JSONDecoder()
    out, i, n = [], 0, len(text)
    while True:
        while i < n and text[i] in " \t\r\n,":
            i += 1
        if i >= n:
            return out
        v, i = dec.raw_decode(text, i)
        out.append(v)


def _detect(text: str, opts: dict) -> tuple[str, list]:
    """(format, items): items are walls ``(wall, aka)`` or game records per format."""
    if text.lstrip().startswith(("<mjloggm", "<?xml")):
        return "mjlog", [text]
    try:
        vals = _values(text)
    except json.JSONDecodeError as e:
        if text[:1] in "{[":
            raise ValueError(f"the pasted JSON is broken at line {e.lineno}, column {e.colno} "
                             f"({e.msg}); is the log cut off?") from None  # fmt: skip
        vals = None
    if vals is None:
        order = opts.get("order", "majsoul")
        try:
            wall, aka = parse_wall_text(text, order, int(opts.get("dealer", 0)))
        except ValueError as e:
            raise ValueError(
                "not a game log (tenhou.net/6, mjai, playground) or a 136-tile wall: " + str(e)
            ) from None
        return ("majsoul-wall" if order == "majsoul" else "engine-wall"), [(wall, aka)]
    if len(vals) == 1 and isinstance(vals[0], list):
        v = vals[0]
        if v and all(isinstance(x, int) and not isinstance(x, bool) for x in v):
            if sorted(v) != list(range(136)):
                raise ValueError("a wall is a list of the 136 tile ids 0..135, each once")
            return "engine-wall", [(v, True)]
        vals = v
    if vals and all(isinstance(x, dict) and x.get("format") == "majsoul-raw" for x in vals):
        return "majsoul", vals
    if any(isinstance(x, dict) and str(x.get("format", "")).startswith("majsoul-")
           for x in vals):  # fmt: skip
        raise ValueError("this Mahjong Soul file is not one the userscript saves; save the "
                         "replay again with the current userscript")  # fmt: skip
    if vals and all(isinstance(x, dict) and isinstance(x.get("log"), list) for x in vals):
        return "tenhou6", vals
    if len(vals) == 1 and isinstance(vals[0], dict) and isinstance(vals[0].get("actions"), list):
        return "playground", vals
    if vals and all(isinstance(x, dict) and isinstance(x.get("type"), str) for x in vals):
        games, cur = [], []
        for e in vals:
            if e["type"] == "start_game" and cur:
                games.append(cur)
                cur = []
            cur.append(e)
        games.append(cur)
        return "mjai", games
    raise ValueError("not a game log (tenhou.net/6, mjai, playground) or a 136-tile wall")


def _load(fmt: str, item, ref: str = "") -> tuple[GameLog, list[str] | None, list | None, str]:
    """(log, names or None, known masks or None, title)."""
    try:
        if fmt == "mjlog":
            r = import_mjlog(item, ref=ref)
            return r.log, r.names, r.known, f"Tenhou {ref}" if ref else "Tenhou game"
        if fmt == "majsoul":
            r = import_majsoul(item)
            return r.log, r.names, r.known, "Mahjong Soul game"
        if fmt == "tenhou6":
            r = import_tenhou6(item)
            title = item.get("title") or item.get("ref") or ""
            if isinstance(title, list):
                title = " ".join(str(x) for x in title if x)
            return r.log, (r.names if len(r.names) == 4 else None), r.known, str(title)
        if fmt == "mjai":
            r = import_mjai(item)
            return r.log, None, r.known, ""
        gl = GameLog.from_dict(item)
        gl.replay()  # check it replays before analysing
        return gl, list(gl.agents) if len(gl.agents) == 4 else None, None, ""
    except _BAD as e:
        raise ValueError(f"could not read the {fmt} log: {e}") from None


def _seat_names(names: list[str] | None, g: int, aliases: dict) -> list[str]:
    if names is None or len(set(names)) < 4 or not all(names):
        names = [f"Game {g + 1} seat {p}" for p in range(4)]
    return [str(aliases.get(n, n)) for n in names]


def _rows(stats: dict, names: list[str], wall: list[int], aka: bool) -> list[dict]:
    rows = []
    for p, row in enumerate(stats["seats"]):
        hand = sorted(wall[13 * p : 13 * p + 13])
        win = stats["favour"]["win"][p] if stats["favour"] else None
        rows.append(dict(row, name=names[p], hand=tiles_to_string(hand, aka), hand_ids=hand,
                         favour=win))  # fmt: skip
    return rows


def _rounds_of(gl: GameLog) -> list[tuple[dict, int, dict | None]]:
    """(setup, first action index, result) per round, by replaying the log."""
    g = gl.new_game()
    out = []

    def setup():
        return {"wall": list(g.state.wall), "dealer": g.kyoku, "round_wind": g.round_wind,
                "scores": list(g.scores), "honba": g.honba, "sticks": g.sticks}  # fmt: skip

    cur, start = setup(), 0
    for i, x in enumerate(gl.actions):
        r = g.step(x >> 7, x & 127)
        if r is not None:
            res = {"kind": r.kind, "winners": list(r.winners), "loser": r.loser,
                   "deltas": list(r.deltas)}  # fmt: skip
            out.append((cur, start, res))
            if g.over:
                return out
            cur, start = setup(), i + 1
    if start < len(gl.actions) or not out:
        out.append((cur, start, None))  # an unfinished last round
    return out


def analyze(text: str, opts: dict | None = None) -> dict:
    """See the module docstring. Raises ``ValueError`` with a message for the user."""
    opts = opts or {}
    text = (text or "").strip()
    if not text:
        raise ValueError("paste a wall or one or more game logs")
    aliases = opts.get("aliases") or {}
    threads = max(1, min(8, (os.cpu_count() or 2) // 2))
    ref = parse_ref(text)
    if ref is not None:
        _, text = _fetch(ref)  # ImportError_ (a ValueError) carries the message for the user
    fmt, items = _detect(text, opts)
    out = {"kind": "games", "format": fmt, "odds_available": odds.available(),
           "games": [], "accounts": [], "warnings": []}  # fmt: skip
    if ref is not None:
        out["source"] = {"client": ref.client, "id": ref.id}
    if fmt.endswith("-wall"):
        wall, aka = items[0]
        dealer = int(opts.get("dealer", 0)) % 4
        st = {"wall": wall, "dealer": dealer, "round_wind": int(opts.get("round_wind", 0)) % 4,
              "scores": [25000] * 4, "honba": 0, "sticks": 0}  # fmt: skip
        rules = replace(DEFAULT_RULES, aka=aka)
        stats = favour.round_favour(st, rules, threads=threads)
        names = [f"Seat {p}" for p in range(4)]
        out.update(kind="wall", verified_order=MAJSOUL_VERIFIED or fmt == "engine-wall")
        out["games"].append({"title": "Pasted wall", "names": names, "log": None, "totals": [],
                             "rounds": [_round(st, 0, None, stats, names, aka)]})  # fmt: skip
        return out
    if len(items) > MAX_GAMES:
        raise ValueError(f"at most {MAX_GAMES} games at once (got {len(items)})")
    accounts: dict[str, dict] = {}
    for gi, item in enumerate(items):
        gl, raw_names, known, title = _load(fmt, item, ref.id if ref is not None else "")
        names = _seat_names(raw_names, gi, aliases)
        rounds = []
        for ri, (st, start, res) in enumerate(_rounds_of(gl)):
            mask = known[ri] if known is not None and ri < len(known) else None
            stats = favour.round_favour(st, gl.rules, mask, seed=ri, threads=threads)
            rounds.append(_round(st, start, res, stats, names, gl.rules.aka))
        out["games"].append({"title": title or f"Game {gi + 1}", "names": names,
                             "log": gl.to_dict(), "rounds": rounds,
                             "wall_source": (gl.source or {}).get("wall"),
                             "totals": _totals(rounds, names)})  # fmt: skip
        for p, name in enumerate(names):
            a = accounts.setdefault(name, {"name": name, "games": 0, "shanten": [], "fav": []})
            a["games"] += 1
            for rnd in rounds:
                a["shanten"].append(rnd["seats"][p]["shanten"])
                if rnd["seats"][p]["favour"] is not None:
                    a["fav"].append(rnd["seats"][p]["favour"])
    for a in accounts.values():
        out["accounts"].append({
            "name": a["name"], "games": a["games"], "rounds": len(a["shanten"]),
            "favour_mean": sum(a["fav"]) / len(a["fav"]) if a["fav"] else None,
            "fair_deal": favour.fair_deal_test(a["shanten"]),
        })  # fmt: skip
    return out


def _round(st: dict, start: int, res, stats: dict, names: list[str], aka: bool) -> dict:
    label = f"{WINDS[st['round_wind']]}{st['dealer'] + 1}-{st['honba']}"
    # replay_at: one action in, so the replay shows this round, not the last one's result
    return {"label": label, "dealer": st["dealer"], "start": start,
            "replay_at": start + 1 if start else 0, "known": stats["known"],
            "dora_indicator": tiles_to_string([st["wall"][126]], aka),
            "seats": _rows(stats, names, st["wall"], aka), "result": res,
            "favour": stats["favour"]}  # fmt: skip


def _totals(rounds: list[dict], names: list[str]) -> list[dict]:
    out = []
    for p, name in enumerate(names):
        fav = [r["seats"][p]["favour"] for r in rounds if r["seats"][p]["favour"] is not None]
        wins = sum(1 for r in rounds if r["result"] and p in r["result"]["winners"])
        sh = [r["seats"][p]["shanten"] for r in rounds]
        out.append({"name": name, "favour": sum(fav) / len(fav) if fav else None, "wins": wins,
                    "start_shanten": sum(sh) / len(sh) if sh else None})  # fmt: skip
    return out
