"""The auction inside the game, and the whole night from join to final, against the real server."""
import importlib
import json
import time

import pytest

from .test_rules import KEY, Party, ask, edit, finish, live, p, send, solve  # noqa: F401  (live and p are fixtures)

# A save from an older version (phone IDs and titles shortened): no money, no auction, a game since dropped.
OLD_SAVE = ('{"game":"trivia","players":{"ann-pid":{"n":1,"name":"Ann","kid":false,"key":"","title":"the Old Timer"},'
        '"bo-pid":{"n":2,"name":"Bo","kid":false,"key":"","title":"the Old Timer"}},"next_n":3,"games":{'
        '"warmup":{"q":-1,"phase":"intro","opens_at":0,"answers":{},"void":[],"adj":{}},'
        '"trivia":{"q":0,"phase":"revealed","opens_at":1004.5,"answers":{"0":{"ann-pid":{"c":3,"t":1.0}}},"void":[],"adj":{}},'
        '"movies":{"q":-1,"phase":"intro","opens_at":0,"answers":{},"void":[],"adj":{}},'
        '"riddles":{"q":-1,"phase":"intro","opens_at":0,"answers":{},"void":[],"adj":{}},'
        '"math":{"q":-1,"phase":"intro","opens_at":0,"answers":{},"void":[],"adj":{}}},"ready":-1,"replay":0,"removed":{}}')


def ok(p, action, **kw):
    r = p.act(action, **kw)
    assert r.status_code == 200, r.text


def no(r, words, status=409):
    assert (r.status_code, r.json()["detail"]) == (status, words)


def shop(p, *names, prizes=5):
    """Players joined and the auction rules on screen."""
    p.join(*names)
    ok(p, "game", game="auction")
    ok(p, "prizes", n=prizes)
    ok(p, "rules")


def bid(p, name, amount, prize=None):
    prize = p.tv()["auction"]["prize"] if prize is None else prize
    return p.c.post("/api/bid", json={"pid": p.pids[name], "prize": prize, "amount": amount})


def auc(p):
    return p.tv()["auction"]


def money(p):
    return {r["name"]: r["score"] for r in p.host()["players"]}


def number(p, name):
    return p.state(name)["me"]["n"]


def reload(p, monkeypatch, at):
    """The server restarts; `at` is the time on its clock when it comes back."""
    monkeypatch.setattr(time, "time", lambda: at)
    again = Party(importlib.reload(p.m))
    again.t, again.pids = at, p.pids
    return again


# ---- the whole night

def test_a_night_from_join_to_final(p):
    p.join("Ann", "Bo")
    assert p.host()["next_game"] == "warmup"
    ask(p, "warmup", Ann=(True, 1))
    finish(p)
    assert p.host()["next_game"] == "trivia"
    ask(p, "trivia", Ann=(True, 1), Bo=(True, 2))
    finish(p)
    assert money(p) == {"Ann": 100 + 25 + 150, "Bo": 100 + 25 + 100}
    ask(p, "movies", Ann=(False, 1), Bo=(True, 2))
    finish(p)
    assert money(p) == {"Ann": 275, "Bo": 225 + 25 + 150}
    assert p.host()["next_game"] == "math"
    p.open("math")
    p.t += 60
    send(p, "Ann", solve(p), 40)
    send(p, "Bo", solve(p, wrong=5), 40)
    ok(p, "reveal")
    assert money(p) == {"Ann": 275 + 150 + 150, "Bo": 400 + 100 + 100}

    assert p.host()["next_game"] == "auction"
    ok(p, "game", game="auction", on="math|0|done")
    h = p.host()
    assert (h["game"], h["next_game"], h["auction"]["phase"], h["auction"]["room"]) == ("auction", "final", "setup", 1175)
    assert "phase" not in h and "phase" not in p.state("Ann")
    ok(p, "prizes", n=2)
    ok(p, "rules")
    ok(p, "start", n=1, on="auction|0|rules")
    assert bid(p, "Ann", 10).json() == {"ok": True}
    assert bid(p, "Bo", 30).status_code == 200
    ok(p, "sell", on="auction|1|open")
    assert money(p) == {"Ann": 575, "Bo": 570}
    assert p.state("Bo")["won"] == [{"prize": 1, "amount": 30}] and p.state("Ann")["won"] == []
    ok(p, "start", n=2)
    assert bid(p, "Ann", 575).status_code == 200
    p.t = auc(p)["closes_at"]
    assert auc(p)["phase"] == "sold" and money(p) == {"Ann": 0, "Bo": 570}
    ok(p, "finish")
    h = p.host()
    assert (h["game"], h["next_game"]) == ("final", None)
    assert [(r["name"], r["score"], r["place"]) for r in p.tv()["board"]] == [("Bo", 570, 1), ("Ann", 0, 2)]
    for screen in (p.state("Ann"), p.tv(), p.host()):
        assert [(s["prize"], s["name"], s["amount"]) for s in screen["auction"]["sales"]] == [(1, "Bo", 30), (2, "Ann", 575)]
    assert p.state("Ann")["standing"]["score"] == 0


