"""Game links and IDs: recognise them and fetch the record (#129). No network here."""

import json
import urllib.error
from pathlib import Path

import pytest

from mahjong_playground.importers import ImportError_
from mahjong_playground.importers.fetch import MAJSOUL_HELP, GameRef, fetch_record, parse_ref

TENHOU = "2026122000gm-00a9-0000-40448f13"
XML = (Path(__file__).parent / "data" / "mjlog" / f"{TENHOU}.xml").read_bytes()
MS = "240917-b1185045-5828-4dc1-92ae-b7389efc18eb"


@pytest.mark.parametrize(("text", "want"), [
    (f"https://tenhou.net/0/?log={TENHOU}&tw=2", GameRef("tenhou", TENHOU)),
    (f"  {TENHOU}\n", GameRef("tenhou", TENHOU)),
    (f"https://tenhou.net/6/?log={TENHOU}#foo", GameRef("tenhou", TENHOU)),
    ("d1qevh46mcid4gc9cop0@1", GameRef("riichicity", "d1qevh46mcid4gc9cop0")),
    ("d1qevh46mcid4gc9cop0", GameRef("riichicity", "d1qevh46mcid4gc9cop0")),
    (f"https://mahjongsoul.game.yo-star.com/?paipu={MS}_a829350868", GameRef("majsoul", MS)),
    (f"{MS}_a829350868", GameRef("majsoul", MS)),
    (MS, GameRef("majsoul", MS)),
    ('{"log": []}', None),
    (json.dumps({"ref": TENHOU, "log": []}), None),  # a pasted record is not a link
    (XML.decode(), None),
    ("[1,2,3]", None),
    ("1m2m3m4p", None),
    ("", None),
])  # fmt: skip
def test_parse_ref(text, want):
    assert parse_ref(text) == want


def test_fetch_tenhou_uses_log_url():
    seen = []

    def get(url, data):
        seen.append((url, data))
        return XML

    assert fetch_record(GameRef("tenhou", TENHOU), get) == ("mjlog", XML.decode())
    assert seen == [(f"https://tenhou.net/0/log/?{TENHOU}", None)]


def test_fetch_riichicity_posts_log_id():
    seen = []
    body = json.dumps({"log": [], "name": ["a", "b", "c", "d"]}).encode()

    def get(url, data):
        seen.append((url, data))
        return body

    got = fetch_record(GameRef("riichicity", "d1qevh46mcid4gc9cop0"), get)
    assert got == ("tenhou6", body.decode())
    assert seen == [("https://rc.honk.li/api/log", b"log_id=d1qevh46mcid4gc9cop0")]


def test_fetch_errors_name_the_site():
    def offline(url, data):
        raise urllib.error.URLError("no route to host")

    with pytest.raises(ImportError_, match=r"tenhou\.net"):
        fetch_record(GameRef("tenhou", TENHOU), offline)

    def citylogs_error(url, data):
        return b'{"errors":{"log_id":["should be 20 character(s)"]}}'

    with pytest.raises(ImportError_, match="CityLogs.*20 character"):
        fetch_record(GameRef("riichicity", "d1qevh46mcid4gc9cop0"), citylogs_error)

    def not_found(url, data):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    with pytest.raises(ImportError_, match=r"CityLogs.*404"):
        fetch_record(GameRef("riichicity", "d1qevh46mcid4gc9cop0"), not_found)

    def html_page(url, data):
        return b"<html>no such log</html>"

    with pytest.raises(ImportError_, match=r"tenhou\.net"):
        fetch_record(GameRef("tenhou", TENHOU), html_page)


def test_majsoul_explains_the_userscript():
    with pytest.raises(ImportError_) as e:
        fetch_record(GameRef("majsoul", MS), lambda u, d: pytest.fail("no network for majsoul"))
    assert str(e.value) == MAJSOUL_HELP and "userscript" in MAJSOUL_HELP


@pytest.mark.parametrize("text", [
    "https://mahjongsoul.game.yo-star.com/?paipu=jijpnt-q3r346x6-y108-64fk-hbbn-lnptsjjosvsr_a925966350",
    f"https://mahjongsoul.game.yo-star.com/?paipu={MS}_a829350868_2",
    f"https://game.maj-soul.com/1/?paipu={MS}",
])  # fmt: skip
def test_any_mahjong_soul_link_is_mahjong_soul(text):
    # obfuscated (hidden-name) links and seat suffixes still get the userscript help
    ref = parse_ref(text)
    assert ref is not None and ref.client == "majsoul"


def test_odd_network_and_citylogs_answers_name_the_site():
    import http.client

    def cut(url, data):
        raise http.client.IncompleteRead(b"<mjlog")

    with pytest.raises(ImportError_, match=r"tenhou\.net"):
        fetch_record(GameRef("tenhou", TENHOU), cut)
    city = GameRef("riichicity", "d1qevh46mcid4gc9cop0")
    for body in (b'{"errors": ["bad id"]}', b'{"errors": {"log_id": "too short"}}',
                 b'{"hello": 1}', b"[1, 2]"):  # fmt: skip
        with pytest.raises(ImportError_, match="CityLogs") as e:
            fetch_record(city, lambda u, d, b=body: b)
        assert "s, h, o" not in str(e.value)
