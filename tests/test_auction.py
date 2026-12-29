"""The auction rules on their own: no server and no real clock, every test passes the time in."""
import json
import random

import pytest

from app import auction as au

NAMES = {"e": "Ethan", "m": "Tessa"}


def ready(n=22):
    """An auction with the rules showing."""
    a = au.new()
    au.set_prizes(a, n)
    au.show_rules(a)
    return a


def opened(n=22, now=100.0):
    a = ready(n)
    au.start(a, 1, now)
    return a


def bid(a, pid, amount, balance=500, now=101.0, prize=None):
    au.bid(a, pid, a["prize"] if prize is None else prize, amount, balance, now, NAMES.get)


def refused(words, f, *args, **kw):
    with pytest.raises(au.Refused) as e:
        f(*args, **kw)
    assert str(e.value) == words


def sold(a, pid="e", amount=40, prize=1, now=100.0):
    au.start(a, prize, now)
    bid(a, pid, amount, now=now + 1)
    au.sell(a, now + 2)


def test_new():
    assert au.new() == {"prizes": 0, "phase": "setup", "prize": 0, "tried": [], "bids": [], "closes_at": 0, "at": 0, "sales": []}


@pytest.mark.parametrize("price,raise_,jumps", [
    (0, 10, (25, 50)), (99, 10, (25, 50)), (100, 25, (50, 100)), (299, 25, (50, 100)),
    (300, 50, (100, 200)), (599, 50, (100, 200)), (600, 100, (200, 300))])
def test_raises_and_jumps(price, raise_, jumps):
    assert au.smallest_raise(price) == raise_
    assert au.jumps(price) == jumps


def test_the_clock_is_20_seconds_then_8_after_every_bid():
    assert [au.clock(n) for n in range(40)] == [20] + [8] * 39


def test_lowest():
    a = opened()
    assert au.lowest(a) == 10
    bid(a, "e", 100)
    assert au.lowest(a) == 125


@pytest.mark.parametrize("n", [None, 0, -1, 61])
def test_prize_count_out_of_range(n):
    refused("Pick 1 to 60 prizes.", au.set_prizes, au.new(), n)


@pytest.mark.parametrize("n", [1, 60])
def test_prize_count_at_the_edges(n):
    a = au.new()
    au.set_prizes(a, n)
    assert a["prizes"] == n and a["phase"] == "setup"


def test_prize_count_not_below_a_started_prize():
    a = ready()
    for n in (1, 2, 3):
        au.start(a, n, 0)
        au.cancel(a, 1)
    refused("Prize 3 has already started. Pick 3 or more.", au.set_prizes, a, 2)
    au.set_prizes(a, 3)
    assert a["prizes"] == 3 and au.upcoming(a) is None


def test_rules_need_the_prize_count():
    a = au.new()
    refused("Enter how many prizes first.", au.show_rules, a)
    au.set_prizes(a, 5)
    au.show_rules(a)
    assert a["phase"] == "rules"


def test_rules_do_not_interrupt_bidding():
    a = opened()
    refused("Bidding is still open.", au.show_rules, a)
    assert a["phase"] == "open"


def test_start():
    a = ready()
    au.start(a, 1, 100.0)
    assert (a["phase"], a["prize"], a["tried"], a["closes_at"]) == ("open", 1, [1], 120.0)


def test_start_refused_before_the_rules():
    a = au.new()
    au.set_prizes(a, 5)
    refused("Show the auction rules first.", au.start, a, 1, 0)


def test_start_refused_while_another_is_open():
    a = opened()
    refused("Bidding is still open.", au.start, a, 2, 101)


def test_start_only_the_next_one_or_an_unsold_one():
    a = ready(3)
    refused("Prize 2 can't be started now.", au.start, a, 2, 0)
    sold(a)
    refused("Prize 1 can't be started now.", au.start, a, 1, 200)
    refused("Prize 4 can't be started now.", au.start, a, 4, 200)


def test_start_needs_a_prize_number_when_all_have_been_tried():
    a = ready(1)
    sold(a)
    refused("Pick a prize to start.", au.start, a, None, 200)
    assert a["phase"] == "sold" and a["tried"] == [1]


