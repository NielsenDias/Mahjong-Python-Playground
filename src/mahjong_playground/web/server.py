"""Local web GUI for play-testing (#47).

Runs in its own process and talks to the engine only through the public ``Game`` /
``Table`` / agent API; nothing here is imported by the engine.

    python -m mahjong_playground.web [--port 8765] [--no-browser]
"""

import argparse
import json
import os
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ..actions import (
    CHI_HIGH,
    CHI_LOW,
    CHI_MID,
    DISCARD_AKA,
    FIVES,
    SELF_KAN,
    action_name,
    mask_to_list,
)
from ..agents import Agent, HeuristicAgent, RuleBasedAgent, chi_types
from ..arena import registry
from ..config import DEFAULT_RULES
from ..engine import (
    CALL,
    DEAD_START,
    DORA_INDICATORS,
    F_CALLED,
    F_RED,
    F_RIICHI,
    F_TSUMOGIRI,
    RINSHAN,
    ROUND_END,
    URA_INDICATORS,
    GameState,
)
from ..log import WIND_NAMES, GameLog, rules_from_dict
from ..runner import Table
from ..scoring import meld_types
from ..testing import make_wall
from .api import dispatch
from .hints import discard_hints
from .results import ResultsStore
from .seats import BC_HOUOU, NETWORK_PREFIXES, network_status

STATIC = Path(__file__).parent / "static"
RED_IDS = (16, 52, 88)


class HumanAgent(Agent):
    """Placeholder: humans act through the HTTP API."""

    name = "human"

    def act(self, obs, mask):  # pragma: no cover - never called
        raise RuntimeError("human seats act via /api/act")


def make_agent(kind: str, seed: int) -> Agent:
    """A seat: ``human``, ``guest`` (a room guest, #149; the heuristic plays it while
    nobody sits there), the explaining heuristic, any registry bot, ``ckpt:`` or
    ``mortal:`` networks (and the legacy ``rule:`` presets)."""
    if kind == "human":
        return HumanAgent()
    if kind == "guest":
        return HeuristicAgent(explain=True)
    if kind == "heuristic":
        return HeuristicAgent(explain=True)
    if kind == BC_HOUOU:  # the packaged behaviour-cloning net, numpy (also on the website)
        from ..train.numpy_net import NumpyPolicyAgent

        return NumpyPolicyAgent()
    if kind.startswith("rule:"):  # rule:<calls>:<keep>:<tsumogiri 0/1>
        _, calls, keep, tg = (kind.split(":") + ["", "", ""])[:4]
        return RuleBasedAgent(calls or "never", keep or None, tg == "1", seed=seed)
    if kind.startswith(NETWORK_PREFIXES):
        ok, why = network_status(kind)
        if not ok:
            raise ValueError(f"{kind}: {why}")
        try:  # a truncated or foreign file can fail in many ways (pickle, KeyError, ...)
            return registry.make(kind, seed)
        except Exception as e:
            raise ValueError(f"{kind}: could not load ({type(e).__name__}: {e})") from None
    try:
        return registry.make(kind, seed)
    except KeyError:
        raise ValueError(f"unknown seat kind {kind!r}") from None
    except (RuntimeError, OSError, ImportError) as e:
        raise ValueError(f"{kind}: {e}") from None


def normalise_info(info: dict | None) -> dict | None:
    """A bot's ``last_info`` in one of the shapes the browser draws: the heuristic's
    reasoning (``candidates``), a network's value + policy (``kind: policy``), Mortal's
    Q-values (``kind: q``, top 3) or a search bot's playout values (``kind: search``)."""
    if not info:
        return None
    if "policy" in info:
        return {"kind": "policy", "value": info.get("value"),
                "top": [{"action": int(a), "name": action_name(int(a)), "p": p}
                        for a, p in info["policy"][:3]]}  # fmt: skip
    if "search" in info:  # tier 5 search bots: mean playout value per candidate
        return {"kind": "search", "unit": info.get("unit", ""), "n": info.get("n"),
                "top": [{"action": int(a), "name": action_name(int(a)), "value": v}
                        for a, v in info["search"][:4]]}  # fmt: skip
    if "q" in info:
        top = sorted(info["q"], key=lambda aq: -aq[1])[:3]
        return {"kind": "q",
                "top": [{"action": a, "name": action_name(a), "q": q} for a, q in top]}  # fmt: skip
    info = dict(info)
    info["candidates"] = [dict(c, name=action_name(c["action"]))
                          for c in info.get("candidates", [])]  # fmt: skip
    return info


