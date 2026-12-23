"""mjai protocol: export games as mjai events, and play mjai bots (Mortal, ...) (#72).

:class:`MjaiWriter` follows a round on a shadow :class:`~.engine.GameState`. Each step
returns the mjai events it caused (``tsumo``, ``dahai``, ``reach``/``reach_accepted``,
``chi``/``pon``/``daiminkan``/``ankan``/``kakan``, ``dora``, ``hora``/``ryukyoku``).
:func:`export_log` turns a whole :class:`~.log.GameLog` into an mjai log, which
:func:`~.importers.mjai.import_mjai` reads back to the same game.

:class:`MjaiAgent` seats any mjai bot at our table. It rebuilds the action stream from
the table's events, feeds the bot the events that seat may see (other players' draws and
starting hands are ``"?"``) and translates the bot's reaction back into our action.
Backends implement ``start(seat)`` and ``react(event) -> reaction | None``; see
:mod:`.mjai_bots` for Mortal.
"""

from __future__ import annotations

from .actions import (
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
from .agents import Agent, HeuristicAgent, chi_types
from .engine import CALL, F_RED, F_TSUMOGIRI, ROUND_END, SELF, GameState
from .scoring import meld_types

FIVES = (4, 13, 22)
RED_IDS = (16, 52, 88)
_HONORS = "ESWNPFC"
_WINDS = "ESWN"
M_CHI, M_PON, M_DAIMINKAN, M_ANKAN, M_SHOUMINKAN = range(5)


def type_name(t: int, red: bool = False) -> str:
    if t >= 27:
        return _HONORS[t - 27]
    return f"{t % 9 + 1}{'mps'[t // 9]}" + ("r" if red else "")


def tile_name(tid: int, aka: bool = True) -> str:
    return type_name(tid >> 2, aka and tid in RED_IDS)


def parse_name(name: str) -> tuple[int, bool]:
    """mjai tile name -> (type, red)."""
    if name in _HONORS:
        return 27 + _HONORS.index(name), False
    return "mps".index(name[1]) * 9 + int(name[0]) - 1, name.endswith("r")


def _meld_names(kind: int, t: int, red: bool, called: int, called_red: bool) -> list[str]:
    """consumed tiles of a meld (the called tile removed once)."""
    types = list(meld_types(kind, t))
    types.remove(called)
    out = []
    give_red = red and not called_red
    for u in types:
        r = give_red and u in FIVES
        if r:
            give_red = False
        out.append(type_name(u, r))
    return out


class MjaiWriter:
    """Shadow round that emits mjai events (full information) for every step."""

    def __init__(self, rules) -> None:
        self.rules = rules
        self.st: GameState | None = None

    def start_round(self, wall, dealer, round_wind, scores, honba, sticks) -> list[dict]:
        st = self.st = GameState(self.rules)
        st.new_round(wall=list(wall), dealer=dealer, round_wind=round_wind,
                     scores=list(scores), honba=honba, sticks=sticks)  # fmt: skip
        aka = self.rules.aka
        tehais = [[tile_name(x, aka) for x in sorted(wall[13 * p : 13 * p + 13])]
                  for p in range(4)]  # fmt: skip
        ev = [{"type": "start_kyoku", "bakaze": _WINDS[round_wind], "kyoku": dealer + 1,
               "honba": honba, "kyotaku": sticks, "oya": dealer,
               "dora_marker": tile_name(st.dora_indicators[0], aka),
               "scores": list(scores), "tehais": tehais}]  # fmt: skip
        ev.append({"type": "tsumo", "actor": dealer, "pai": tile_name(st.drawn[dealer], aka)})
        return ev

    def step(self, p: int, a: int) -> list[dict]:
        st = self.st
        aka = self.rules.aka
        ev: list[dict] = []
        phase = st.phase
        live_pos, live_end, num_dora = st.live_pos, st.live_end, st.num_dora
        riichi = list(st.riichi)
        nmelds = [len(m) for m in st.melds]
        window_tile, window_red, discarder = st.window_tile, st.window_red, st.last_discarder
        if phase == SELF:
            if a == RIICHI:
                ev.append({"type": "reach", "actor": p})
            elif a < RIICHI:
                pass  # dahai is read from the pond after the step
            elif SELF_KAN <= a < SELF_KAN + 34:
                t = a - SELF_KAN
                if st.counts[p][t] == 4:
                    names = [type_name(t, aka and t in FIVES and i == 0 and
                                       bool(st.aka[p] >> FIVES.index(t) & 1))
                             for i in range(4)]  # fmt: skip
                    ev.append({"type": "ankan", "actor": p, "consumed": names})
                else:
                    red_held = t in FIVES and bool(st.aka[p] >> FIVES.index(t) & 1)
                    meld = next(m for m in st.melds[p] if m[0] == M_PON and m[1] == t)
                    pon_red = meld[3]
                    consumed = [type_name(t, aka and pon_red and i == 0) for i in range(3)]
                    ev.append({"type": "kakan", "actor": p, "pai": type_name(t, red_held),
                               "consumed": consumed})  # fmt: skip
        nd = len(st.discards[p]) if phase == SELF else -1
        st.step(p, a, validate=False)
        if phase == SELF and a < RIICHI and len(st.discards[p]) > nd:
            d = st.discards[p][-1]
            ev.append({"type": "dahai", "actor": p, "pai": type_name(d & 63, bool(d & F_RED)),
                       "tsumogiri": bool(d & F_TSUMOGIRI)})  # fmt: skip
        ev += [{"type": "reach_accepted", "actor": q} for q in range(4)
               if st.riichi[q] and not riichi[q]]  # fmt: skip
        for q in range(4):
            if len(st.melds[q]) > nmelds[q]:
                kind, t, _rel, red = st.melds[q][-1]
                if kind in (M_CHI, M_PON, M_DAIMINKAN):
                    name = {M_CHI: "chi", M_PON: "pon", M_DAIMINKAN: "daiminkan"}[kind]
                    consumed = _meld_names(kind, t, red, window_tile, window_red)
                    ev.append({"type": name, "actor": q, "target": discarder,
                               "pai": type_name(window_tile, window_red),
                               "consumed": consumed})  # fmt: skip
        if st.phase != ROUND_END:
            ev += [{"type": "dora", "dora_marker": tile_name(st.dora_indicators[i], aka)}
                   for i in range(num_dora, st.num_dora)]  # fmt: skip
            if st.phase == SELF and (st.live_pos > live_pos or st.live_end < live_end):
                q = st.turn
                ev.append({"type": "tsumo", "actor": q, "pai": tile_name(st.drawn[q], aka)})
        else:
            r = st.result
            if r.kind in ("tsumo", "ron"):
                ura = [tile_name(x, aka) for x in st.ura_indicators] \
                    if any(st.riichi[w] for w in r.winners) else []  # fmt: skip
                for i, w in enumerate(r.winners):
                    target = w if r.kind == "tsumo" else r.loser
                    ev.append({"type": "hora", "actor": w, "target": target,
                               "deltas": list(r.deltas) if i == 0 else [0, 0, 0, 0],
                               "ura_markers": ura})  # fmt: skip
            else:
                ev.append({"type": "ryukyoku", "deltas": list(r.deltas)})
            ev.append({"type": "end_kyoku"})
        return ev


def export_log(log) -> list[dict]:
    """A whole :class:`~.log.GameLog` as an mjai event list (full information)."""
    g = log.new_game()
    rules = log.rules
    w = MjaiWriter(rules)
    out = [{"type": "start_game", "names": list(log.agents) or ["", "", "", ""],
            "kyoku_first": 4 if rules.game_length == "tonpuusen" else 0,
            "aka_flag": rules.aka}]  # fmt: skip
    out += w.start_round(g.state.wall, g.kyoku, g.round_wind, g.scores, g.honba, g.sticks)
    for x in log.actions:
        p, a = x >> 7, x & 127
        out += w.step(p, a)
        r = g.step(p, a)
        if r is not None and not g.over:
            out += w.start_round(g.state.wall, g.kyoku, g.round_wind, g.scores, g.honba,
                                 g.sticks)  # fmt: skip
    out.append({"type": "end_game"})
    return out


def visible(event: dict, seat: int) -> dict:
    """The event as ``seat`` sees it."""
    t = event["type"]
    if t == "tsumo" and event["actor"] != seat:
        return dict(event, pai="?")
    if t == "start_kyoku":
        return dict(event, tehais=[h if p == seat else ["?"] * 13
                                   for p, h in enumerate(event["tehais"])])  # fmt: skip
    return event


# --- reactions -> actions ---------------------------------------------------------------


def reaction_to_action(r: dict, st: GameState, p: int) -> int:
    """Our action for an mjai reaction (no legality check)."""
    t = r.get("type")
    if t in (None, "none"):
        return PASS
    if t == "dahai":
        u, red = parse_name(r["pai"])
        if red and st.rules.aka and u in FIVES and st.aka[p] >> FIVES.index(u) & 1:
            return DISCARD_AKA + FIVES.index(u)
        return u
    if t == "reach":
        return RIICHI
    if t == "hora":
        return TSUMO if st.phase == SELF else RON
    if t == "ryukyoku":
        return KYUUSHU
    if t == "pon":
        return PON
    if t == "daiminkan":
        return DAIMINKAN
    if t in ("ankan", "kakan"):
        name = r["consumed"][0] if t == "ankan" else r["pai"]
        return SELF_KAN + parse_name(name)[0]
    if t == "chi":
        types = sorted(parse_name(x)[0] for x in r["consumed"])
        for a in (CHI_LOW, CHI_MID, CHI_HIGH):
            if sorted(chi_types(st.window_tile, a)) == types:
                return a
    raise ValueError(f"unknown mjai reaction {r!r}")


def action_to_reaction(a: int, st: GameState, p: int) -> dict:
    """The mjai reaction for our action ``a`` by seat ``p`` (inverse of the above)."""
    aka = st.rules.aka
    if a < RIICHI:
        red = a >= DISCARD_AKA
        t = FIVES[a - DISCARD_AKA] if red else a
        d = st.drawn[p]
        tsumogiri = d is not None and d >= 0 and d >> 2 == t and (d in RED_IDS) == red
        return {"type": "dahai", "actor": p, "pai": type_name(t, red), "tsumogiri": tsumogiri}
    if a == RIICHI:
        return {"type": "reach", "actor": p}
    if a in (TSUMO, RON):
        target = p if a == TSUMO else st.last_discarder
        return {"type": "hora", "actor": p, "target": target}
    if a == KYUUSHU:
        return {"type": "ryukyoku", "actor": p}
    if a == PASS:
        return {"type": "none"}
    w, wr = st.window_tile, st.window_red
    has_red = {u: bool(st.aka[p] >> i & 1) for i, u in enumerate(FIVES)}
    if a in (CHI_LOW, CHI_MID, CHI_HIGH):
        consumed = [type_name(u, aka and u in FIVES and has_red[u]) for u in chi_types(w, a)]
        return {"type": "chi", "actor": p, "target": st.last_discarder,
                "pai": type_name(w, wr), "consumed": consumed}  # fmt: skip
    if a in (PON, DAIMINKAN):
        n = 2 if a == PON else 3
        red = aka and w in FIVES and has_red[w]
        consumed = [type_name(w, red and i == 0) for i in range(n)]
        return {"type": "pon" if a == PON else "daiminkan", "actor": p,
                "target": st.last_discarder, "pai": type_name(w, wr),
                "consumed": consumed}  # fmt: skip
    t = a - SELF_KAN
    red = aka and t in FIVES and has_red[t]
    if st.counts[p][t] == 4:
        return {"type": "ankan", "actor": p,
                "consumed": [type_name(t, red and i == 0) for i in range(4)]}  # fmt: skip
    return {"type": "kakan", "actor": p, "pai": type_name(t, red),
            "consumed": [type_name(t) for _ in range(3)]}  # fmt: skip


def mortal_action(idx: int, mask: int, in_call: bool) -> int | None:
    """Our action for Mortal's action index (its 46-action space, see libriichi
    ``consts.rs``): 0-36 discards, 37 riichi, 38-40 chi, 41 pon, 42 kan, 43 agari,
    44 ryukyoku, 45 pass. ``None`` if it has no single equivalent."""
    if 0 <= idx <= 41:
        return idx  # same numbering: tile types, red fives, riichi, chi low/mid/high, pon
    if idx == 42:
        if in_call:
            return DAIMINKAN
        kans = [a for a in range(SELF_KAN, SELF_KAN + 34) if mask >> a & 1]
        return kans[0] if len(kans) == 1 else None
    return {43: RON if in_call else TSUMO, 44: KYUUSHU, 45: PASS}.get(idx)


def _q_info(meta, mask: int, in_call: bool) -> dict | None:
    if not isinstance(meta, dict):
        return None
    qs, bits = meta.get("q_values"), meta.get("mask_bits")
    if not isinstance(qs, list) or not isinstance(bits, int):
        return None
    idxs = [i for i in range(46) if bits >> i & 1]
    out = []
    for i, q in zip(idxs, qs, strict=False):
        a = mortal_action(i, mask, in_call)
        if a is not None:
            out.append((a, round(float(q), 4)))
    return {"q": out} if out else None


class MjaiAgent(Agent):
    """Seat an mjai bot. ``backend``: object with ``start(seat)`` and ``react(event)``.

    Illegal or missing reactions fall back to the heuristic bot (counted in
    ``fallbacks``) so a long tournament never stops on one bad decision.
    """

    name = "mjai"

    def __init__(self, backend, name: str = "mjai") -> None:
        self.backend = backend
        self.name = name
        self.fallback = HeuristicAgent()
        self.fallbacks = 0
        self.decisions = 0

    def reset(self, seat: int, rules) -> None:
        super().reset(seat, rules)
        self.seat = seat
        self.rules = rules
        self.writer = MjaiWriter(rules)
        self.reaction = None
        self.started = False
        self.backend.start(seat)
        self._send({"type": "start_game", "id": seat, "names": ["0", "1", "2", "3"],
                    "kyoku_first": 4 if rules.game_length == "tonpuusen" else 0,
                    "aka_flag": rules.aka})  # fmt: skip

    def _send(self, event: dict) -> None:
        self.reaction = self.backend.react(visible(event, self.seat))

    def _send_all(self, events: list[dict]) -> None:
        for e in events:
            self._send(e)

    def _shadow_step(self, p: int, a: int) -> None:
        self._send_all(self.writer.step(p, a))

    def _close_window(self, call: tuple[int, int] | None = None, rons=()) -> None:
        """Answer the shadow's open call window (everyone passes unless told)."""
        st = self.writer.st
        while st.phase == CALL:
            q = st.to_act()[0]
            a = PASS
            if call is not None and q == call[0]:
                a = call[1]
            elif q in rons:
                a = RON
            self._shadow_step(q, a)

    def observe(self, obs, event) -> None:
        kind, p, a = event
        if kind == "round_start":
            s = obs._s
            self._send_all(self.writer.start_round(s.wall, s.dealer, s.round_wind, s.scores,
                                                   s.honba, s.sticks))  # fmt: skip
            self.started = True
        elif kind == "action":
            self._close_window()
            self._shadow_step(p, a)
        elif kind == "call" and a != RON:  # rons are answered at round end
            self._close_window(call=(p, a))
        elif kind == "round_end":
            st = self.writer.st
            if st.phase == CALL:
                rons = tuple(a.winners) if a.kind == "ron" else ()
                if a.kind == "sanchahou":  # three rons abort the hand: it names no winners
                    rons = tuple(q for q in range(4) if st.call_masks[q] >> RON & 1)
                self._close_window(rons=rons)
            if st.phase != ROUND_END:
                raise RuntimeError("mjai shadow out of sync at round end")

    def act(self, obs, mask: int) -> int:
        self.decisions += 1
        self.last_info = None
        if obs.phase != CALL:
            self._close_window()  # everyone passed: the shadow draws for the next player
        r = self.reaction
        a = None
        if r is not None:
            self.last_info = _q_info(r.get("meta"), mask, obs.phase == CALL)
            try:
                a = reaction_to_action(r, self.writer.st, self.seat)
            except (ValueError, KeyError):
                a = None
        if a is None or not mask >> a & 1:
            self.fallbacks += 1
            return self.fallback.act(obs, mask)
        if a == RIICHI:
            self.reaction = None  # the riichi discard is asked for after the reach event
        return a
