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
from .hints import discard_hints
from .results import MODES, ResultsStore
from .seats import NETWORK_PREFIXES, network_status, seat_catalog

STATIC = Path(__file__).parent / "static"
RED_IDS = (16, 52, 88)


class HumanAgent(Agent):
    """Placeholder: humans act through the HTTP API."""

    name = "human"

    def act(self, obs, mask):  # pragma: no cover - never called
        raise RuntimeError("human seats act via /api/act")


def make_agent(kind: str, seed: int) -> Agent:
    """A seat: ``human``, the explaining heuristic, any registry bot, ``ckpt:`` or
    ``mortal:`` networks (and the legacy ``rule:`` presets)."""
    if kind == "human":
        return HumanAgent()
    if kind == "heuristic":
        return HeuristicAgent(explain=True)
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
    reasoning (``candidates``), a network's value + policy (``kind: policy``) or Mortal's
    Q-values (``kind: q``, top 3)."""
    if not info:
        return None
    if "policy" in info:
        return {"kind": "policy", "value": info.get("value"),
                "top": [{"action": int(a), "name": action_name(int(a)), "p": p}
                        for a, p in info["policy"][:3]]}  # fmt: skip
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
        self.round_end = None
        self.last = [None] * 4
        self.replay = None
        self.round_start = 0

    # -- helpers

    @property
    def game(self):
        return self.table.game

    def humans(self) -> list[int]:
        return [p for p, k in enumerate(self.kinds) if k == "human"]

    def viewer(self) -> int:
        h = self.humans()
        return h[0] if h else 0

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

    def act(self, p: int, a: int) -> None:
        g = self.game
        if self.round_end or p not in self.humans() or not g.legal_actions(p) >> a & 1:
            raise ValueError("illegal action")
        self._apply(p, a)

    def view(self) -> dict:
        g = self.game
        st = g.state
        if self.replay is not None:
            return self._replay_view()
        humans = self.humans()
        waiting = [p for p in g.to_act() if p in humans]
        v = {
            "mode": "play",
            "kinds": self.kinds,
            "names": [a.name for a in self.table.agents],
            "viewer": self.viewer(),
            "reveal": self.reveal,
            "over": g.over,
            "state": state_view(st, self.viewer(), self.reveal),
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
            "last": self.last,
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
        # wall favour is shown at all times, hidden hands or not: this is a playground
        v["wall_stats"] = self._wall_stats(st)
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

    def odds_position(self) -> tuple | None:
        """(position, visible) for the odds indicator, or None when there is nothing to show.

        Odds use every hand; they are shown at all times, also to a human playing with the
        other hands hidden (the GUI is a playground, not serious play)."""
        from .. import odds

        if not odds.available():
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

    # -- replay viewer

    def load_replay(self, log: dict | list) -> None:
        """A playground log, a tenhou.net/6 record, or mjai (an event list, or
        ``{"mjai": "<JSON lines>"}``)."""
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
                result = {"kind": r.kind, "winners": list(r.winners), "loser": r.loser,
                          "deltas": list(r.deltas), "hands": [dict(h) for h in r.hands],
                          "tenpai": list(r.tenpai), "state": state_view(st, 0, True)}  # fmt: skip
            else:
                result = None
        return {
            "mode": "replay",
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


LOG_FORMATS = ("playground", "tenhou6", "mjai")


def export_log_as(log: GameLog, fmt: str):
    """The game log as playground JSON, a tenhou.net/6 record or an mjai event list."""
    if fmt == "tenhou6":
        from ..exporters import export_tenhou6

        return export_tenhou6(log)
    if fmt == "mjai":
        from ..mjai import export_log

        return export_log(log)
    return log.to_dict()


def bots_view() -> dict:
    return {"bots": seat_catalog(EXTRA_BOTS, STORE.ratings() if STORE else {})}


def eloworld_view(query: dict) -> dict:
    if STORE is None or not STORE.available():
        return {"available": False, "dir": STORE.path if STORE else None}
    mode = (query.get("mode") or ["global"])[0]
    names = [b for b in (query.get("bots") or [""])[0].split(",") if b]
    v = STORE.view(names or STORE.bots(), mode)
    v["available"] = True
    v["modes"] = list(MODES)
    return v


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
        path = self.path.split("?")[0]
        s = SESSION
        if path == "/api/state":
            with s.lock:
                self._json(s.view())
            return
        if path == "/api/odds":
            with s.lock:
                got = s.odds_position()
            if got is None:
                self._json({"available": False})
                return
            with s.odds_lock:  # computed outside the session lock: bots keep playing
                self._json(s.odds_view(*got))
            return
        if path == "/api/bots":
            self._json(bots_view())
            return
        if path == "/api/eloworld":
            try:
                self._json(eloworld_view(parse_qs(urlsplit(self.path).query)))
            except ValueError as e:
                self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            return
        if path == "/api/log":
            fmt = (parse_qs(urlsplit(self.path).query).get("format") or ["playground"])[0]
            if fmt not in LOG_FORMATS:
                self._json({"error": f"format must be one of {LOG_FORMATS}"},
                           HTTPStatus.BAD_REQUEST)  # fmt: skip
                return
            with s.lock:
                self._json(export_log_as(s.table.log, fmt))
            return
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
        s = SESSION
        path = self.path
        if path == "/api/analyze":  # no session state: runs outside the lock (#132)
            from .analyze import analyze

            try:
                self._json(analyze(str(body.get("text") or ""), body.get("opts") or {}))
            except (ValueError, TypeError) as e:
                self._json({"error": str(e) or type(e).__name__}, HTTPStatus.BAD_REQUEST)
            return
        try:
            with s.lock:
                if path == "/api/new":
                    s.new(body)
                elif path == "/api/act":
                    s.act(int(body["seat"]), int(body["action"]))
                elif path == "/api/step":
                    s.step_bot()
                elif path == "/api/continue":
                    s.round_end = None
                elif path == "/api/reveal":
                    s.reveal = bool(body.get("reveal"))
                elif path == "/api/replay/load":
                    s.load_replay(body)
                elif path == "/api/replay/seek":
                    s.seek(int(body["index"]))
                elif path == "/api/replay/close":
                    s.replay = None
                else:
                    self._json({"error": "unknown endpoint"}, HTTPStatus.NOT_FOUND)
                    return
                self._json(s.view())
        except (ValueError, KeyError, TypeError) as e:
            self._json({"error": str(e) or type(e).__name__}, HTTPStatus.BAD_REQUEST)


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
