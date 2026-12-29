"""Every rule line people see, held against the real server, so the words and the game can't disagree.

The lines come from running app/static/common.js, and the numbers in each line are read out of the sentence. A line that
matches no pattern below fails: a new or reworded rule needs its own test. Needs node, to run common.js; without it
the file is one failing test.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.content import CONTENT, MINUTES, NAME

from .test_night import auc, bid, ok, shop
from .test_rules import KEY, balance, edit, finish, live, send, solve  # noqa: F401  (live is a fixture)

NODE = shutil.which("node")
# common.js in an empty room: it only needs what /party.js would set, and somewhere to hang its wake-up listener
RUN = """
const vm = require("vm"), box = { document: { hidden: true, addEventListener() {} }, navigator: {}, ...JSON.parse(process.argv[2]) };
vm.createContext(box);
vm.runInContext(require("fs").readFileSync(process.argv[1], "utf8"), box);
process.stdout.write(vm.runInContext(`JSON.stringify({ LENGTH: [LENGTH], SCORING: SCORING.map(r => r.join("")),
  ...RULES, auction22: auctionRules(22), auction1: auctionRules(1), TEAM: [TEAM], GOLDEN: [GOLDEN] })`, box));
"""
COMMON = Path(__file__).resolve().parent.parent / "app" / "static" / "common.js"
PARTY_JS = json.dumps({"PARTY": NAME, "SITE": "party.example.com", "MINUTES": MINUTES, "COUNT": {g: len(CONTENT[g]) for g in ("trivia", "movies")}})
SHOWN = json.loads(subprocess.run([NODE, "-e", RUN, str(COMMON), PARTY_JS], capture_output=True, check=True, encoding="utf-8",
                                  creationflags=0x08000000 if sys.platform == "win32" else 0).stdout) if NODE else {}
LINES = [(section, line) for section, lines in SHOWN.items() for line in lines]

# Whole lines no server can keep or prove.
UNTESTED = {
    "Plan on about 85 minutes: three rounds of games, then the auction.":
        "how long a night takes: checked by the simulated nights (e2e/nights.py) and the real-time run",
    "Play fair. No looking things up and no calling out answers.": "only people can keep this",
    "One phone per person. No phone? Team up with someone who has one.": "only people can keep this",
}
# Parts of tested lines that the tests below leave alone.
UNTESTED_PARTS = {
    "You'll see each one in the room": "a host holds the prize up",
    "You'll see it in the room": "a host holds the prize up",
    "Plan on a little over a minute a prize": "how long a prize takes: the simulated nights and the real-time run",
    "It's play money, only good for tonight's prizes": "nothing here can be paid out",
    "Calling one out doesn't": "the hosts have to ignore a shout",
    "famous": "a matter of taste",
    # the test for this line only shows that nothing more can be bought
    "worth nothing": "that the final screens don't rank by leftover money: checked in e2e/screens.py and e2e/phones.py",
}

CHECKS = []  # (sections, pattern for the whole line, test)


def rule(sections, pattern):
    def add(check):
        CHECKS.append((sections.split(), pattern, check))
        return check
    return add


def num(word):
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
    return words.get(word.lower()) or int(word.replace(",", ""))


D = r"\$([\d,]+)"  # a dollar amount
N = r"(\w+)"  # a count, in digits or words


# ---- playing

def wait_until(p, then):
    """Time passes with every page open: phones ask for news often enough that nobody counts as gone."""
    while p.t < then:
        p.t = min(then, p.t + 10)
        for name in p.pids:
            p.state(name)


def reveal(p):
    if p.host()["phase"] == "open":
        ok(p, "reveal", force=True)


def question(p, game, answers):
    """One question. answers: name -> (right or not, seconds taken)."""
    p.open(game)
    right, opened = p.right(), p.t
    for name, (good, after) in sorted(answers.items(), key=lambda a: a[1][1]):
        wait_until(p, opened + after)
        r = p.answer(name, right if good else (right + 1) % 4, after)
        assert r.status_code == 200, r.text
    reveal(p)


def race(p, sheets):
    """One math race. sheets: name -> (right, wrong, seconds): the first `right` problems right, then `wrong` wrong ones."""
    p.open("math")
    opened = p.t
    answers = [x["answer"] for x in p.host()["problems"]]
    for name, (right, wrong, after) in sorted(sheets.items(), key=lambda a: a[1][2]):
        wait_until(p, opened + after)
        assert send(p, name, answers[:right] + [a + 1 for a in answers[right:right + wrong]], after).status_code == 200
    reveal(p)


def banks(p, names):
    return [balance(p, n) for n in names]


# ---- how to win

@rule("SCORING", rf"{D} to start\. Everyone gets it, whenever they join\. It's play money, only good for tonight's prizes\.")
def starting_money(p, section, start):
    start = num(start)
    p.join("Early")
    assert balance(p, "Early") == start
    p.open("trivia")
    p.join("Middle")
    assert balance(p, "Middle") == start
    ok(p, "reveal", force=True)
    shop(p, "Waiting")
    ok(p, "start", n=1)
    p.join("Late")
    assert banks(p, ("Early", "Middle", "Waiting", "Late")) == [start] * 4
    assert bid(p, "Late", start + 1).status_code == 409 and bid(p, "Late", start).status_code == 200


@rule("SCORING", rf"Get it right first\. A right answer is {D}, however long it took\. A wrong answer is {D}\.")
def right_and_wrong(p, section, right, wrong):
    names = ("A", "B", "C", "Slow", "Wrong")
    p.join(*names)
    for game, last in (("trivia", 9.9), ("movies", 19.9)):
        before = banks(p, names)
        question(p, game, {"A": (True, 1), "B": (True, 2), "C": (True, 3), "Slow": (True, last), "Wrong": (False, .5)})
        got = dict(zip(names, (now - then for now, then in zip(banks(p, names), before))))
        assert (got["Slow"], got["Wrong"]) == (num(right), num(wrong)), game


@rule("SCORING", rf"Then be fast\. The {N} fastest right answers on each question get {D} more\.")
def fastest_get_more(p, section, count, extra):
    count, extra = num(count), num(extra)
    names = [f"P{i}" for i in range(count + 2)]
    p.join(*names, "Wrong")
    for order in (names, names[::-1]):
        question(p, "trivia", {**{n: (True, i + 1) for i, n in enumerate(order)}, "Wrong": (False, .2)})
        got = [p.state(n)["earned"] for n in order]
        assert got == [got[-1] + extra] * count + [got[-1]] * 2


@rule("SCORING", rf"Math race: {D} for each problem you get right\.")
def math_per_problem(p, section, each):
    others = {"Zero": 0, "One": 1, "Seven": 7, "Twelve": 12}
    top = ("T1", "T2", "T3")  # they take the three round bonuses
    p.join(*top, *others)
    before = banks(p, others)
    race(p, {**{n: (15, 0, 30) for n in top}, **{n: (k, 15 - k, 40) for n, k in others.items()}})
    assert [now - then for now, then in zip(banks(p, others), before)] == [num(each) * k for k in others.values()]


def round_bonus(p, games, amounts):
    """Most right is the slowest, two tie on the number right, and the one with fewest is the fastest."""
    amounts = [num(a) for a in amounts]
    names = ("Most", "TieFast", "TieSlow", "Fewest", "One")
    p.join(*names)
    for game in games:
        before = banks(p, names)
        if game == "math":
            right = (15, 10, 10, 5, 1)
            race(p, {n: (k, 15 - k, t) for n, k, t in zip(names, right, (90, 40, 60, 20, 10))})
            got = [now - then for now, then in zip(banks(p, names), before)]
            each = got[-1]  # One is fifth: no bonus, so this is what a problem pays
            assert [g - each * k for g, k in zip(got, right)] == amounts + [0, 0], game
        else:
            for good in ((1, 1, 1, 1, 0), (1, 1, 1, 0, 0), (1, 0, 0, 0, 0)):  # Most 3, the tied two 2 each, Fewest 1, One 0
                question(p, game, {n: (bool(g), t) for n, g, t in zip(names, good, (9, 3, 6, 1, 2))})
            before = banks(p, names)
            finish(p)
            assert [now - then for now, then in zip(banks(p, names), before)] == amounts + [0, 0], game


@rule("SCORING", rf"Win the round\. The most right in each round gets {D}, then {D}, then {D}\. Time only breaks ties\.")
def bonus_every_round(p, section, *amounts):
    round_bonus(p, ("trivia", "movies", "math"), amounts)


@rule("SCORING GOLDEN", r"(?:Go for the gold\. )?Win the first round and your bear turns to solid gold for the rest of the night\.")
def first_round_wins_the_gold(p, section):
    p.join("Ann", "Bo")
    for name, head in (("Ann", "shark"), ("Bo", "yeti")):
        assert p.c.post("/api/bear", json={"pid": p.pids[name], "bear": head}).status_code == 200
    for game in ("lobby", "warmup", "trivia"):
        ok(p, "game", game=game)
        assert p.tv()["gold_up"], "the line is on the screens until the first round is won"
    question(p, "trivia", {"Ann": (True, 1), "Bo": (False, 2)})
    finish(p)
    bears = lambda: {r["name"]: r["bear"] for r in p.tv()["board"]}
    assert bears() == {"Ann": "gold/shark", "Bo": "yeti"}
    question(p, "movies", {"Ann": (False, 1), "Bo": (True, 2)})
    finish(p)
    assert not p.tv()["gold_up"] and bears() == {"Ann": "gold/shark", "Bo": "yeti"}, "winning a later round changes nothing"
    ok(p, "game", game="auction")
    assert bears()["Ann"] == "gold/shark"
    ok(p, "finish")
    assert bears()["Ann"] == "gold/shark", "to the end of the night"


@rule("SCORING", r"Spend it at the end\. Every dollar goes toward prizes in the auction\.")
def spend_it_all(p, section):
    p.join("Ann", "Bo")
    question(p, "trivia", {"Ann": (True, 1), "Bo": (False, 2)})
    finish(p)
    question(p, "movies", {"Ann": (True, 1), "Bo": (False, 2)})
    finish(p)
    race(p, {"Ann": (15, 0, 30), "Bo": (3, 0, 40)})
    assert p.host()["next_game"] == "auction"
    have = balance(p, "Ann")
    shop(p)
    ok(p, "start", n=1)
    assert bid(p, "Ann", have + 1).status_code == 409
    assert bid(p, "Ann", have).status_code == 200
    ok(p, "sell")
    assert balance(p, "Ann") == 0


@rule("SCORING", r"Keep this page open\. If your phone locks or dies, open the page again and type the same name\. Your money is still there\.")
def money_survives_a_dead_phone(p, section):
    p.join("Ann")
    question(p, "trivia", {"Ann": (True, 1)})
    have = balance(p, "Ann")
    p.t += 60
    assert balance(p, "Ann") == have, "the locked phone wakes up"
    p.t += 60  # and now it dies
    again = lambda **kw: p.c.post("/api/join", json={"name": "ann", **kw}).json()  # a phone that lost everything
    assert again()["ask"] == "Ann"
    p.pids["Ann"] = again(me=True)["pid"]
    assert balance(p, "Ann") == have


# ---- the games

@rule("warmup", rf"{N} practice question\. It pays nothing\.")
def practice(p, section, count):
    p.join("Ann", "Bo")
    start = banks(p, ("Ann", "Bo"))
    for _ in whole_round(p, "warmup", num(count)):
        assert p.answer("Ann", p.right()).status_code == 200
        reveal(p)
        assert p.state("Ann")["earned"] == 0
    assert banks(p, ("Ann", "Bo")) == start
    ok(p, "game", game="lobby")
    assert banks(p, ("Ann", "Bo")) == start


@rule("warmup trivia movies", r"Once you tap an answer, it's locked\. No changing it\.")
def answer_is_locked(p, section):
    p.join("ToRight", "ToWrong", "Thinking")
    p.open(section)
    right = p.right()
    wrong = (right + 1) % 4
    for name, first, second in (("ToRight", wrong, right), ("ToWrong", right, wrong)):
        p.answer(name, first, 1)
        p.answer(name, second, 1)
        assert p.state(name)["mine"] == first
    reveal(p)
    assert [p.state(n)["mine"] for n in ("ToRight", "ToWrong")] == [wrong, right]
    assert p.tv()["picks"][right] == 1 and p.tv()["picks"][wrong] == 1
    assert p.state("ToRight")["earned"] == 0
    assert (p.state("ToWrong")["earned"] > 0) == (section != "warmup")


@rule("warmup", r"Then look up: the answer is on the big screen\.")
def answer_on_the_big_screen(p, section):
    p.join("Ann", "Bo")
    p.open(section)
    assert "answer" not in p.tv()["question"]
    right = p.right()
    p.answer("Ann", right)
    reveal(p)
    assert p.tv()["question"]["answer"] == right


def whole_round(p, game, count):
    """Opens each question of a round in turn, and then there is no other."""
    for i in range(count):
        p.open(game)
        assert p.host()["phase"] == "open", f"there is no question {i + 1}"
        yield i
        reveal(p)
    ok(p, "next")
    assert p.host()["phase"] == "done", f"there are more than {count}"


@rule("trivia", rf"{N} questions, {N} seconds each\.")
def trivia_length(p, section, count, seconds):
    seconds = num(seconds)
    p.join("Ann")
    for i in whole_round(p, "trivia", num(count)):
        assert p.state("Ann")["limit"] == p.tv()["limit"] == seconds
        if i < 2:
            p.t += seconds - .1 if i == 0 else seconds + 4
            assert p.answer("Ann", 0, seconds).status_code == (200 if i == 0 else 409)


@rule("trivia movies", rf"A right answer is {D}\. The {N} fastest get {D} more\.")
def quiz_pay(p, section, right, count, extra):
    right, count, extra = num(right), num(count), num(extra)
    names = [f"P{i}" for i in range(count + 2)]
    p.join(*names, "Wrong")
    before = banks(p, names)
    question(p, section, {**{n: (True, i + 1) for i, n in enumerate(names)}, "Wrong": (False, .2)})
    assert [now - then for now, then in zip(banks(p, names), before)] == [right + extra] * count + [right] * 2
    assert p.state("Wrong")["earned"] == 0


@rule("trivia movies", rf"Most right at the end gets {D}, then {D}, then {D}\.")
def quiz_bonus(p, section, *amounts):
    round_bonus(p, (section,), amounts)


@rule("movies", rf"{N} famous scenes, {N} seconds each\. Name the movie\.")
def movie_scenes(p, section, count, seconds):
    movies = p.c.get("/api/key", headers=KEY).json()["movies"]
    p.join("Ann")
    clips = set()
    for i in whole_round(p, "movies", num(count)):
        clip, q = p.tv()["clip"], p.state("Ann")["question"]
        assert clip["end"] - clip["start"] == num(seconds)
        clips.add((clip["video"], clip["start"]))
        assert movies[i]["title"] in q["choices"] and q["choices"][movies[i]["answer"]] == movies[i]["title"]
    assert len(clips) == num(count)


@rule("movies", rf"You can answer during the clip and for {N} seconds after\.")
def answering_after_the_clip(p, section, after):
    p.join("During", "After", "Late")
    p.open("movies")
    opened, clip = p.t, p.tv()["clip"]
    end = clip["end"] - clip["start"] + num(after)
    assert p.state("During")["limit"] == end
    for name, at, status in (("During", .1, 200), ("After", end - .1, 200), ("Late", end + 4, 409)):
        wait_until(p, opened + at)
        assert p.answer(name, 0, at).status_code == status, name


@rule("math", rf"{N} multiplication problems in {N} minutes\. Everyone gets the same ones\.")
def math_sheet(p, section, count, minutes):
    seconds = num(minutes) * 60
    p.join("Ann", "Bo")
    p.open("math")
    opened = p.t
    p.join("Late")
    sheet = p.state("Ann")["problems"]
    assert len(sheet) == num(count)
    assert p.state("Bo")["problems"] == p.state("Late")["problems"] == sheet
    assert p.state("Ann")["limit"] == seconds
    wait_until(p, opened + seconds - 1)
    assert send(p, "Ann", [1], seconds - 1).status_code == 200
    wait_until(p, opened + seconds + 4)
    assert send(p, "Bo", [1], seconds).status_code == 409
    other = [i + 1 for i, x in enumerate(sheet) if not re.fullmatch(r"\d+ × \d+", x["text"])]
    assert not other, f"problem number {other} of the sheet is not a multiplication"  # the number only: questions are spoilers


@rule("math", rf"{D} for each one you get right\. A wrong answer costs nothing\.")
def wrong_costs_nothing(p, section, each):
    top = ("T1", "T2", "T3")  # they take the three round bonuses
    others = ("Clean", "Messy", "AllWrong")
    p.join(*top, *others)
    before = banks(p, others)
    race(p, {**{n: (15, 0, 30) for n in top}, "Clean": (3, 0, 40), "Messy": (3, 12, 41), "AllWrong": (0, 15, 42)})
    assert [now - then for now, then in zip(banks(p, others), before)] == [3 * num(each), 3 * num(each), 0]


@rule("math", r"Once you tap Next, that answer is locked\. You can't go back\.")
def math_answer_is_locked(p, section):
    p.join("Ann", "Bo")
    p.open("math")
    first, second = [x["answer"] for x in p.host()["problems"]][:2]
    send(p, "Ann", [first + 1], 1)
    send(p, "Ann", [first], 1)
    assert p.state("Ann")["mine"] == [first + 1], "the same answer sent again with another number"
    send(p, "Ann", [first, second], 2)
    assert p.state("Ann")["mine"][0] == first + 1, "a later send changed an answer already given"


@rule("math", rf"Most right gets {D}, then {D}, then {D}\. Time breaks ties\.")
def math_bonus(p, section, *amounts):
    round_bonus(p, ("math",), amounts)


# ---- the auction

def prizes(p, section, n):
    """The rules screen for n prizes, then each in turn. None starts by itself: the hosts have time to hold it up."""
    n = num(n)
    assert f"auction{n}" == section, "the line names another number of prizes than it was made with"
    shop(p, "Ann", prizes=n)
    assert p.state("Ann")["auction"]["prizes"] == n
    for k in range(1, n + 1):
        p.t += 600
        assert auc(p)["phase"] != "open" and auc(p)["next"] == k
        ok(p, "start", n=k)
        p.t += 600
    assert auc(p)["next"] is None and p.act("start", n=n + 1).status_code == 409


rule("auction22", rf"There are {N} prizes tonight\. You'll see each one in the room before we bid on it\. Plan on a little over a minute a prize\.")(prizes)
rule("auction1", rf"There is {N} prize tonight\. You'll see it in the room before we bid on it\.")(prizes)


@rule("auction22 auction1", r"The highest bid when the clock runs out wins, and only the winner pays\. You can win as many as you can pay for\.")
def highest_bid_wins(p, section):
    shop(p, "Ann", "Bo", prizes=20)
    ok(p, "start", n=1)
    for name, amount in (("Ann", 10), ("Bo", 20), ("Ann", 40)):
        assert bid(p, name, amount).status_code == 200
    assert auc(p)["sales"] == [], "not before the clock runs out"
    p.t = auc(p)["closes_at"]
    assert bid(p, "Bo", 90).status_code == 409
    assert [(s["name"], s["amount"]) for s in auc(p)["sales"]] == [("Ann", 40)]
    assert (p.state("Ann")["bank"], p.state("Bo")["bank"]) == (60, 100), "only the winner pays"
    for k in range(2, 8):  # the other $60, ten at a time
        ok(p, "start", n=k)
        assert bid(p, "Ann", 10).status_code == 200
        p.t = auc(p)["closes_at"]
    assert [s["name"] for s in auc(p)["sales"]] == ["Ann"] * 7 and balance(p, "Ann") == 0
    ok(p, "start", n=8)
    assert bid(p, "Ann", 10).status_code == 409


@rule("auction22 auction1", r"No take backs\. Once you tap Bid, it counts and you can't undo it\.")
def no_take_backs(p, section):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    assert bid(p, "Ann", 30).status_code == 200
    assert auc(p)["high"]["amount"] == 30, "it counts at once"
    assert bid(p, "Ann", 10).status_code == 409 and bid(p, "Ann", 0).status_code == 409
    for action in ("cancel", "undo"):  # the hosts' two ways back need the code
        assert p.c.post("/api/host/act", json={"action": action, "n": 1}).status_code == 401
    assert auc(p)["high"]["amount"] == 30
    p.t = auc(p)["closes_at"]
    assert balance(p, "Ann") == 70


@rule("auction22 auction1", r"You can't bid more than you have, and you can't give your money to someone else\.")
def only_your_own_money(p, section):
    shop(p, "Ann", "Bo")
    ok(p, "start", n=1)
    assert bid(p, "Ann", 101).status_code == 409
    # nothing a phone can send moves money: an extra "to" is ignored, a host correction needs the code, another's name is taken
    assert p.c.post("/api/bid", json={"pid": p.pids["Ann"], "prize": 1, "amount": 100, "to": p.pids["Bo"]}).status_code == 200
    n = p.state("Bo")["me"]["n"]
    assert p.c.post("/api/host/edit", json={"n": n, "name": "Bo", "money": 50}).status_code == 401
    assert p.c.post("/api/join", json={"name": "Bo", "was": p.pids["Ann"]}).status_code == 409
    ok(p, "sell")
    assert banks(p, ("Ann", "Bo")) == [0, 100]


@rule("auction22 auction1", rf"The first bid is {D} or more\. Raises get bigger as the price climbs\.")
def bids_and_raises(p, section, first):
    first = num(first)
    shop(p, "Ann", "Bo")
    edit(p, "Ann", money=5000)
    edit(p, "Bo", money=5000)
    ok(p, "start", n=1)
    assert bid(p, "Ann", first - 1).status_code == 409
    assert bid(p, "Ann", first).status_code == 200
    price, raises, names = first, [], ["Bo", "Ann"]
    while price < 2000:
        lowest = auc(p)["lowest"]
        assert bid(p, names[0], lowest - 1).status_code == 409
        assert bid(p, names[0], lowest).status_code == 200
        raises.append(lowest - price)
        price = lowest
        names.reverse()
    assert raises == sorted(raises) and raises[-1] > raises[0], raises


@rule("auction22 auction1", rf"You get {N} seconds to start the bidding\. After that, every bid puts the clock back to {N} seconds\.")
def every_bid_restarts_the_clock(p, section, to_start, after):
    to_start, after = num(to_start), num(after)
    shop(p, "Ann", "Bo")
    edit(p, "Ann", money=5000)
    edit(p, "Bo", money=5000)
    left = lambda: round(auc(p)["closes_at"] - p.t, 3)
    ok(p, "start", n=1)
    assert left() == to_start
    p.t += to_start - .5
    seconds = []
    for i in range(24):
        assert bid(p, ("Ann", "Bo")[i % 2], auc(p)["lowest"]).status_code == 200
        seconds.append(left())
        p.t += 1
    assert seconds == [after] * 24, seconds
    p.t = auc(p)["closes_at"]
    assert bid(p, "Ann", auc(p)["lowest"]).status_code == 409
    ok(p, "start", n=2)
    p.t += to_start
    assert bid(p, "Ann", 10).status_code == 409, "nobody started it in time"


@rule("auction22 auction1", r"Only bids on your phone count\. Calling one out doesn't\.")
def only_phone_bids(p, section):
    shop(p, "Ann")
    ok(p, "start", n=1)
    assert p.act("sell").status_code == 409, "a host has no way to sell to a shout"
    p.t = auc(p)["closes_at"]
    assert auc(p)["sales"] == [] and balance(p, "Ann") == 100
    ok(p, "start", n=2)
    assert bid(p, "Ann", 10).status_code == 200
    ok(p, "sell")
    assert [(s["name"], s["amount"]) for s in auc(p)["sales"]] == [("Ann", 10)]


@rule("auction22 auction1", r"If nobody bids, we move on\. That prize can come back later\.")
def nobody_bids(p, section):
    shop(p, "Ann", prizes=2)
    ok(p, "start", n=1)
    p.t = auc(p)["closes_at"]
    assert auc(p)["phase"] == "passed" and balance(p, "Ann") == 100
    p.t += 30
    assert (auc(p)["phase"], auc(p)["next"], auc(p)["again"]) == ("between", 2, [1])
    for prize in (2, 1):
        ok(p, "start", n=prize)
        assert bid(p, "Ann", 10).status_code == 200
        ok(p, "sell")
    assert [s["prize"] for s in auc(p)["sales"]] == [2, 1]


@rule("auction22 auction1", r"Money you don't spend is worth nothing after the last prize\.")
def nothing_left_to_buy(p, section):
    shop(p, "Ann", "Bo", prizes=1)
    ok(p, "start", n=1)
    assert bid(p, "Ann", 10).status_code == 200
    ok(p, "sell")
    assert (auc(p)["next"], auc(p)["again"]) == (None, [])
    for attempt in range(2):
        assert p.act("start", n=1).status_code == 409 and p.act("start", n=2).status_code == 409
        assert bid(p, "Bo", 100).status_code == 409
        ok(p, "finish")
        assert bid(p, "Bo", 100).status_code == 409
        ok(p, "game", game="auction")  # even back on the auction screen
    assert banks(p, ("Ann", "Bo")) == [90, 100]


# ---- one test a line

@pytest.mark.parametrize("section, line", LINES, ids=[f"{s}: {t}" for s, t in LINES])
def test_rule(section, line, request):
    if line in UNTESTED:
        pytest.skip(UNTESTED[line])
    found = [(check, m.groups()) for sections, pattern, check in CHECKS if section in sections and (m := re.fullmatch(pattern, line))]
    assert len(found) == 1, f"No test for this rule line ({section}): {line!r}. Write one, or change the line back."
    [(check, numbers)] = found
    check(request.getfixturevalue("live"), section, *numbers)


def test_nothing_listed_here_has_left_the_screens():
    """A rule taken off the screens, or reworded, takes its test or its entry above with it."""
    gone = [(s, pattern) for sections, pattern, _ in CHECKS for s in sections
            if not any(x == s and re.fullmatch(pattern, line) for x, line in LINES)]
    lines = [line for _, line in LINES]
    gone += [w for w in UNTESTED if w not in lines] + [part for part in UNTESTED_PARTS if not any(part in x for x in lines)]
    assert not gone


if not NODE:  # one failure that says so, never a green run that checked nothing
    del test_nothing_listed_here_has_left_the_screens

    def test_rule():
        pytest.fail("NOT TESTED: the rule lines people see. node is not on this machine, so app/static/common.js can't be run.")