def test_upcoming_and_again():
    a = ready(3)
    assert (au.upcoming(a), au.again(a)) == (1, [])
    au.start(a, 1, 0)
    assert (au.upcoming(a), au.again(a)) == (2, [])
    au.settle(a, 20)
    assert au.again(a) == [1]
    sold(a, prize=2, now=30)
    assert (au.upcoming(a), au.again(a)) == (3, [1])
    au.start(a, 1, 40)
    assert au.again(a) == []


def test_every_bid_puts_the_clock_back_to_8_seconds():
    a = opened()
    bid(a, "e", 10, now=105)
    assert a["bids"] == [{"pid": "e", "amount": 10}] and a["closes_at"] == 113
    bid(a, "m", 20, now=106)
    assert a["closes_at"] == 114


def test_a_later_bid_moves_the_deadline():
    a = opened()
    bid(a, "e", 10, now=105)  # closes at 113
    bid(a, "m", 20, now=112)
    assert a["closes_at"] == 120


@pytest.mark.parametrize("now", [120.0, 121.0])
def test_bid_at_zero_or_later_is_refused(now):
    refused("Bidding is closed.", bid, opened(), "e", 10, now=now)


def test_bid_for_another_prize_is_refused():
    a = ready()
    for n in (1, 2, 3):
        au.start(a, n, 0)
        au.cancel(a, 1)
    au.start(a, 4, 100)
    refused("Bidding is closed.", bid, a, "e", 10, prize=3)
    assert a["bids"] == []


def test_bid_outside_bidding_is_refused():
    refused("Bidding is closed.", bid, ready(), "e", 10, prize=1)


def test_the_same_bid_twice_counts_once():
    a = opened()
    bid(a, "e", 10, now=101)
    bid(a, "e", 10, now=105)
    assert len(a["bids"]) == 1 and a["closes_at"] == 109


def test_high_bidder_cannot_raise_themself():
    a = opened()
    bid(a, "e", 130)
    refused("You're winning at $130.", bid, a, "e", 200)


def test_first_bid_below_10():
    refused("Bid $10 or more.", bid, opened(), "e", 9)


def test_too_low_says_who_has_it():
    a = opened()
    bid(a, "e", 120)
    for amount in (100, 120, 144):
        refused("Ethan is at $120 now.", bid, a, "m", amount)
    bid(a, "m", 145)
    assert a["bids"][-1] == {"pid": "m", "amount": 145}


def test_over_balance():
    refused("You have $465.", bid, opened(), "e", 466, balance=465)


def test_too_low_is_said_before_too_dear():
    a = opened()
    bid(a, "e", 1100, balance=2000)
    refused("Ethan is at $1,100 now.", bid, a, "m", 1000, balance=50)


def test_whole_balance_is_taken():
    a = opened()
    bid(a, "e", 465, balance=465)
    assert a["bids"][-1]["amount"] == 465


def test_settle_sells_at_zero_then_moves_on():
    a = opened()
    bid(a, "e", 40, now=101)
    assert not au.settle(a, 108.9)
    assert au.settle(a, 111)
    assert (a["phase"], a["at"], a["sales"]) == ("sold", 109, [{"prize": 1, "pid": "e", "amount": 40}])
    assert not au.settle(a, 114.9)
    assert au.settle(a, 115)
    assert a["phase"] == "between" and len(a["sales"]) == 1
    assert not au.settle(a, 999)


def test_settle_passes_a_prize_with_no_bids():
    a = opened()
    assert au.settle(a, 120)
    assert (a["phase"], a["at"], a["sales"]) == ("passed", 120, [])
    assert not au.settle(a, 123.9)
    assert au.settle(a, 124)
    assert a["phase"] == "between"


def test_sell_now():
    a = opened()
    refused("No bids yet.", au.sell, a, 101)
    bid(a, "e", 40)
    au.sell(a, 102)
    assert (a["phase"], a["at"]) == ("sold", 102)
    refused("Bidding is closed.", au.sell, a, 103)
    assert not au.settle(a, 103)
    assert a["sales"] == [{"prize": 1, "pid": "e", "amount": 40}]


