"""The live phone auction's rules. No HTTP and nothing about the games: the caller passes in the time and each balance.

The auction is one plain dict, so it saves to JSON with the rest of the state.
Phases: setup -> rules -> open -> sold or passed -> between -> open ...
"""
TIERS = (  # from this price: the smallest raise, and the two bigger jumps
    (600, 100, (200, 300)),
    (300, 50, (100, 200)),
    (100, 25, (50, 100)),
    (0, 10, (25, 50)),
)
MOST = 60  # prizes
SOLD_FOR, PASSED_FOR = 6, 4  # seconds the result stays up


class Refused(Exception):
    """The message is what the phone shows."""


def new():
    return {"prizes": 0, "phase": "setup", "prize": 0, "tried": [], "bids": [], "closes_at": 0, "at": 0, "sales": []}


def tier(price):
    return next(t for t in TIERS if price >= t[0])


def smallest_raise(price):
    return tier(price)[1]


def jumps(price):
    return tier(price)[2]


def clock(bids):
    """Seconds left after this many bids. The growing raises, not the clock, are what end a stall."""
    return 8 if bids else 20


def high(a):
    return a["bids"][-1]["amount"] if a["bids"] else 0


def lowest(a):
    return high(a) + smallest_raise(high(a))


def set_prizes(a, n):
    if n is None or not 1 <= n <= MOST:  # None is a blank box
        raise Refused(f"Pick 1 to {MOST} prizes.")
    top = max(a["tried"], default=0)
    if n < top:
        raise Refused(f"Prize {top} has already started. Pick {top} or more.")
    a["prizes"] = n


def show_rules(a):
    if not a["prizes"]:
        raise Refused("Enter how many prizes first.")
    if a["phase"] == "open":
        raise Refused("Bidding is still open.")
    a["phase"] = "rules"


def sold(a):
    return {s["prize"] for s in a["sales"]}


def upcoming(a):
    return next((n for n in range(1, a["prizes"] + 1) if n not in a["tried"]), None)


def again(a):
    """Prizes that were started and still have no owner."""
    busy = sold(a) | ({a["prize"]} if a["phase"] == "open" else set())
    return sorted(set(a["tried"]) - busy)


def start(a, prize, now):
    if a["phase"] == "setup":
        raise Refused("Show the auction rules first.")
    if a["phase"] == "open":
        raise Refused("Bidding is still open.")
    if prize is None:  # upcoming() is None too once every prize has been tried
        raise Refused("Pick a prize to start.")
    if prize != upcoming(a) and prize not in again(a):
        raise Refused(f"Prize {prize} can't be started now.")
    if prize not in a["tried"]:
        a["tried"].append(prize)
    a.update(phase="open", prize=prize, bids=[], closes_at=now + clock(0))


def need_open(a):
    if a["phase"] != "open":
        raise Refused("Bidding is closed.")


def bid(a, pid, prize, amount, balance, now, name_of):
    need_open(a)
    if prize != a["prize"] or now >= a["closes_at"]:
        raise Refused("Bidding is closed.")
    top = a["bids"][-1] if a["bids"] else None
    if top and top["pid"] == pid:
        if amount == top["amount"]:
            return  # a phone that lost the reply sends the same bid again
        raise Refused(f"You're winning at ${top['amount']:,}.")
    if amount < lowest(a):
        raise Refused(f"{name_of(top['pid'])} is at ${top['amount']:,} now." if top else f"Bid ${lowest(a):,} or more.")
    if amount > balance:
        raise Refused(f"You have ${balance:,}.")
    a["bids"].append({"pid": pid, "amount": amount})
    a["closes_at"] = now + clock(len(a["bids"]))


def close(a, when):
    """Bidding is over: the high bidder pays, or the prize is passed over."""
    if a["bids"]:
        a["sales"].append({"prize": a["prize"], **a["bids"][-1]})
    a.update(phase="sold" if a["bids"] else "passed", at=when)


def settle(a, now):
    """Do whatever the clock says is due. True when something changed."""
    if a["phase"] == "open" and now >= a["closes_at"]:
        close(a, a["closes_at"])
    elif (a["phase"] == "sold" and now >= a["at"] + SOLD_FOR) or (a["phase"] == "passed" and now >= a["at"] + PASSED_FOR):
        a["phase"] = "between"
    else:
        return False
    return True


def sell(a, now):
    need_open(a)
    if not a["bids"]:
        raise Refused("No bids yet.")
    close(a, min(now, a["closes_at"]))


def cancel(a, now):
    need_open(a)
    a.update(phase="between", bids=[])


def undo(a, prize):
    if prize is None:
        raise Refused("Pick a prize to undo.")
    if prize not in sold(a):
        raise Refused(f"Prize {prize} is not sold.")
    a["sales"] = [s for s in a["sales"] if s["prize"] != prize]
    if a["phase"] == "sold" and a["prize"] == prize:
        a["phase"] = "between"  # stop announcing a winner who no longer has it


def spent(a, pid):
    return sum(s["amount"] for s in a["sales"] if s["pid"] == pid)


def wake(a, now):
    """After a server restart nobody could bid, so an open prize gets at least a full clock again."""
    if a["phase"] == "open":
        a["closes_at"] = max(a["closes_at"], now + clock(len(a["bids"])))
