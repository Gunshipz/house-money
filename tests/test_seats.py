"""Who is in which seat: a phone let in by name, a kid pretending to be a sibling, and a wall of made-up players."""

import pytest

from .test_night import reload
from .test_rules import KEY, live, p  # noqa: F401


def by_name(p, name, **more):
    return p.c.post("/api/join", json={"name": name, "me": True, **more})


def take(p, name):
    """Someone on another phone says they are `name`, whose phone has been asleep."""
    p.t += 30
    return by_name(p, name).json()["pid"]


def me(p, pid):
    return p.c.get("/api/state", params={"pid": pid}).json()


def test_a_guest_on_a_new_phone_plays_in_the_same_seat(p):
    p.join("Ann", "Bob")
    new = take(p, "Ann")
    assert p.c.post("/api/bear", json={"pid": new, "bear": "shark"}).status_code == 200
    p.open("trivia")
    assert p.c.post("/api/answer", json={"pid": new, "game": "trivia", "q": 0, "choice": 1, "t": 1}).status_code == 200
    assert p.state("Ann")["mine"] == 1 and p.state("Ann")["me"]["bear"] == "shark" and p.state("Ann")["joined"] == 2


def test_nobody_is_warned_when_the_old_phone_is_dead(p):
    p.join("Ann")
    new = take(p, "Ann")
    assert me(p, new)["shared"] is False and p.host()["players"][0]["shared"] is False


def test_two_phones_in_one_seat_are_told_and_a_host_keeps_the_first(p):
    p.join("Ann")
    kid = take(p, "Ann")
    me(p, kid)
    assert p.state("Ann")["shared"] and me(p, kid)["shared"] and p.host()["players"][0]["shared"]
    p.act("keep", n=1)
    assert me(p, kid)["me"] is None and p.c.post("/api/bear", json={"pid": kid, "bear": "shark"}).status_code == 404
    assert p.state("Ann")["me"]["name"] == "Ann" and p.state("Ann")["shared"] is False
    p.t += 60  # Ann's phone sleeps again
    assert "ask a host to remove Ann" in by_name(p, "Ann").text


def test_fixing_the_name_from_a_second_phone_does_not_hand_it_the_first_ones_id(p):
    p.join("Ann")
    kid = take(p, "Ann")
    assert by_name(p, "Annie", was=kid).json()["pid"] == kid
    assert p.host()["players"][0]["name"] == "Annie"


def test_a_kept_seat_opens_again_once_a_host_removes_it(p):
    p.join("Ann")
    take(p, "Ann")
    p.act("keep", n=1)
    p.act("kick", n=1)
    assert me(p, by_name(p, "Ann").json()["pid"])["me"]["name"] == "Ann"


def test_a_second_phone_survives_a_restart(live, monkeypatch):
    live.join("Ann")
    new = take(live, "Ann")
    again = reload(live, monkeypatch, live.t + 5)
    assert me(again, new)["me"]["name"] == "Ann"


def test_a_closed_door_stops_new_names_only(p):
    p.join("Ann", "Bob")
    p.act("kick", n=2)
    p.act("close")
    assert p.host()["closed"] and "closed the door" in p.c.post("/api/join", json={"name": "Fake"}).text
    assert me(p, take(p, "Ann"))["me"] and by_name(p, "Bob").status_code == 409, "a removed fake stays out"
    p.act("open")
    assert by_name(p, "Bob").status_code == 200
    assert p.c.post("/api/join", json={"name": "Late"}).status_code == 200


def test_the_hosts_see_how_many_host_pages_are_open(p):
    ask = lambda page: p.c.get("/api/host", params={"page": page}, headers=KEY).json()["pages_open"]
    assert [ask("one"), ask("two"), ask("one")] == [1, 2, 2]
    p.t += 11
    assert ask("one") == 1


