"""Ways to cheat, stall or upset the game, found by reading the server."""
import hmac
import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from .test_night import reload
from .test_rules import KEY, live, p  # noqa: F401  (fixtures)


def test_guessing_the_host_code_is_slowed_down(p):
    stranger, host = TestClient(p.m.app), TestClient(p.m.app)
    look = lambda c, code: c.get("/api/key", headers={"X-Key": code}).status_code
    assert look(host, "1225") == 200
    assert [look(stranger, f"{i:04d}") for i in range(12)] == [401] * 10 + [429] * 2
    assert look(stranger, "1225") == 429, "a lucky guess must look like any other"
    assert look(host, "1225") == 200, "a host who was already in notices nothing"
    p.t += 301
    assert look(stranger, "1225") == 200


def test_an_old_page_sending_the_same_wrong_code_locks_nobody_out(p):
    for _ in range(50):
        assert p.c.get("/api/host", headers={"X-Key": "9999"}).status_code == 401
        assert p.c.get("/api/host").status_code == 401  # a page nobody has typed a code into
    assert TestClient(p.m.app).get("/api/host", headers=KEY).status_code == 200


def test_names_with_real_accents_and_emoji_are_left_alone(p):
    for name in ("Zoë", "José", "\U0001f468\u200d\U0001f469\u200d\U0001f467 Smith", "\u2764\ufe0f", "D'Arcy", "\u738b\u82b3", "\u0645\u062d\u0645\u062f"):
        r = p.c.post("/api/join", json={"name": name, "me": True})
        assert r.status_code == 200 and p.m.S["players"][r.json()["pid"]]["name"] == name
    assert p.c.post("/api/join", json={"name": "Jose\u0301"}).status_code == 409, "the same name, typed another way"


def test_a_pile_of_accents_is_cut_short(p):
    p.join("Z" + "\u0335\u0321\u0322" * 30 + "o")
    assert len(p.host()["players"][0]["name"]) <= 4


@pytest.mark.parametrize("name", ["Ann\u200b", "An\u200dn", "An\ufe0fn", "Ann\x07", "\u202eAnn", "\u200b", "\u3164", "\u200d", "\ufe0f",
                                  "\U000e0100", "\u17b4", "\u180b", "\u2065", "\U0001d159", "\u0301"])
def test_a_name_must_look_different_and_be_visible(p, name):
    p.join("Ann")
    assert p.c.post("/api/join", json={"name": name}).status_code in (409, 422)


def test_nobody_can_rename_into_a_removed_players_seat(p):
    p.join("Ann", "Bob")
    p.open("trivia")
    p.answer("Ann", p.right())
    p.act("reveal", force=True)
    p.act("kick", n=1)
    p.c.post("/api/join", json={"name": "Ann", "was": p.pids["Bob"]})  # Bob taps "Fix my name"
    r = p.c.post("/api/join", json={"name": "Ann", "me": True})  # the real Ann comes back, from a phone that forgot her
    back = p.c.get("/api/state", params={"pid": r.json()["pid"]}).json()
    assert r.status_code == 200 and back["me"]["n"] == 1 and back["bank"] == p.state("Ann")["bank"] > 100, r.text


def test_a_host_cannot_rename_someone_into_a_removed_players_seat(p):
    p.join("Ann", "Bob")
    p.act("kick", n=1)
    r = p.c.post("/api/host/edit", json={"n": 2, "name": "ann"}, headers=KEY)
    assert r.status_code == 409 and "You removed ann earlier" in r.text


def test_the_wait_after_wrong_codes_ends_even_if_an_old_page_keeps_asking(p):
    for i in range(10):
        p.c.get("/api/host", headers={"X-Key": f"{i:04d}"})
    p.t += 200
    p.c.get("/api/host", headers={"X-Key": "0000"})
    p.t += 101
    assert TestClient(p.m.app).get("/api/host", headers=KEY).status_code == 200


def test_a_quick_restart_still_takes_the_answer_that_was_on_its_way(live, monkeypatch):
    live.join("Ann", "Bob")
    live.open("trivia")
    again = reload(live, monkeypatch, live.t + 3)
    assert again.answer("Ann", 0, after=1).status_code == 200


def test_a_restart_during_a_question_leaves_time_to_answer(live, monkeypatch):
    live.join("Ann", "Bob")
    live.open("trivia")
    again = reload(live, monkeypatch, live.t + 20)
    assert again.state("Ann")["phase"] == "open"


