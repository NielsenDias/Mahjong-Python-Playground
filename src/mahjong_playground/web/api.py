"""The GUI's API as a plain function (#129).

``dispatch`` answers every ``/api/*`` request of the GUI. The local HTTP server
(``server.Handler``) calls it, and so does the website, where Python runs in a browser
worker and there is no HTTP server at all. Static files stay with the HTTP server.
"""

from __future__ import annotations

from http import HTTPStatus

from .results import MODES
from .seats import seat_catalog

LOG_FORMATS = ("playground", "tenhou6", "mjai")


def export_log_as(log, fmt: str):
    """The game log as playground JSON, a tenhou.net/6 record or an mjai event list."""
    if fmt == "tenhou6":
        from ..exporters import export_tenhou6

        return export_tenhou6(log)
    if fmt == "mjai":
        from ..mjai import export_log

        return export_log(log)
    return log.to_dict()


def bots_view(store, extra_bots=()) -> dict:
    return {"bots": seat_catalog(list(extra_bots), store.ratings() if store else {})}


def eloworld_view(store, query: dict) -> dict:
    if store is None or not store.available():
        return {"available": False, "dir": store.path if store else None}
    mode = (query.get("mode") or ["global"])[0]
    names = [b for b in (query.get("bots") or [""])[0].split(",") if b]
    v = store.view(names or store.bots(), mode)
    v["available"] = True
    v["modes"] = list(MODES)
    return v


def _bad(e: Exception) -> tuple[int, dict]:
    return HTTPStatus.BAD_REQUEST, {"error": str(e) or type(e).__name__}


def _get(s, store, path: str, query: dict, extra_bots) -> tuple[int, object]:
    if path == "/api/state":
        with s.lock:
            return 200, s.view()
    if path == "/api/odds":
        with s.lock:
            got = s.odds_position()
        if got is None:
            return 200, {"available": False}
        with s.odds_lock:  # computed outside the session lock: bots keep playing
            return 200, s.odds_view(*got)
    if path == "/api/odds_position":  # the website splits odds over its workers (#129)
        from .odds_job import position_json

        with s.lock:
            got = s.odds_position()
        if got is None:
            return 200, {"available": False}
        pos = position_json(got[0])
        key = [pos["round_wind"], pos["dealer"], pos["honba"], len(pos["actions"]),
               hash(tuple(pos["wall"]))]  # fmt: skip
        return 200, {"available": True, "key": key, "pos": pos}
    if path in ("/api/review", "/api/review_jobs"):  # move review
        from .review import review_jobs

        with s.lock:
            gl, upto, seat = s.review_target()
        q = (query.get("seat") or [""])[0]
        if q:
            try:
                seat = int(q)
            except ValueError:
                seat = -1
            if not 0 <= seat < 4:
                return HTTPStatus.BAD_REQUEST, {"error": "seat must be 0-3"}
        if path == "/api/review":
            return 200, s.reviewer.request(gl, seat, upto)
        return 200, review_jobs(gl, seat, upto)
    if path == "/api/bots":
        return 200, bots_view(store, extra_bots)
    if path == "/api/eloworld":
        try:
            return 200, eloworld_view(store, query)
        except ValueError as e:
            return _bad(e)
    if path == "/api/log":
        fmt = (query.get("format") or ["playground"])[0]
        if fmt not in LOG_FORMATS:
            return HTTPStatus.BAD_REQUEST, {"error": f"format must be one of {LOG_FORMATS}"}
        with s.lock:
            return 200, export_log_as(s.table.log, fmt)
    return HTTPStatus.NOT_FOUND, {"error": "unknown endpoint"}


def _post(s, path: str, body: dict) -> tuple[int, object]:
    if path == "/api/analyze":  # no session state: runs outside the lock (#132)
        from .analyze import analyze

        try:
            return 200, analyze(str(body.get("text") or ""), body.get("opts") or {})
        except (ValueError, TypeError) as e:
            return _bad(e)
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
                return HTTPStatus.NOT_FOUND, {"error": "unknown endpoint"}
            return 200, s.view()
    except (ValueError, KeyError, TypeError) as e:
        return _bad(e)


def dispatch(session, store, method: str, path: str, query: dict | None = None,
             body: dict | None = None, extra_bots=()) -> tuple[int, object]:  # fmt: skip
    """Answer one GUI request: ``(HTTP status, JSON-able body)``.

    ``query`` is ``parse_qs`` output; ``body`` the decoded JSON body of a POST."""
    if method == "GET":
        return _get(session, store, path, query or {}, extra_bots)
    return _post(session, path, body if body is not None else {})