def test_what_the_screens_are_told_while_bidding(p):
    shop(p, "Ann", "Bo", "Cy")
    ok(p, "start", n=1)
    a = auc(p)
    assert (a["prizes"], a["phase"], a["prize"], a["next"], a["again"]) == (5, "open", 1, 2, [])
    assert (a["high"], a["last"], a["lowest"], a["jumps"], a["clock"], a["room"], a["sales"]) == (None, [], 10, [25, 50], 20, 300, [])
    assert a["closes_at"] == p.t + 20
    for name, amount in (("Ann", 10), ("Bo", 20), ("Cy", 30), ("Ann", 40), ("Bo", 50), ("Cy", 90)):
        assert bid(p, name, amount).status_code == 200
    a = auc(p)
    assert a["high"] == {"n": 3, "name": "Cy", "bear": None, "amount": 90}
    assert a["last"] == [{"name": n, "bear": None, "amount": v} for n, v in (("Bo", 50), ("Ann", 40), ("Cy", 30), ("Bo", 20))]
    assert (a["lowest"], a["jumps"], a["clock"], a["closes_at"]) == (100, [115, 140], 8, p.t + 8)
    s = p.state("Ann")
    assert (s["auction"], s["bank"], s["won"]) == (a, 100, [])
    assert not any(pid in json.dumps([s, p.host(), p.tv()]) for pid in (p.pids["Bo"], p.pids["Cy"]))
    ok(p, "cancel")
    assert "auction" in p.state("Ann")
    ok(p, "game", game="lobby")
    assert "auction" not in p.state("Ann") and "auction" not in p.tv()


# ---- money

def test_removing_someone_moves_nobody_elses_money(p):
    p.join("Gone", "Ann", "Bo", "Cy")
    ask(p, Gone=(True, 1), Ann=(True, 2), Bo=(True, 3), Cy=(True, 4))
    finish(p)
    before = money(p)
    assert before == {"Gone": 275, "Ann": 225, "Bo": 175, "Cy": 120}
    ok(p, "kick", n=1)
    del before["Gone"]
    assert money(p) == before
    assert [(r["name"], r["place"]) for r in p.tv()["board"]] == [("Ann", 2), ("Bo", 3), ("Cy", 4)]


def test_removing_someone_moves_nobody_elses_math_money(p):
    p.join("Gone", "Ann")
    p.open("math")
    p.t += 60
    send(p, "Gone", solve(p), 40)
    send(p, "Ann", solve(p, wrong=1), 40)
    ok(p, "reveal")
    before = money(p)["Ann"]
    ok(p, "kick", n=1)
    assert money(p)["Ann"] == before == 100 + 140 + 100
    assert [(r["name"], r["place"]) for r in p.tv()["race"]] == [("Ann", 2)]
    assert [(r["name"], r["place"]) for r in p.tv()["board"]] == [("Ann", 2)]