@pytest.mark.parametrize("damage", ["{}", "null", "[]"])
def test_a_wrong_shaped_save_file_falls_back_to_the_backup(p, tmp_path, damage):
    p.join("Ann")
    p.join("Bob")  # state.bak now holds Ann
    (tmp_path / "state.json").write_text(damage)
    m = importlib.reload(p.m)
    assert [x["name"] for x in m.S["players"].values()] == ["Ann"]


# ---- the host code: who is guessing

def look(c, code, **headers):
    return c.get("/api/key", headers={"X-Key": code, **headers}).status_code


def stranger(p):
    return TestClient(p.m.app)


def through_the_tunnel(p, monkeypatch):
    monkeypatch.setattr(p.m, "tunnel", lambda: "testclient")  # where TestClient's requests come from
    return lambda code, ip: look(stranger(p), code, **{"CF-Connecting-IP": ip})


def test_one_addresss_wrong_codes_do_not_lock_out_another(p, monkeypatch):
    via = through_the_tunnel(p, monkeypatch)
    assert [via(f"{i:04d}", "203.0.113.9") for i in range(11)] == [401] * 10 + [429]
    assert via("1225", "203.0.113.9") == 429
    assert via("1225", "198.51.100.7") == 200, "a host's new phone, somewhere else"


def test_only_the_tunnel_is_believed_about_where_a_request_came_from(p, monkeypatch):
    monkeypatch.setattr(p.m, "tunnel", lambda: "172.27.0.3")
    got = [look(stranger(p), f"{i:04d}", **{"CF-Connecting-IP": f"203.0.113.{i}"}) for i in range(11)]
    assert got == [401] * 10 + [429]


def test_guessing_from_many_addresses_still_hits_a_limit(p, monkeypatch):
    host = stranger(p)
    assert look(host, "1225") == 200
    via = through_the_tunnel(p, monkeypatch)
    got = [via(f"{i:04d}", f"203.0.113.{i // 10}") for i in range(50)]
    assert got == [401] * 50
    assert via("1225", "198.51.100.7") == 429
    assert look(host, "1225") == 200, "a host who was already in notices nothing"


def test_one_homes_block_of_addresses_counts_as_one(p, monkeypatch):
    via = through_the_tunnel(p, monkeypatch)
    got = [via(f"{i:04d}", f"2001:db8:1:2::{i:x}") for i in range(11)]
    assert got == [401] * 10 + [429]


def test_the_hosts_cookie_cannot_be_worked_out_from_a_guess(p):
    s = stranger(p)
    for i in range(10):
        look(s, f"{i:04d}")
    forged = hmac.new(b"1225", b"this device has typed the host code", "sha256").hexdigest()
    assert look(s, "1225", Cookie="host=" + forged) == 429


def test_a_hosts_device_is_remembered_after_a_restart_and_a_start_over(live, monkeypatch):
    host = stranger(live)
    assert look(host, "1225") == 200
    again = reload(live, monkeypatch, live.t + 5)
    again.act("empty")
    back = TestClient(again.m.app, cookies=dict(host.cookies))
    for i in range(10):
        look(stranger(again), f"{i:04d}")
    assert look(back, "1225") == 200


def test_a_cookie_from_an_old_code_is_replaced(p):
    old = TestClient(p.m.app, cookies={"host": "from-last-weeks-code"})
    assert look(old, "1225") == 200
    for i in range(10):
        look(stranger(p), f"{i:04d}")
    assert look(old, "1225") == 200


# ---- messages, names, pages

def test_a_message_sent_in_pieces_is_cut_off_too(p):
    post = lambda body: p.c.post("/api/join", content=iter(body), headers={"Content-Type": "application/json"}).status_code
    assert post([b'{"name": "', b"x " * 8000, b"x " * 8000, b'"}']) == 413
    assert post([b'{"name": ', b'"Ann"}']) == 200


@pytest.mark.parametrize("name", ["\U0001f4a9", "\U0001fae9", "\u2764\ufe0f", "7"])
def test_an_emoji_or_a_number_is_a_name(p, name):
    assert p.c.post("/api/join", json={"name": name}).status_code == 200


def test_a_host_moving_between_pages_is_one_page():
    # the browser's half, which Python can't run: the number the server counts is kept for the life of the tab
    script = (Path(__file__).parent.parent / "app" / "static" / "common.js").read_text(encoding="utf-8")
    assert 'sessionStorage.getItem("party-page")' in script and 'sessionStorage.setItem("party-page", page)' in script