def test_a_huge_message_is_turned_away_unread(p):
    p.join("Ann")
    assert p.c.post("/api/join", json={"name": "x" * 30000}).status_code == 413
    assert p.c.post("/api/math", json={"pid": p.pids["Ann"], "answers": [99999] * 15, "t": 100.0}).status_code != 413


def test_a_name_typed_a_little_differently_finds_its_seat(p):
    p.join("Grandma", "O\u2019Brien", "\U0001f475")
    p.t += 30
    for typed in ("Grandma.", "Grand ma", "grandma!", "Grandma \U0001f475", "O'Brien", "\U0001f475"):
        assert "ask" in p.c.post("/api/join", json={"name": typed}).json(), typed
    assert "pid" in p.c.post("/api/join", json={"name": "Grandma B"}).json()
    assert "pid" in p.c.post("/api/join", json={"name": "\U0001f474"}).json()


def test_a_second_phone_is_never_told_the_way_to_the_firsts_id(p):
    first = p.c.post("/api/join", json={"name": "Ann", "key": "anns-own"}).json()["pid"]
    kid = take(p, "Ann")
    seen = me(p, kid)
    assert "key" not in seen["me"] and first not in str(seen)
    p.act("keep", n=1)
    p.act("dismiss", n=1)
    assert "ok" not in me(p, first)["me"]


def test_after_a_removal_the_name_does_not_hand_over_the_first_phones_id(p):
    p.join("Ann")
    p.act("kick", n=1)
    other = by_name(p, "Ann").json()["pid"]
    assert other != p.pids["Ann"]
    assert p.state("Ann")["me"]["n"] == 1, "the owner's own phone is back in by itself"
    assert p.state("Ann")["shared"] and me(p, other)["shared"] and p.host()["players"][0]["shared"]
    p.act("keep", n=1)
    assert me(p, other)["me"] is None and p.state("Ann")["me"]["name"] == "Ann"


def test_the_owner_alone_gets_money_and_bear_back_after_a_removal(p):
    p.join("Ann")
    p.c.post("/api/bear", json={"pid": p.pids["Ann"], "bear": "shark"})
    p.c.post("/api/host/edit", json={"n": 1, "name": "Ann", "money": 40}, headers=KEY)
    p.act("kick", n=1)
    assert p.c.post("/api/join", json={"name": "Ann", "me": True, "was": p.pids["Ann"]}).json()["pid"] == p.pids["Ann"]
    seen = p.state("Ann")
    assert (seen["bank"], seen["me"]["bear"], seen["shared"]) == (140, "shark", False)


@pytest.mark.parametrize("path, body", [("bid", {"prize": 1, "amount": 10}), ("throw", {"n": 2}), ("bear", {"bear": "shark"})])
def test_a_second_phone_that_only_taps_is_noticed_even_after_it_leaves(live, monkeypatch, path, body):
    live.join("Ann", "Bob")
    kid = take(live, "Ann")
    if path == "bid":
        live.act("game", game="auction")
        live.act("prizes", n=3)
        live.act("rules")
        live.act("start", n=1)
    assert live.c.post("/api/" + path, json={"pid": kid, **body}).status_code == 200
    live.t += 600  # long gone
    again = reload(live, monkeypatch, live.t)
    assert again.state("Ann")["shared"] and again.host()["players"][0]["shared"]


def test_a_host_can_say_both_phones_are_fine(p):
    p.join("Ann")
    new = take(p, "Ann")
    assert p.state("Ann")["shared"]
    p.act("dismiss", n=1)
    assert not p.state("Ann")["shared"] and not me(p, new)["shared"] and me(p, new)["me"], "both stay in, and no more warnings"
    third = take(p, "Ann")
    me(p, new)
    assert me(p, third)["shared"], "a phone let in later is a new matter"


def test_the_kept_message_says_to_open_a_closed_door_first(p):
    p.join("Ann")
    take(p, "Ann")
    p.act("keep", n=1)
    p.act("close")
    p.t += 30
    assert "open the door and remove Ann" in by_name(p, "Ann").json()["detail"]