def test_a_round_cut_short_still_pays_once_the_hosts_move_on(p):
    p.join("Ann")
    ask(p, Ann=(True, 1))
    assert money(p)["Ann"] == 125, "the round is still going"
    ok(p, "game", game="movies")
    assert money(p)["Ann"] == 275
    ok(p, "game", game="trivia")
    assert money(p)["Ann"] == 125, "back in the round: no bonus until it ends"
    ok(p, "next")
    ok(p, "game", game="movies")
    assert money(p)["Ann"] == 125, "the last question opened was never revealed"


def test_a_round_cut_short_stays_paid_through_the_auction_and_the_final(p):
    p.join("Ann")
    ask(p, Ann=(True, 1))
    ok(p, "game", game="auction")
    ok(p, "prizes", n=1)
    ok(p, "rules")
    ok(p, "start", n=1)
    assert bid(p, "Ann", 275).status_code == 200
    ok(p, "sell")
    ok(p, "finish")
    assert money(p)["Ann"] == 0 and p.m.worth(p.pids["Ann"], p.m.paid()) == 0


def test_a_correction_cannot_go_below_the_high_bid(p):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    bid(p, "Ann", 60)
    no(edit(p, "Ann", money=-41), "Ann is bidding $60, so no more than $40 can come off.")
    assert edit(p, "Ann", money=-40).status_code == 200
    assert edit(p, "Bo", money=-100).status_code == 200, "Bo holds no bid"
    ok(p, "sell")
    assert money(p) == {"Ann": 0, "Bo": 0}


def test_math_results_are_locked_once_a_prize_has_started(p):
    p.join("Ann")
    p.open("math")
    p.t += 60
    send(p, "Ann", solve(p), 40)
    ok(p, "reveal")
    ok(p, "game", game="auction")
    ok(p, "prizes", n=1)
    ok(p, "rules")
    assert edit(p, "Ann", right=1, t=1).status_code == 200
    ok(p, "start", n=1)
    no(edit(p, "Ann", right=15, t=1), "Clear the auction first.")
    assert edit(p, "Ann", money=5).status_code == 200


def test_restarting_and_changing_answers_needs_the_auction_cleared(p):
    p.join("Ann")
    ask(p, Ann=(True, 1))
    ok(p, "game", game="auction")
    ok(p, "prizes", n=3)
    ok(p, "rules")
    ok(p, "game", game="trivia")  # nothing started yet: going back is fine
    ok(p, "game", game="auction")
    ok(p, "start", n=1)
    for target in ("lobby", "final", "trivia"):
        assert p.act("game", game=target).status_code == 409
    bid(p, "Ann", 10)
    ok(p, "sell")
    for action, kw in (("restart", {"game": "trivia"}), ("void", {}), ("count", {}),
                       ("game", {"game": "trivia"}), ("game", {"game": "warmup"}), ("game", {"game": "math"})):
        no(p.act(action, **kw), "Clear the auction first.")
    ok(p, "game", game="lobby")
    assert p.host()["next_game"] == "auction", "rounds nobody played aren't offered any more"
    ok(p, "game", game="auction")
    ok(p, "clear")
    assert auc(p) == {**auc(p), "prizes": 0, "phase": "setup", "sales": [], "high": None}
    ok(p, "game", game="trivia")
    ok(p, "void")
    assert money(p)["Ann"] == 100


@pytest.mark.parametrize("action", ["reset", "empty"])
def test_reset_and_empty_clear_the_auction(p, action):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 10)
    ok(p, "sell")
    ok(p, action)
    assert p.m.S["auction"] == p.m.au.new()


# ---- bids over HTTP

