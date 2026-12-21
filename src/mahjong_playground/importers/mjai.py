"""Import mjai event logs (Mortal / libriichi's format) into a GameLog.

mjai lists every event in order (``tsumo``, ``dahai``, ``chi``/``pon``/``daiminkan``,
``ankan``/``kakan``, ``reach``, ``hora``, ``ryukyoku``), so unlike tenhou.net/6 the
turn order needs no reconstruction. Each round is turned into the tenhou6 importer's
internal event list and replayed through the engine with the same legality checks and
wall rebuild (:mod:`.tenhou6`).

Besides the log, the result carries ``bounds``: the index in ``log.actions`` where each
round starts (used to replay single rounds, e.g. for behaviour cloning).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..config import RuleConfig
from ..game import Game
from ..log import GameLog
from .tenhou6 import (
    KYUUSHU_NAMES,
    WIN,
    ImportError_,
    _build_wall,
    _Desync,
    _drive,
    _result_deltas,
    tile_type,
)

_HONORS = {"E": 41, "S": 42, "W": 43, "N": 44, "P": 45, "F": 46, "C": 47}
_SUITS = {"m": 10, "p": 20, "s": 30}
_WINDS = "ESWN"


def code(pai: str) -> int:
    """mjai tile name ("5m", "5mr", "E", "P", ...) -> tenhou code."""
    c = _HONORS.get(pai)
    if c is not None:
        return c
    if len(pai) == 3 and pai[2] == "r" and pai[0] == "5" and pai[1] in _SUITS:
        return 50 + _SUITS[pai[1]] // 10
    if len(pai) == 2 and pai[1] in _SUITS and pai[0].isdigit() and pai[0] != "0":
        return _SUITS[pai[1]] + int(pai[0])
    raise ImportError_(f"bad mjai tile {pai!r}")


@dataclass
class MjaiResult:
    log: GameLog
    bounds: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    final_scores: list[int] = field(default_factory=list)
    ranking: list[int] = field(default_factory=list)  # seats, 1st to 4th
    known: list[list[bool]] = field(default_factory=list)  # shown wall positions (#132)


def _split(events: list[dict]) -> list[list[dict]]:
    rounds, cur = [], None
    for e in events:
        t = e.get("type")
        if t == "start_kyoku":
            cur = [e]
        elif t == "end_kyoku":
            if cur is not None:
                rounds.append(cur)
            cur = None
        elif cur is not None:
            cur.append(e)
    return rounds


def _round_plan(evs: list[dict]):
    """One round's mjai events -> (setup, internal events, fake tenhou6 result)."""
    s = evs[0]
    dealer = int(s["oya"])
    haipai = [[code(x) for x in h] for h in s["tehais"]]
    dora = [code(s["dora_marker"])]
    ura: list[int] = []
    out = []
    rinshan = False
    last = None  # last game event (not dora / reach_accepted)
    wins, deltas, status = [], [], ""
    for e in evs[1:]:
        t = e["type"]
        if t == "tsumo":
            out.append(("draw", e["actor"], code(e["pai"]), rinshan))
            rinshan = False
        elif t == "dahai":
            out.append(("discard", e["actor"], code(e["pai"])))
        elif t == "reach":
            out.append(("riichi", e["actor"]))
        elif t in ("chi", "pon", "daiminkan"):
            c = code(e["pai"])
            out.append(("call", e["actor"], t, c, [c] + [code(x) for x in e["consumed"]]))
            rinshan = t == "daiminkan"
        elif t == "ankan":
            out.append(("ankan", e["actor"], tile_type(code(e["consumed"][0]))[0]))
            rinshan = True
        elif t == "kakan":
            out.append(("kakan", e["actor"], tile_type(code(e["pai"]))[0]))
            rinshan = True
        elif t == "dora":
            dora.append(code(e["dora_marker"]))
            continue
        elif t == "reach_accepted":
            continue
        elif t == "hora":
            wins.append((int(e["actor"]), int(e["target"])))
            deltas.append(list(e["deltas"]))
            if e.get("ura_markers"):
                ura = [code(x) for x in e["ura_markers"]]
            status = WIN
            continue
        elif t == "ryukyoku":
            deltas.append(list(e.get("deltas") or [0, 0, 0, 0]))
            status = "流局"
            if last is not None and last["type"] == "tsumo":
                status = KYUUSHU_NAMES[0]
            continue
        else:
            raise ImportError_(f"unknown mjai event {t!r}")
        last = e
    if not status or last is None:
        raise ImportError_("round has no result")
    if status == WIN and wins[0][0] == wins[0][1] or status == KYUUSHU_NAMES[0]:
        out.append(("end_self", last["actor"]))
    else:
        out.append(("end_call", last["actor"]))
    if status == WIN:
        res = [WIN]
        for (w, f), d in zip(wins, deltas, strict=True):
            res += [d, [w, f, w]]
    elif status == "流局":
        res = [status, *deltas]
    else:
        res = [status]
    setup = {"dealer": dealer, "round_wind": _WINDS.index(s["bakaze"]),
             "honba": int(s["honba"]), "sticks": int(s["kyotaku"]),
             "scores": [int(x) for x in s["scores"]]}  # fmt: skip
    return setup, haipai, out, dora, ura, res, deltas


def import_mjai(events: list[dict] | str, rules: RuleConfig | None = None) -> MjaiResult:
    """Convert an mjai log (list of event dicts, or JSON lines) into a GameLog.

    ``rules`` defaults to Tenhou's (hanchan, red fives); pass the right game length for
    tonpuusen logs. Raises :class:`ImportError_` if the log does not replay.
    """
    if isinstance(events, str):
        events = [json.loads(x) for x in events.splitlines() if x.strip()]
    if rules is None:
        rules = RuleConfig()
        if events and events[0].get("type") == "start_game":
            st = events[0]
            from dataclasses import replace

            rules = replace(rules, aka=bool(st.get("aka_flag", True)),
                            game_length="tonpuusen" if st.get("kyoku_first") == 4
                            else "hanchan")  # fmt: skip
    plans, rounds, known = [], [], []
    for i, evs in enumerate(_split(events)):
        try:
            setup, haipai, out, dora, ura, res, deltas = _round_plan(evs)
            setup["wall"], seen = _build_wall(haipai, out, dora, ura, rules.aka)
        except (_Desync, KeyError, ValueError, IndexError) as e:
            raise ImportError_(f"round {i}: {e}") from None
        rounds.append(setup)
        known.append(seen)
        plans.append((i, out, res))
    if not rounds:
        raise ImportError_("no rounds")
    log = GameLog(seed=0, rules=rules, rounds=rounds, source={"format": "mjai"})
    game = Game(rules, 0, rounds=rounds)
    bounds, warnings = [], []
    # a 17-entry stand-in for the tenhou6 round: _drive reads only the result
    for i, out, res in plans:
        bounds.append(len(log.actions))
        try:
            _drive(game, log, out, [None] * 16 + [res])
        except (_Desync, ValueError) as e:
            raise ImportError_(f"round {i}: {e}") from None
        got = list(game.history[-1][3].deltas)
        want = _result_deltas([res])
        if want:
            total = [sum(d[q] for d in want) for q in range(4)]
            if total != got:
                warnings.append(f"round {i}: score change {got} here, {total} in the log")
    final = list(game.scores) if game.over else []
    ranking = list(game.ranking) if game.over else []
    return MjaiResult(
        log=log,
        bounds=bounds,
        warnings=warnings,
        final_scores=final,
        ranking=ranking,
        known=known,
    )
