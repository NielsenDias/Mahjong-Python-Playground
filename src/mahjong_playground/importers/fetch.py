"""Game links and IDs from Tenhou, Riichi City and Mahjong Soul (#129).

``parse_ref`` recognises a pasted link or bare ID; ``fetch_record`` downloads the game:

- Tenhou: ``https://tenhou.net/0/log/?<id>`` (mjlog XML, no login);
- Riichi City: CityLogs (``https://rc.honk.li/api/log``, form field ``log_id``), which
  answers with a tenhou.net/6 record (no login);
- Mahjong Soul: replays are only served to a logged-in game client, so there is no
  fetch; the user saves the record with the Playground's userscript
  (``web/static/majsoul-capture.user.js``).

Only the game ID is sent, to the game's own site or to CityLogs.
"""

from __future__ import annotations

import http.client
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import NamedTuple

from .tenhou6 import ImportError_

TENHOU_LOG = "https://tenhou.net/0/log/?{}"
CITYLOGS = "https://rc.honk.li/api/log"
MAJSOUL_HELP = (
    "Mahjong Soul only shows replays to a logged-in player, so the Playground can't fetch "
    "them. Install the Playground's Mahjong Soul userscript (see the Analyze tab), open the "
    "replay in Mahjong Soul while logged in, and drop the file it saves here."
)

CITYLOGS_GUIDE = (
    "The website can't reach CityLogs directly. Open https://rc.honk.li/, paste the Riichi "
    "City log ID, press Submit, then copy the whole result here (or download the app, which "
    "fetches it for you)."
)

_TENHOU = re.compile(r"\b(\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{8})\b")
_CITY = re.compile(r"([0-9a-v]{20})(?:@\d+)?")
_MAJSOUL = re.compile(r"(\d{6}-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
                      r"(?:_a\d+)?")  # fmt: skip


class GameRef(NamedTuple):
    client: str  # "tenhou" | "riichicity" | "majsoul"
    id: str


def parse_ref(text: str) -> GameRef | None:
    """A game link or bare ID, or ``None`` (pasted records and walls are not links)."""
    t = text.strip()
    if not t or t[0] in "{[<" or len(t) > 400:
        return None
    m = re.search(r"paipu=([^&#\s]+)", t)
    if m:  # any shape: hidden-name links carry an obfuscated id, some a seat suffix
        return GameRef("majsoul", urllib.parse.unquote(m.group(1)).split("_")[0])
    if ms := _MAJSOUL.fullmatch(t):
        return GameRef("majsoul", ms.group(1))
    if m := _TENHOU.search(t):
        return GameRef("tenhou", m.group(1))
    if m := _CITY.fullmatch(t):
        return GameRef("riichicity", m.group(1))
    return None


def _browser_get(url: str, timeout: float) -> bytes:
    """GET from inside a Pyodide web worker: synchronous XHR (allowed in workers, and so is
    a timeout there). Network failures and timeouts come back as ``OSError``."""
    import js  # Pyodide only

    xhr = js.XMLHttpRequest.new()
    xhr.open("GET", url, False)
    xhr.timeout = int(timeout * 1000)
    xhr.overrideMimeType("text/plain; charset=x-user-defined")  # raw bytes as text
    try:
        xhr.send()
    except Exception as e:  # pyodide.ffi.JsException: offline, CORS, timeout
        raise OSError(str(e) or "network error") from None
    if xhr.status != 200:
        raise urllib.error.HTTPError(url, int(xhr.status), str(xhr.statusText), {}, None)  # type: ignore[arg-type]
    return bytes(ord(c) & 0xFF for c in str(xhr.responseText))


def http_get(url: str, data: bytes | None = None, timeout: float = 20) -> bytes:
    """GET (or POST ``data`` as a form) with a generic User-Agent; in the browser (the
    website), a GET through the worker's XHR."""
    if sys.platform == "emscripten":
        return _browser_get(url, timeout)
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "mahjong-playground"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _get(get, site: str, url: str, data: bytes | None) -> str:
    try:
        return get(url, data).decode("utf-8")
    except urllib.error.HTTPError as e:
        raise ImportError_(f"could not get the game from {site}: HTTP {e.code}") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException, UnicodeDecodeError) as e:
        reason = getattr(e, "reason", None) or e
        raise ImportError_(f"could not get the game from {site}: {reason}") from None


Getter = Callable[[str, bytes | None], bytes]


def fetch_record(ref: GameRef, get: Getter = http_get) -> tuple[str, str]:
    """``(format, text)`` of the game: ``("mjlog", xml)`` or ``("tenhou6", json)``."""
    if ref.client == "majsoul":
        raise ImportError_(MAJSOUL_HELP)
    if ref.client == "tenhou":
        text = _get(get, "tenhou.net", TENHOU_LOG.format(ref.id), None)
        if "<mjloggm" not in text[:200]:
            raise ImportError_(f"could not get the game from tenhou.net: no game {ref.id}")
        return "mjlog", text
    if sys.platform == "emscripten":  # CityLogs sends no CORS header: guide instead
        raise ImportError_(CITYLOGS_GUIDE)
    data = urllib.parse.urlencode({"log_id": ref.id}).encode()
    text = _get(get, "CityLogs (rc.honk.li)", CITYLOGS, data)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        raise ImportError_("could not get the game from CityLogs: not a game record") from None
    if isinstance(obj, dict) and "errors" in obj:
        raise ImportError_(f"could not get the game from CityLogs: {_why(obj['errors'])}")
    if not (isinstance(obj, dict) and isinstance(obj.get("log"), list)):
        raise ImportError_("could not get the game from CityLogs: not a game record")
    return "tenhou6", text


def _why(errors) -> str:
    """CityLogs error bodies: ``{"field": ["message", ...]}``, tolerating other shapes."""
    if isinstance(errors, dict):
        return "; ".join(f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}"
                         for k, v in errors.items())  # fmt: skip
    if isinstance(errors, list):
        return "; ".join(map(str, errors))
    return str(errors)