def test_bids_are_refused_with_their_words(p):
    p.join("Ann", "Bo")
    no(bid(p, "Ann", 10, prize=1), "Bidding is closed.")
    ok(p, "game", game="auction")
    ok(p, "prizes", n=5)
    ok(p, "rules")
    ok(p, "start", n=1)
    no(bid(p, "Ann", 9), "Bid $10 or more.")
    no(bid(p, "Ann", 101), "You have $100.")
    no(bid(p, "Ann", 10, prize=2), "Bidding is closed.")
    assert bid(p, "Ann", 40).status_code == 200
    no(bid(p, "Ann", 60), "You're winning at $40.")
    no(bid(p, "Bo", 40), "Ann is at $40 now.")
    assert bid(p, "Bo", 100).status_code == 200, "a whole balance"
    p.t += 30
    no(bid(p, "Ann", 100), "Bidding is closed.")


def test_two_bids_of_the_same_amount_the_first_wins_and_a_repeat_counts_once(p):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    assert bid(p, "Ann", 25).status_code == 200
    no(bid(p, "Bo", 25), "Ann is at $25 now.")
    closes = auc(p)["closes_at"]
    p.t += 3
    assert bid(p, "Ann", 25).json() == {"ok": True}
    assert auc(p)["closes_at"] == closes and auc(p)["last"] == []