# --- serialization of a state for the browser -------------------------------------------


def _hand_tiles(st: GameState, p: int) -> tuple[list[int], int]:
    """Closed hand as tile ids (red copy 0 where held), minus the drawn tile."""
    c = st.counts[p]
    aka = st.aka[p]
    drawn = st.drawn[p]
    ids = []
    for t in range(34):
        n = c[t]
        red = t in FIVES and aka >> (t // 9) & 1
        if drawn >= 0 and drawn >> 2 == t:
            n -= 1
            if drawn in RED_IDS:
                red = False
        ids.extend(t * 4 if red and i == 0 else t * 4 + 1 for i in range(n))
    if drawn >= 0:  # canonical id: copy 0 only for a red five
        drawn = drawn if (st.rules.aka and drawn in RED_IDS) else (drawn >> 2) * 4 + 1
    return ids, drawn


def _meld_tiles(m: tuple) -> list[int]:
    kind, t, _rel, red = m
    ids = [x * 4 + 1 for x in meld_types(kind, t)]
    if red:
        for i, x in enumerate(ids):
            if x >> 2 in FIVES:
                ids[i] = (x >> 2) * 4
                break
    return ids


def _discard(d: int) -> dict:
    t = d & 63
    return {
        "tile": t * 4 if d & F_RED else t * 4 + 1,
        "tsumogiri": bool(d & F_TSUMOGIRI),
        "riichi": bool(d & F_RIICHI),
        "called": bool(d & F_CALLED),
    }


def _action_info(a: int, st: GameState) -> dict:
    info = {"action": a, "name": action_name(a)}
    if a < 37:
        t = FIVES[a - DISCARD_AKA] if a >= DISCARD_AKA else a
        info["kind"] = "discard"
        info["tile"] = t * 4 if a >= DISCARD_AKA else t * 4 + 1
    elif a in (CHI_LOW, CHI_MID, CHI_HIGH):
        x, y = chi_types(st.window_tile, a)
        info["kind"] = "chi"
        info["tiles"] = [x * 4 + 1, y * 4 + 1]
    elif SELF_KAN <= a < SELF_KAN + 34:
        info["kind"] = "kan"
        info["tiles"] = [(a - SELF_KAN) * 4 + 1]
    else:
        info["kind"] = info["name"].split()[0]
    return info


def state_view(st: GameState, viewer: int, reveal: bool) -> dict:
    seats = []
    for p in range(4):
        show = reveal or p == viewer or st.phase == ROUND_END
        hand, drawn = _hand_tiles(st, p)
        seats.append({
            "wind": WIND_NAMES[(p - st.dealer) % 4],
            "score": st.scores[p],
            "riichi": st.riichi[p],
            "hand": hand if show else None,
            "drawn": (drawn if show else (-2 if drawn >= 0 else -1)),
            "hand_size": sum(st.counts[p]),
            "melds": [{"tiles": _meld_tiles(m), "kind": m[0], "from": m[2]} for m in st.melds[p]],
            "discards": [_discard(d) for d in st.discards[p]],
        })  # fmt: skip
    view = {
        "round": f"{WIND_NAMES[st.round_wind]}{st.dealer + 1}",
        "honba": st.honba,
        "sticks": st.sticks,
        "tiles_left": st.tiles_left,
        "dora": st.dora_indicators,
        "turn": st.turn,
        "phase": st.phase,
        "call_tile": (st.window_tile * 4 + (0 if st.window_red else 1)) if st.phase == CALL else -1,
        "call_from": st.last_discarder if st.phase == CALL else -1,
        "seats": seats,
    }
    if reveal:
        w = st.wall
        view["wall"] = {
            "next": w[st.live_pos : min(st.live_pos + 12, st.live_end)],
            "rinshan": [w[i] for i in RINSHAN[st.kans :]],
            "dora": [w[i] for i in DORA_INDICATORS],
            "ura": [w[i] for i in URA_INDICATORS],
            "dead_start": DEAD_START,
        }
    return view


# --- session ---------------------------------------------------------------------------


class Session:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.odds_lock = threading.Lock()
        self.table: Table | None = None
        self.kinds: list[str] = []
        self.reveal = False
        self.round_end: dict | None = None
        self.last: list[dict | None] = [None] * 4
        self.replay: dict | None = None
        self.round_start = 0  # index in the log where the current round began
        self._odds_cache: dict = {}
        # rooms (#149): guest seats are kind "guest"; who sits there, seats handed to a bot,
        # humans done reading the round result, and the host's "show odds to everyone"
        self.guests: dict[int, str] = {}
        self.benched: set[int] = set()
        self.ready: set[int] = set()
        self.odds_all = False
        from .review import Reviewer

        self.reviewer = Reviewer()
        self.new({})

    def new(self, cfg: dict) -> None:
        seed = int(cfg.get("seed", 0))
        kinds = cfg.get("seats") or ["human", "heuristic", "heuristic", "heuristic"]
        rules = rules_from_dict(cfg["rules"]) if cfg.get("rules") else DEFAULT_RULES
        wall = None
        sc = cfg.get("scenario")
        if sc:
            wall = make_wall(sc.get("hands") or [], sc.get("draws", ""), sc.get("dora", ""), seed)
        agents = [make_agent(k, seed + i) for i, k in enumerate(kinds)]
        self.table = Table(agents, rules, seed, first_wall=wall)
        self.kinds = list(kinds)
        self.reveal = bool(cfg.get("reveal", self.reveal))
        self.guests = {p: n for p, n in self.guests.items() if kinds[p] == "guest"}
        self.benched &= set(self.guests)
        self.ready = set()
        self.round_end = None
        self.last = [None] * 4
        self.replay = None
        self.round_start = 0

    # -- helpers

    @property
    def game(self):
        return self.table.game

    def humans(self) -> list[int]:
        """Seats a person plays: the host's ``human`` seats and occupied, unbenched guest
        seats (#149)."""
        seated = set(self.guests) - self.benched
        return [p for p, k in enumerate(self.kinds) if k == "human" or k == "guest" and p in seated]

    def local_humans(self) -> list[int]:
        """The seats played on this page (not by room guests)."""
        return [p for p, k in enumerate(self.kinds) if k == "human"]

    def viewer(self) -> int:
        h = self.local_humans()
        return h[0] if h else 0

    def shared(self) -> bool:
        """A human seated with other humans: a room with a guest in it (#149)."""
        return any(self.kinds[p] == "guest" for p in self.humans())

    def odds_visible(self, viewer: int | None) -> bool:
        """Win odds and wall favour use every hand: alone at a table they are always shown
        (a playground), at a shared table only with reveal or "show odds to everyone".
        ``viewer`` None is the host: a host without a seat is a spectator and sees all."""
        if self.replay is not None or not self.shared() or self.reveal or self.odds_all:
            return True
        return viewer is None and not self.local_humans()

    # -- rooms (#149)

    def seat_guest(self, p: int, name: str | None) -> None:
        """Put a guest (``name``) in guest seat ``p``, or empty it (``None``)."""
        if not 0 <= p < 4 or self.kinds[p] != "guest":
            raise ValueError("not a guest seat")
        if name is None:
            self.guests.pop(p, None)
            self.benched.discard(p)
        else:
            self.guests[p] = str(name)[:24] or "Guest"
        self._check_ready()

    def bench(self, p: int, on: bool) -> None:
        """Hand an occupied guest seat to the heuristic bot (``on``) or give it back."""
        if p not in self.guests:
            raise ValueError("nobody sits there")
        if on:
            self.benched.add(p)
        else:
            self.benched.discard(p)
        self._check_ready()

    def continue_round(self, seats: list[int] | None = None) -> None:
        """A human is done reading the round result. The next round starts once every
        seated human is; ``seats`` None (a host without a seat) starts it at once."""
        if not self.round_end:
            return
        if seats is None:
            self.ready = set(self.humans())
        else:
            self.ready.update(seats)
        self._check_ready()

    def _check_ready(self) -> None:
        if self.round_end and set(self.humans()) <= self.ready:
            self.round_end = None
            self.ready = set()

    def guest_view(self, p: int) -> dict:
        """What guest ``p`` sees: their own hand, choices and name as "You"; no seed (seed +
        actions rebuild the wall), and odds and wall favour only when they are shown."""
        if p not in self.guests:
            raise ValueError("nobody sits there")
        if self.replay is not None:
            return {"mode": "wait", "guest": True, "text": "The host is watching a replay."}
        v = self.view(p, guest=True)
        v["guest"] = True
        return v

    def guest_act(self, p: int, a: int) -> None:
        if self.kinds[p] != "guest" or p not in self.humans():
            raise ValueError("illegal action")
        self.act(p, a, guest=True)

    def _apply(self, p: int, a: int) -> None:
        g = self.game
        st = g.state
        in_call = st.phase == CALL
        pre = st.clone()
        n = len(g.history)
        self.table.apply(p, a, in_call)
        if not in_call or a != 80:
            self.last[p] = {"action": a, "name": action_name(a)}
        if len(g.history) != n:  # the round ended; show its final state until "continue"
            self.round_start = len(self.table.log.actions)
            pre.step(p, a, validate=False)
            r = pre.result
            self.round_end = {
                "round": n,  # the finished hand's round (move review marks), not the next one
                "state": state_view(pre, self.viewer(), True),
                "result": {
                    "kind": r.kind,
                    "winners": list(r.winners),
                    "loser": r.loser,
                    "deltas": list(r.deltas),
                    "hands": [dict(h) for h in r.hands],
                    "tenpai": list(r.tenpai),
                    "win_tile": r.win_tile * 4 + 1 if r.win_tile >= 0 else -1,
                    "ura": pre.ura_indicators if r.kind in ("tsumo", "ron") else [],
                },
            }

    def step_bot(self) -> bool:
        """Apply one pending bot decision. Returns True if something happened."""
        g = self.game
        if g.over or self.round_end:
            return False
        humans = self.humans()
        for p in g.to_act():
            if p in humans:
                continue
            mask = g.legal_actions(p)
            agent = self.table.agents[p]
            if mask & (mask - 1):
                a = agent.act(self.table.obs[p], mask)
                info = normalise_info(agent.last_info)
                agent.last_info = None
            else:
                a = mask.bit_length() - 1
                info = None
            self._apply(p, a)
            if self.last[p] is not None:
                self.last[p]["info"] = info
            return True
        return False

    def act(self, p: int, a: int, guest: bool = False) -> None:
        g = self.game
        mine = p in self.humans() and (guest or self.kinds[p] == "human")
        if self.round_end or not mine or not g.legal_actions(p) >> a & 1:
            raise ValueError("illegal action")
        self._apply(p, a)

    def view(self, viewer: int | None = None, guest: bool = False) -> dict:
        """The GUI's view for ``viewer`` (a seat; ``None``: the first human, as before).

        ``guest``: the view sent to a room guest in that seat (:meth:`guest_view`)."""
        g = self.game
        st = g.state
        if self.replay is not None:
            return self._replay_view()
        host = viewer is None
        if host:
            viewer = self.viewer()
        humans = self.humans()
        mine = [viewer] if guest else self.local_humans()
        waiting = [p for p in g.to_act() if p in humans and p in mine]
        names = [a.name for a in self.table.agents]
        kinds = list(self.kinds)
        for p, k in enumerate(kinds):
            if k == "guest" and p not in self.guests:
                names[p] = "Open seat (bot playing)"
        for p, n in self.guests.items():
            names[p] = n + (" (bot playing)" if p in self.benched else "")
        if guest:  # the guest is "You"; the host's seats are people too
            for p, k in enumerate(kinds):
                if k == "human":
                    kinds[p], names[p] = "guest", "Host"
            kinds[viewer] = "human"
        last = self.last
        if not self.odds_visible(None if host else viewer):  # a bot's reasoning reads its hand
            last = [x and {k: x[k] for k in x if k != "info"} for x in last]
        v = {
            "mode": "play",
            "round": len(g.history),  # the round on the board (move review marks)
            "kinds": kinds,
            "names": names,
            "viewer": viewer,
            "reveal": self.reveal,
            "over": g.over,
            "state": state_view(st, viewer, self.reveal),
            "round_end": self.round_end,
            "waiting": waiting,
            # discard hints (#119): own hand + public tiles only, for humans about to discard
            "hints": {
                str(p): discard_hints(st, p)
                for p in waiting
                if st.phase != CALL and not self.round_end
            },
            "legal": {
                str(p): [_action_info(a, st) for a in mask_to_list(g.legal_actions(p))]
                for p in waiting
            },
            "bots_pending": any(p not in humans for p in g.to_act()),
            "others_waiting": [p for p in g.to_act() if p in humans and p not in mine],
            "continue_waiting": sorted(set(humans) - self.ready) if self.round_end else [],
            "last": last,
            "history": [
                {
                    "round": f"{WIND_NAMES[w]}{k + 1}",
                    "honba": h,
                    "kind": r.kind,
                    "winners": list(r.winners),
                    "deltas": list(r.deltas),
                }
                for w, k, h, r in g.history
            ],  # fmt: skip
            "seed": self.table.log.seed,
            "n_actions": len(self.table.log.actions),
        }
        # wall favour is shown at all times, hidden hands or not (this is a playground),
        # except to humans sharing a table (#149)
        if self.odds_visible(None if host else viewer):
            v["wall_stats"] = self._wall_stats(st)
        if self.guests or "guest" in self.kinds:
            v["room"] = {"guests": {str(p): n for p, n in self.guests.items()},
                         "benched": sorted(self.benched), "odds_all": self.odds_all}  # fmt: skip
        if guest:
            v.pop("seed")
        if g.over:
            v["final"] = {"scores": g.scores, "ranking": g.ranking, "points": g.final_points}
        return v

    def _wall_stats(self, st: GameState) -> list[dict]:
        key = (id(st.wall), st.dealer)
        if getattr(self, "_ws_key", None) != key:
            from ..wall_analysis import analyze_wall

            self._ws_key = key
            self._ws = analyze_wall(st.wall, True, st.dealer)
        return self._ws

    # -- win odds

    def odds_position(self, viewer: int | None = None) -> tuple | None:
        """(position, visible) for the odds indicator, or None when there is nothing to show.

        Odds use every hand; they are shown at all times, also to a human playing with the
        other hands hidden (the GUI is a playground, not serious play), except at a table
        shared with room guests (:meth:`odds_visible`; ``viewer`` None is the host)."""
        from .. import odds

        if not odds.available() or not self.odds_visible(viewer):
            return None
        if self.replay is not None:
            gl = self.replay["log"]
            idx = self.replay["index"]
            g = gl.new_game()
            start = 0
            for i, x in enumerate(gl.actions[:idx]):
                if g.step(x >> 7, x & 127) is not None:
                    start = i + 1
            if g.over:
                return None
            return odds.position(g, gl.actions[start:idx]), True
        g = self.game
        if g.over:
            return None
        return odds.position(g, self.table.log.actions[self.round_start :]), True

    def odds_view(self, pos: dict, visible: bool) -> dict:
        """Live odds (hands known, wall unknown) and wall favour (real wall, noisy play)."""
        from .. import odds

        if not visible:
            return {"available": True, "hidden": True}
        threads = max(1, min(8, (os.cpu_count() or 2) // 2))
        wall_key = ("wall", pos["round_wind"], pos["dealer"], pos["honba"], tuple(pos["wall"]))
        live_key = ("live", wall_key[1:], len(pos["actions"]))
        cache = self._odds_cache
        if live_key not in cache:
            cache[live_key] = odds.compute(pos, n=192, seed=len(pos["actions"]),
                                           threads=threads)  # fmt: skip
        if wall_key not in cache:
            start = dict(pos, actions=[])
            cache[wall_key] = odds.compute(start, n=256, reshuffle=False, eps=0.1,
                                           full_game=False, threads=threads)  # fmt: skip
        if len(cache) > 64:
            for k in list(cache)[:-8]:
                del cache[k]
        live, wall = cache[live_key], cache[wall_key]
        return {"available": True, "hidden": False, "n": live["n"],
                "first": live["first"], "win": live["win"], "draw": live["draw"],
                "deal_in": live["deal_in"], "avg_rank": live["avg_rank"],
                "wall": {"win": wall["win"], "draw": wall["draw"], "n": wall["n"]}}  # fmt: skip

    def review_target(self) -> tuple:
        """``(log snapshot, decisions up to, default seat)`` for the move review: a replay
        is reviewed whole, a game in play up to the last move made."""
        if self.replay is not None:
            gl = self.replay["log"]
            return gl, None, 0
        gl = self.table.log
        snap = GameLog(gl.seed, gl.rules, list(gl.actions), gl.first_wall, list(gl.agents),
                       gl.rounds, gl.source)  # fmt: skip
        return snap, None, self.viewer()

    # -- replay viewer

    def load_replay(self, log: dict | list) -> None:
        """A playground log, a tenhou.net/6 record, mjai (an event list, or
        ``{"mjai": "<JSON lines>"}``), Tenhou mjlog XML (``{"mjlog": "<xml>"}``), or
        ``{"text": "<a game link or ID>"}`` (fetched, #129), or a Mahjong Soul file saved by the
        userscript (``{"format": "majsoul-raw", ...}``)."""
        from ..importers import import_mjlog

        ref = ""
        if isinstance(log, dict) and isinstance(log.get("text"), str):
            from ..importers.fetch import parse_ref
            from .analyze import _fetch

            got = parse_ref(log["text"])
            if got is None:
                raise ValueError("not a Tenhou, Riichi City or Mahjong Soul link or ID")
            fmt, text = _fetch(got)
            ref = got.id
            log = {"mjlog": text} if fmt == "mjlog" else json.loads(text)
        if isinstance(log, dict) and log.get("format") == "majsoul-raw":
            from ..importers import import_majsoul

            self.replay = {"log": import_majsoul(log).log, "index": 0}
            return
        if isinstance(log, dict) and isinstance(log.get("mjlog"), str):
            self.replay = {"log": import_mjlog(log["mjlog"], ref=ref).log, "index": 0}
            return
        if isinstance(log, dict) and isinstance(log.get("mjai"), str):
            log = [json.loads(x) for x in log["mjai"].splitlines() if x.strip()]
        if isinstance(log, list):
            if not log or not all(isinstance(e, dict) for e in log):
                raise ValueError("not an mjai log (expected a list of events)")
            from ..importers.mjai import import_mjai

            gl = import_mjai(log).log
        elif isinstance(log, dict) and isinstance(log.get("log"), list):  # tenhou.net/6
            from ..importers import import_tenhou6

            gl = import_tenhou6(log).log
        else:
            gl = GameLog.from_dict(log)
        self.replay = {"log": gl, "index": 0}

    def seek(self, index: int) -> None:
        gl = self.replay["log"]
        self.replay["index"] = max(0, min(index, len(gl.actions)))

    def _replay_view(self) -> dict:
        gl = self.replay["log"]
        idx = self.replay["index"]
        g = gl.new_game()
        last = None
        result = None
        for x in gl.actions[:idx]:
            st = g.state.clone()
            p, a = x >> 7, x & 127
            r = g.step(p, a)
            last = {"seat": p, "name": action_name(a)}
            if r is not None:
                st.step(p, a, validate=False)
                result = {"round": len(g.history) - 1, "kind": r.kind,
                          "winners": list(r.winners), "loser": r.loser,
                          "deltas": list(r.deltas), "hands": [dict(h) for h in r.hands],
                          "tenpai": list(r.tenpai), "state": state_view(st, 0, True)}  # fmt: skip
            else:
                result = None
        return {
            "mode": "replay",
            "round": len(g.history),
            "index": idx,
            "length": len(gl.actions),
            "agents": gl.agents,
            "last_action": last,
            "state": state_view(g.state, 0, True),
            "wall_stats": self._wall_stats(g.state),
            "round_end": result,
            "seed": gl.seed,
        }


# --- HTTP ------------------------------------------------------------------------------

SESSION: Session | None = None
STORE: ResultsStore | None = None
EXTRA_BOTS: list[str] = []


TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
         ".svg": "image/svg+xml", ".md": "text/plain"}  # fmt: skip


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # local server: always revalidate, so a reload picks up an updated GUI (#121)
        self.send_header("Cache-Control", "no-store" if ctype == "application/json" else "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path.startswith("/api/"):
            status, obj = dispatch(SESSION, STORE, "GET", url.path, parse_qs(url.query),
                                   extra_bots=EXTRA_BOTS)  # fmt: skip
            self._json(obj, status)
            return
        path = url.path
        if path == "/":
            path = "/index.html"
        f = (STATIC / path.lstrip("/")).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            self._send(404, b"not found", "text/plain")
            return
        self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "invalid JSON"}, HTTPStatus.BAD_REQUEST)
            return
        url = urlsplit(self.path)
        status, obj = dispatch(SESSION, STORE, "POST", url.path, parse_qs(url.query), body)
        self._json(obj, status)


def serve(port: int = 8765, open_browser: bool = True, host: str = "127.0.0.1",
          eloworld: str = "eloworld/full", extra_bots: list[str] | None = None):  # fmt: skip
    global SESSION, STORE, EXTRA_BOTS
    SESSION = Session()
    STORE = ResultsStore(eloworld)
    EXTRA_BOTS = list(extra_bots or [])
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{httpd.server_address[1]}/"
    print(f"Mahjong playground GUI at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.3, webbrowser.open, (url,)).start()
    return httpd


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Local web GUI for play-testing")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument(
        "--eloworld",
        default="eloworld/full",
        help="Elo World results folder (with games.jsonl) for the Results tab",
    )
    ap.add_argument(
        "--bot",
        action="append",
        default=[],
        metavar="NAME",
        help="extra seat, e.g. ckpt:runs/bc1/best.pt or mortal:/path/model.pth",
    )
    args = ap.parse_args(argv)
    httpd = serve(args.port, not args.no_browser, args.host, args.eloworld, args.bot)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print()