def test_cancel_drops_the_bids_and_can_run_again():
    a = opened()
    bid(a, "e", 40)
    au.cancel(a, 102)
    assert (a["phase"], a["bids"], a["sales"], au.again(a)) == ("between", [], [], [1])
    refused("Bidding is closed.", au.cancel, a, 103)
    au.start(a, 1, 200)
    assert a["phase"] == "open" and au.lowest(a) == 10 and a["tried"] == [1]


def test_undo_gives_the_money_back():
    a = ready()
    sold(a, amount=40)
    assert au.spent(a, "e") == 40 and au.spent(a, "m") == 0
    au.undo(a, 1)
    assert (au.spent(a, "e"), au.again(a), a["phase"]) == (0, [1], "between")
    refused("Prize 1 is not sold.", au.undo, a, 1)


def test_undo_of_an_old_sale_leaves_the_open_prize_alone():
    a = ready()
    sold(a, amount=40)
    au.start(a, 2, 200)
    bid(a, "m", 30, now=201)
    au.undo(a, 1)
    assert (a["phase"], a["prize"], len(a["bids"]), au.again(a)) == ("open", 2, 1, [1])


def test_wake_gives_an_open_prize_a_full_clock():
    a = opened()
    bid(a, "e", 10, now=101)
    bid(a, "m", 20, now=102)
    au.wake(a, 500)
    assert a["closes_at"] == 508
    au.wake(a, 501)  # never shortens what is left
    assert a["closes_at"] == 509
    a["closes_at"] = 600
    au.wake(a, 501)
    assert a["closes_at"] == 600


def test_wake_leaves_a_closed_auction_alone():
    a = ready()
    before = dict(a)
    au.wake(a, 500)
    assert a == before


def test_a_long_fight_ends():
    """Two people raising the minimum at the last instant: the longest possible stall."""
    a = opened(now=0.0)
    t = 0.0
    while au.lowest(a) <= 1100:
        bid(a, "em"[len(a["bids"]) % 2], au.lowest(a), balance=1100, now=t)
        t = a["closes_at"] - 0.001
    au.settle(a, a["closes_at"])
    assert len(a["bids"]) == 29 and a["sales"][0]["amount"] == 1100
    assert a["closes_at"] < 240


def test_random_calls_never_overspend_or_sell_twice():
    rng = random.Random(20261229)
    bank = {"e": 700, "m": 400, "x": 150}
    a, t, done, sales_seen = au.new(), 0.0, set(), 0
    for _ in range(2000):
        t += rng.choice((0, 1, 3, 8, 25))
        pid = rng.choice(list(bank))
        near = rng.choice((a["prize"], au.upcoming(a) or 1, *(au.again(a) or [1]), rng.randint(0, 9)))
        call = rng.choice((
            lambda: au.set_prizes(a, rng.randint(0, 9)),
            lambda: au.show_rules(a),
            lambda: au.start(a, near, t),
            lambda: au.bid(a, pid, near, rng.choice((au.lowest(a), au.lowest(a) + 100, rng.randint(-5, 900))),
                           bank[pid] - au.spent(a, pid), t, str),
            lambda: au.bid(a, pid, a["prize"], au.lowest(a), bank[pid] - au.spent(a, pid), t, str),
            lambda: au.settle(a, t),
            lambda: au.sell(a, t),
            lambda: au.cancel(a, t),
            lambda: au.undo(a, near),
            lambda: au.wake(a, t),
        ))
        try:
            call()
        except au.Refused:
            pass
        else:
            done.add(a["phase"])
        sales_seen = max(sales_seen, len(a["sales"]))
        assert all(au.spent(a, p) <= bank[p] for p in bank)
        sold_prizes = [s["prize"] for s in a["sales"]]
        assert len(sold_prizes) == len(set(sold_prizes))
        assert json.loads(json.dumps(a)) == a  # saved to disk as it is
    assert done == {"setup", "rules", "between", "open", "sold", "passed"} and sales_seen > 2  # the run really got around


def test_undo_needs_a_prize_number():
    refused("Pick a prize to undo.", au.undo, ready(), None)