def test_an_unknown_phone_cannot_bid(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    r = p.c.post("/api/bid", json={"pid": "nobody", "prize": 1, "amount": 10})
    assert r.status_code == 404 and auc(p)["high"] is None


@pytest.mark.parametrize("bad", ['"10"', "10.5", "10.0", "-10", "100000", "1" + "0" * 400, "true", "null", "NaN", "1e999", '"\\ud83c"'])
def test_bid_amounts_and_prize_numbers_must_be_whole_dollars(p, bad):
    shop(p, "Ann")
    ok(p, "start", n=1)
    for prize, amount in (("1", bad), (bad, "10")):
        r = p.c.post("/api/bid", content='{"pid": "%s", "prize": %s, "amount": %s}' % (p.pids["Ann"], prize, amount),
                     headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert auc(p)["high"] is None


@pytest.mark.parametrize("bad", ["3", 2.5, -1, 10 ** 30, ""])
def test_host_numbers_must_be_whole_too(p, bad):
    p.join("Ann")
    r = p.act("prizes", n=bad)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    if bad != -1:  # a correction may take money away
        assert p.c.post("/api/host/edit", json={"n": 1, "name": "Ann", "money": bad}, headers=KEY).status_code == 422
    assert money(p)["Ann"] == 100


def test_prize_count_is_refused_with_a_reason(p):
    shop(p, "Ann")
    for body in ({"n": None}, {}, {"n": 0}, {"n": 61}):
        no(p.act("prizes", **body), "Pick 1 to 60 prizes.")
    for n in (1, 2, 3):
        ok(p, "start", n=n)
        ok(p, "cancel")
    no(p.act("prizes", n=2), "Prize 3 has already started. Pick 3 or more.")
    ok(p, "prizes", n=3)


# ---- running it

def test_the_clock_is_acted_on_before_anything_else(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    p.t += 20
    assert p.state("Ann")["auction"]["phase"] == "passed"
    p.t += 4
    assert auc(p)["phase"] == "between" and auc(p)["again"] == [1]
    ok(p, "start", n=2)
    bid(p, "Ann", 10)
    p.t += 100  # nobody looked: sold and put away in one go
    a = p.host()["auction"]
    assert (a["phase"], [s["prize"] for s in a["sales"]]) == ("between", [2])


def test_undo_gives_the_money_back_and_the_prize_can_run_again(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 40)
    ok(p, "sell")
    ok(p, "undo", n=1)
    assert money(p)["Ann"] == 100 and auc(p)["again"] == [1] and p.state("Ann")["won"] == []
    no(p.act("undo", n=1), "Prize 1 is not sold.")
    ok(p, "start", n=1)


def test_a_host_tap_meant_for_the_last_prize_does_nothing_to_this_one(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 10)
    ok(p, "sell", on="auction|1|open")
    ok(p, "start", n=2, on="auction|1|sold")
    bid(p, "Ann", 10)
    assert p.act("sell", on="auction|1|open").status_code == 409
    assert p.act("cancel", on="auction|1|open").status_code == 409
    assert auc(p)["phase"] == "open" and len(auc(p)["sales"]) == 1


def closed(p, phase):
    """Prize 1 sold or passed, then enough time that the server has moved on by itself. The host's page may not have heard."""
    shop(p, "Ann")
    ok(p, "start", n=1)
    if phase == "sold":
        bid(p, "Ann", 10)
    p.t = auc(p)["closes_at"]
    assert auc(p)["phase"] == phase
    p.t += 7
    assert auc(p)["phase"] == "between"
    return f"auction|1|{phase}"


MOVED = "The game had already moved on, so nothing changed."


@pytest.mark.parametrize("action", ["start", "finish"])
@pytest.mark.parametrize("phase", ["sold", "passed"])
def test_a_tap_sent_as_the_result_left_the_screen_still_counts(p, phase, action):
    seen = closed(p, phase)
    other = {"sold": "passed", "passed": "sold"}[phase]
    for on in (f"auction|2|{phase}", f"auction|1|{other}", "auction|1|open"):
        no(p.act(action, n=2, on=on), MOVED)
    for wrong in ("rules", "sell", "cancel"):
        no(p.act(wrong, on=seen), MOVED)
    ok(p, action, n=2, on=seen)
    if action == "start":
        assert (auc(p)["phase"], auc(p)["prize"]) == ("open", 2)
        no(p.act("start", n=2, on=seen), MOVED)  # the second host's tap, the server at open
        no(p.act("finish", on=seen), MOVED)
    else:
        assert p.host()["game"] == "final"


@pytest.mark.parametrize("wait", [0, 7])
def test_a_tap_from_the_sold_screen_is_refused_once_the_sale_is_undone(p, wait):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 10)
    ok(p, "sell")
    p.t += wait
    ok(p, "undo", n=1)
    for action in ("start", "finish"):
        no(p.act(action, n=2, on="auction|1|sold"), MOVED)
    assert auc(p)["phase"] == "between"


@pytest.mark.parametrize("action", ["rules", "start", "sell", "cancel", "finish"])
def test_the_auction_runs_only_while_it_is_on_screen(p, action):
    p.join("Ann")
    ok(p, "prizes", n=5)
    no(p.act(action, n=1), "Open the auction first.")


def test_the_host_actions_need_the_code(p):
    for action in ("prizes", "start", "clear"):
        assert p.c.post("/api/host/act", json={"action": action, "n": 1}).status_code == 401


def test_bidding_counts_as_being_here(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    p.t += 19
    p.state("Ann")
    p.t += 30
    ok(p, "start", n=2)
    assert p.host()["players"][0]["away"] is True
    bid(p, "Ann", 10)
    assert p.host()["players"][0]["away"] is False


# ---- the five things to check

def test_a_phone_showing_an_old_price_is_refused_and_never_charged_more(p):
    shop(p, "Ann", "Bo")
    edit(p, "Ann", money=400)
    edit(p, "Bo", money=400)
    ok(p, "start", n=1)
    bid(p, "Bo", 130)
    no(bid(p, "Ann", 10), "Bo is at $130 now.")
    ok(p, "sell")
    assert money(p) == {"Ann": 500, "Bo": 370}


def test_removing_the_high_bidder_cancels_the_bidding(p):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    bid(p, "Ann", 10)
    bid(p, "Bo", 20)
    ok(p, "kick", n=number(p, "Ann"))
    assert auc(p)["phase"] == "open", "Ann no longer held the high bid"
    ok(p, "kick", n=number(p, "Bo"))
    a = auc(p)
    assert (a["phase"], a["high"], a["sales"], a["again"]) == ("between", None, [], [1])
    p.join("Bo", me=True)
    assert money(p) == {"Bo": 100}


def test_someone_joining_during_the_auction_has_100_and_can_bid(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 10)
    p.join("Late")
    assert p.state("Late")["bank"] == 100 and auc(p)["room"] == 200
    assert bid(p, "Late", 100).status_code == 200


def test_both_hosts_tapping_start_or_selling_as_the_clock_ends(p):
    shop(p, "Ann")
    ok(p, "start", n=1, on="auction|0|rules")
    assert p.act("start", n=1, on="auction|0|rules").status_code == 409
    no(p.act("start", n=1), "Bidding is still open.")
    bid(p, "Ann", 30)
    p.t = auc(p)["closes_at"]
    no(p.act("sell"), "Bidding is closed.")
    assert [(s["prize"], s["amount"]) for s in auc(p)["sales"]] == [(1, 30)] and money(p)["Ann"] == 70


# ---- restarts and old saves

def test_a_restart_in_the_middle_of_bidding_keeps_the_bid_and_gives_the_clock_back(p, monkeypatch):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    bid(p, "Ann", 10)
    bid(p, "Bo", 20)
    again = reload(p, monkeypatch, p.t + 100)
    a = auc(again)
    assert (a["phase"], a["high"]["name"], a["high"]["amount"], a["closes_at"], a["sales"]) == ("open", "Bo", 20, again.t + 8, [])
    assert bid(again, "Ann", 30).status_code == 200


@pytest.mark.parametrize("saved", [OLD_SAVE, None])
def test_a_save_without_an_auction_loads(p, monkeypatch, saved):
    if saved is None:
        p.join("Ann", "Bo")
        saved = json.loads((p.m.DATA / "state.json").read_text())
        saved.pop("auction")
        saved = json.dumps(saved)
    (p.m.DATA / "state.json").write_text(saved)
    again = Party(importlib.reload(p.m))
    assert again.m.S["auction"] == again.m.au.new()
    assert [r["name"] for r in again.host()["players"]] == ["Ann", "Bo"]
    ok(again, "game", game="auction")
    ok(again, "prizes", n=2)
    ok(again, "rules")
    ok(again, "start", n=1)


def test_a_top_up_adds_all_of_it_to_someone_who_shows_zero(p):
    """$125, the host takes $125, then the question is thrown out: they show $0 but are really $25 short."""
    p.join("Ann", "Bo")
    ask(p, Ann=(True, 1))
    edit(p, "Ann", money=-125)
    p.act("void")
    assert money(p)["Ann"] == 0
    assert edit(p, "Ann", money=40).status_code == 200
    assert money(p) == {"Ann": 40, "Bo": 100}
    assert edit(p, "Bo", money=40).status_code == 200 and money(p)["Bo"] == 140, "no shortfall, nothing extra"


# ---- corrections that change the math result

def raced(p):
    """$400 each, $300 of it from the math race."""
    p.join("Ann", "Bo")
    p.open("math")
    p.t += 60
    send(p, "Ann", solve(p), 40)
    send(p, "Bo", solve(p), 40)
    ok(p, "reveal")
    assert money(p) == {"Ann": 400, "Bo": 400}


@pytest.mark.parametrize("off,right", [(-350, 0), (0, 0)])
def test_a_math_correction_cannot_take_a_balance_below_zero(p, off, right):
    raced(p)
    if not off:
        edit(p, "Ann", money=-350)  # $50 left, and losing the race money would take $300 more
    had = money(p)
    no(edit(p, "Ann", money=off, right=right, t=40), f"A balance can't go below zero. Ann has ${had['Ann']}.")
    assert money(p) == had and p.m.S["games"]["math"]["adj"] == {}


def test_a_math_correction_that_stays_at_zero_or_above_is_taken(p):
    raced(p)
    assert edit(p, "Ann", money=-100, right=0, t=40).status_code == 200
    assert money(p)["Ann"] == 0


# ---- the first prize waits for the rounds

@pytest.mark.parametrize("game,words", [("math", "Finish the math race first."), ("trivia", "Reveal the last trivia question first."),
                                        ("movies", "Reveal the last movie question first.")])
def test_the_first_prize_waits_for_an_open_round(p, game, words):
    p.join("Ann")
    p.open(game)
    ok(p, "game", game="auction")
    ok(p, "prizes", n=2)
    ok(p, "rules")
    no(p.act("start", n=1), words)
    ok(p, "game", game=game)
    ok(p, "reveal", force=True)
    ok(p, "game", game="auction")
    ok(p, "start", n=1)


def test_an_open_warmup_holds_nothing_up(p):
    p.join("Ann")
    p.open("warmup")
    ok(p, "game", game="auction")
    ok(p, "prizes", n=2)
    ok(p, "rules")
    ok(p, "start", n=1)


# ---- words

def test_undo_with_no_number_asks_for_one(p):
    shop(p, "Ann")
    no(p.act("undo"), "Pick a prize to undo.")


def test_an_unusable_number_is_said_in_words_that_fit_a_correction(p):
    p.join("Ann")
    no(edit(p, "Ann", money=100000), "That number can't be used. Check it and try again.", 422)


# ---- kept that way

def test_a_sale_made_by_the_clock_survives_a_restart(p, monkeypatch):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 30)
    p.t += 10
    assert auc(p)["phase"] == "sold"  # looking is all it takes
    again = reload(p, monkeypatch, p.t)
    assert [(s["prize"], s["amount"]) for s in auc(again)["sales"]] == [(1, 30)] and money(again)["Ann"] == 70


def test_a_removed_buyer_comes_back_with_the_prize_and_the_change(p):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    bid(p, "Ann", 30)
    ok(p, "sell")
    ok(p, "kick", n=number(p, "Ann"))
    for screen in (p.tv(), p.host()):
        assert [(s["name"], s["amount"]) for s in screen["auction"]["sales"]] == [("Ann", 30)]
        assert screen["auction"]["room"] == 100, "removed players aren't in the room"
    p.join("Ann", me=True)
    s = p.state("Ann")
    assert (s["bank"], s["won"], auc(p)["room"]) == (70, [{"prize": 1, "amount": 30}], 170)


def test_the_auction_cannot_be_finished_while_bidding_is_open(p):
    shop(p, "Ann")
    ok(p, "start", n=1)
    no(p.act("finish"), "Bidding is still open.")


@pytest.mark.parametrize("action", ["clear", "reset"])
def test_clearing_with_a_bid_standing_charges_nobody(p, action):
    shop(p, "Ann")
    ok(p, "start", n=1)
    bid(p, "Ann", 30)
    ok(p, action)
    assert p.m.S["auction"] == p.m.au.new() and money(p)["Ann"] == 100
    [copy] = p.m.DATA.glob(f"before-{action}-*.json")
    assert json.loads(copy.read_text())["auction"]["bids"][0]["amount"] == 30


@pytest.mark.parametrize("saves", [[{"money": 300, "right": 0, "t": 40}], [{"money": 300}, {"right": 0, "t": 40}]], ids=["one", "two"])
def test_a_top_up_saved_with_a_math_cut_does_not_undo_the_cut(p, saves):
    raced(p)
    edit(p, "Ann", money=-350)
    for change in saves:
        assert edit(p, "Ann", **change).status_code == 200
    assert money(p)["Ann"] == 50


def test_a_later_send_cannot_change_a_locked_math_answer(p):
    p.join("Ann")
    p.open("math")
    p.t += 30
    first, better = solve(p, 3, wrong=3), solve(p, 5)
    send(p, "Ann", first, 26)
    send(p, "Ann", better, 27)
    assert p.state("Ann")["mine"] == first + better[3:]
    send(p, "Ann", better[:3], 28)
    send(p, "Ann", better, 29)
    assert p.state("Ann")["mine"] == first + better[3:]
    ok(p, "reveal", force=True)
    assert p.state("Ann")["race"]["right"] == 2 and p.state("Ann")["race"]["t"] == 27
