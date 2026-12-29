"""Whole nights with 11 made-up players against the real server, from joining to the last prize.

    python e2e/nights.py                  # every run, 20 nights each, on 2 processes
    python e2e/nights.py styles           # only the five bidding styles; `mixed` is the other six runs
    python e2e/nights.py --nights 100     # more nights
    python e2e/nights.py --replay 300007  # one night again, with its last steps if it fails

The requests go through the real app in memory (no port), and this script owns the clock.
After an answer or a bid (they move no money) the balances are read from the running app's own view functions;
after everything else, and on the phones, they are read through the requests.
Ledger keeps its own count from what was sent and the rules of the game; it imports nothing from app/.
A balance that differs stops the night. A missed target is only printed: nothing fails because of it.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import argparse
import importlib
import json
import os
import random
import sys
import tempfile
import time
import traceback
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "1225"

# ---- how guests play, numbers only
# How many of the guests got each question right (15 questions; later ones start the list again), and how fast the right answers came (deciles, seconds).
NORMAL = {"trivia": ([.75, .57, .31, .93, .83, .76, .45, .69, .61, .83, .59, .72, .52, .24, .41],
                     [.7, 2.0, 2.4, 2.6, 2.9, 3.2, 3.5, 3.8, 4.3, 5.3, 9.5]),
          "movies": ([.66, .52, .59, .41, .68, .71, .66, .86, .76, .93, .69, .52, 1.0, .83, .69],
                     [1.6, 2.6, 3.0, 3.5, 4.0, 4.5, 5.1, 5.8, 7.2, 10.5, 18.7])}
HARD = ([.62, .24, .38, .28, .38, .21, .28, .28, .34, .62, .24, .41, .07, .38, .18],  # a hard round
        [.1, .4, 1.9, 2.8, 3.3, 4.1, 4.8, 5.3, 6.1, 7.0, 9.5])
# 29 guests, shuffled: share right in trivia and movies, how slow (1 = typical), math right of 15, math seconds
PEOPLE = [(.8, .87, 1.45, 13, 170), (.67, .93, 1.02, 7, 73), (.47, .6, 1.04, 15, 83), (.67, .67, 1.17, 15, 94), (.6, .8, .97, 15, 90),
          (.73, .53, 1.22, 10, 111), (.47, .73, 1.24, 15, 50), (.4, .6, 1.2, 6, 220), (.53, .87, 1.01, 9, 94), (.6, .8, 1.17, 0, 63),
          (.67, .87, .78, 11, 75), (.8, .8, .7, 15, 42), (.33, .47, .63, 11, 40), (.33, .47, 1.59, 14, 156), (.33, .4, .92, 10, 91),
          (.67, .87, .88, 14, 95), (.8, .8, .74, 14, 149), (.53, .8, 1.09, 9, 85), (.67, .6, 1.16, 0, 48), (.47, .33, .77, 13, 88),
          (1.0, .73, .85, 15, 88), (.47, .8, .92, 14, 80), (.73, .6, .96, 9, 85), (.6, .33, .82, 13, 92), (.4, .6, 1.06, 9, 99),
          (.53, .67, .92, 9, 103), (.8, 1.0, 1.19, 13, 79), (.87, .93, .86, 14, 52), (.73, .73, 1.09, 9, 195)]

# ---- how people bid (assumed)
STYLES = ("even", "careful", "picky", "big spenders", "hoarders")
RUNS = ([(f"22 {s}", 22, "normal", s) for s in STYLES] + [(f"{n} mixed", n, "normal", "mixed") for n in (11, 18, 26, 30)]
        + [("22 easy", 22, "easy", "mixed"), ("22 hard", 22, "hard", "mixed")])

# ---- the rules
START, RIGHT, FAST, MATH, BONUS = 100, 20, 5, 10, (150, 100, 50)


def raise_at(price):
    """Smallest raise and the two bigger jumps."""
    return (10, (25, 50)) if price < 100 else (25, (50, 100)) if price < 300 else (50, (100, 200)) if price < 600 else (100, (200, 300))


def seconds_after(bids):
    return 8 if bids else 20


class Wrong(Exception):
    pass


def same(what, server, mine):
    if server != mine:
        raise Wrong(f"{what}: the server has {server!r}, my count has {mine!r}")


class Ledger:
    def __init__(self):
        self.players, self.fix = [], Counter()
        self.answers = {"trivia": {}, "movies": {}}  # game -> question -> name -> (right, hundredths of a second)
        self.revealed = {"trivia": set(), "movies": set()}
        self.void = {"trivia": set(), "movies": set()}
        self.paid_bonus = set()
        self.math, self.math_done = {}, False  # name -> (right, hundredths)
        self.cache = None  # earned(), until a step that can change it
        self.sales, self.bids, self.phase, self.prize, self.closes, self.at = {}, [], "setup", 0, 0.0, 0.0

    def round_bonus(self, rows):
        """rows: name -> (right, time). The most right wins; time only breaks ties; an exact tie shares the place."""
        keys = [(-n, t) for n, t in rows.values()]
        out = Counter()
        for name, (n, t) in rows.items():
            place = sum(k < (-n, t) for k in keys)
            if n and place < len(BONUS):
                out[name] = BONUS[place]
        return out

    def earned(self):
        """game -> name -> dollars it has paid."""
        if self.cache is None:
            self.cache = self.count()
        return self.cache

    def pay(self, game, q):
        """What one question pays each player who got it right: the fastest three, ties and all, get more."""
        given = self.answers[game][q]
        times = sorted(t for right, t in given.values() if right)
        return {name: RIGHT + FAST * (t <= times[:3][-1]) for name, (right, t) in given.items() if right}

    def rows(self, game):
        """name -> (right, time) for everyone who answered in this game."""
        if game == "math":
            return self.math
        total = {}
        for q, given in self.answers[game].items():
            for name, (right, t) in given.items():
                n, total_t = total.get(name, (0, 0))
                ok = right and q in self.revealed[game] and q not in self.void[game]
                total[name] = (n + ok, total_t + t * ok)
        return total

    def count(self):
        out = {}
        for game, questions in self.answers.items():
            out[game] = Counter()
            for q in questions:
                if q in self.revealed[game] and q not in self.void[game]:
                    out[game] += Counter(self.pay(game, q))
            if game in self.paid_bonus:
                out[game] += self.round_bonus(self.rows(game))
        out["math"] = Counter()
        if self.math_done:
            out["math"] = Counter({name: MATH * right for name, (right, _) in self.math.items()})
            out["math"] += self.round_bonus(self.math)
        return out

    def round_board(self, game):
        """name -> (dollars this round, number right, place), as the round's board should show it."""
        ranked, paid = self.rows(game), self.earned()[game]
        keys = [(-n, t) for n, t in ranked.values()]
        out = {name: (paid[name], n, 1 + sum(k < (-n, t) for k in keys)) for name, (n, t) in ranked.items()}
        return {name: out.get(name, (0, 0, len(ranked) + 1)) for name in self.players}

    def balance_board(self):
        """name -> (balance, place). Equal balances share the place."""
        money = self.money()
        return {name: (v, 1 + sum(x > v for x in money.values())) for name, v in money.items()}

    def handed(self):
        e = self.earned().values()
        return {n: START + sum(g[n] for g in e) + self.fix[n] for n in self.players}

    def worth(self, handed=None):
        """Can be below zero after a thrown-out question; the screens then show $0."""
        spent = Counter()
        for name, amount in self.sales.values():
            spent[name] += amount
        return {n: v - spent[n] for n, v in (handed or self.handed()).items()}

    def money(self):
        return {n: max(0, v) for n, v in self.worth().items()}

    # the auction
    def close(self, when):
        if self.bids:
            name, amount = self.bids[-1]
            if self.prize in self.sales:
                raise Wrong(f"prize {self.prize} sold twice")
            if amount > self.money()[name]:
                raise Wrong(f"{name} would pay ${amount} with ${self.money()[name]}")
            self.sales[self.prize] = (name, amount)
        self.phase, self.at = "sold" if self.bids else "passed", when

    def tick(self, now):
        if self.phase == "open" and now >= self.closes:
            self.close(self.closes)
        if self.phase == "sold" and now >= self.at + 6 or self.phase == "passed" and now >= self.at + 4:
            self.phase = "between"


class Night:
    def __init__(self, seed, data):
        run, _ = divmod(seed, 100000)
        _, self.prizes, self.level, style = RUNS[run]
        self.r = random.Random(seed)
        self.now = 1000.0
        time.time = lambda: self.now  # the server takes its clock from here, at import and after a restart
        os.environ.update(PARTY_DATA=data, PARTY_KEY=KEY)
        self.restart_server()
        self.log, self.hit = deque(maxlen=30), Counter()
        self.books = Ledger()
        names = [f"P{i}" for i in range(1, 12)]
        self.who = dict(zip(names, self.r.sample(PEOPLE, 11)))
        self.style = {n: self.r.choice(STYLES) if style == "mixed" else style for n in names}
        if style == "hoarders":  # four people sit on their money, the rest spread it
            self.style = {n: "hoarders" if i < 4 else "even" for i, n in enumerate(names)}
        self.late = self.r.sample(names, self.r.choice((0, 1, 1, 2)))
        self.arrive = {n: self.r.choice(("trivia", "movies", "math", "auction", "bidding")) for n in self.late}
        self.join_prize = self.r.randrange(1, max(2, self.prizes // 2))  # for someone who turns up mid-bid
        self.pid, self.quiet, self.twins = {}, set(), ()
        self.seen = {}  # phone ID -> when the server last heard from it
        self.screen, self.open, self.reveal = "lobby", False, None  # what every screen should be showing
        self.short_at = self.r.randrange(30)  # the quiz question after which someone is left showing $0 but short
        self.order = []  # prizes in the order their bidding ended

    # ---- talking to the server

    def restart_server(self):
        import app.main
        self.m = m = importlib.reload(app.main)  # reads this night's data folder again, as a restarted server would
        # shortcut: disk writes are kept in memory and written out only for a restart (antivirus makes each one 5 ms);
        # tests/test_rules.py covers the real write.
        m.save = lambda: setattr(self, "saved", json.dumps(m.S))
        # The one middleware only sets a cache header. Without it every handler runs straight through, with no event loop.
        m.app.user_middleware.clear()

    async def asgi(self, scope, body):
        got = {"status": 0, "body": b""}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            got["status"] = message.get("status", got["status"])
            got["body"] += message.get("body", b"")

        await self.m.app(scope, receive, send)
        return got["status"], json.loads(got["body"])

    def send(self, method, path, want=200, json_=None, params=None):
        """One request through the whole app, without the cost of a client library."""
        body = json.dumps(json_).encode() if json_ is not None else b""
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": urlencode(params or {}).encode(), "root_path": "",
                 "headers": [(b"x-key", KEY.encode()), (b"content-type", b"application/json")], "server": ("t", 80), "client": ("t", 1)}
        try:
            self.asgi(scope, body).send(None)
            raise RuntimeError(f"{path} waited for something; it needs an event loop now")
        except StopIteration as done:
            status, out = done.value
        told = {k: f"{len(v)} given" if k == "answers" else v for k, v in (json_ or {}).items()}  # no math answers on screen
        if method == "POST":
            self.log.append(f"t={self.now:.2f} {path} {told} -> {status}" + (f" {out['detail']}" if status != 200 else ""))
        same(f"status of {path} {told}", status, want)
        phone = (json_ or params or {}).get("pid") or out.get("pid") if isinstance(out, dict) else None
        if phone and (status == 200 or path == "/api/bid"):  # a refused bid still shows the phone is there
            self.seen[phone] = self.now
        return out

    def all_in(self, finished):
        """The answer goes up once someone has finished and nobody else is still here: silent 25 s is gone."""
        return bool(finished) and all(n in finished or self.now - self.seen[pid] >= 25 for n, pid in self.pid.items())

    def act(self, action, **kw):
        """A host's tap. The ledger is brought up to date before this is called."""
        if action in ("game", "next"):
            self.reveal = None
        if action == "game":  # a round left early pays its bonus once the hosts are on something else
            self.books.paid_bonus |= {g for g, qs in self.books.revealed.items() if qs and g != kw["game"]}
            self.screen, self.open = kw["game"], False
        if action == "finish":
            self.screen = "final"
        self.send("POST", "/api/host/act", json_={"action": action, **kw})
        self.check()

    def same_sales(self, what, auction):
        same(f"{what} sales", sorted((s["prize"], s["name"], s["amount"]) for s in auction["sales"]),
             sorted((p, *v) for p, v in self.books.sales.items()))

    def same_row(self, what, row, name):
        """A board row: the round's while a game is on, else the balances."""
        b = self.books
        if self.screen in b.answers or self.screen == "math":
            same(what, (row["score"], row["right"], row["place"]), b.round_board(self.screen)[name])
        else:
            same(what, (row["score"], row["place"]), b.balance_board()[name])

    def phone(self, name):
        """This phone asks for news: balance, prizes won, place, and what the last question paid it."""
        s = self.send("GET", "/api/state", params={"pid": self.pid[name]})
        b = self.books
        b.tick(self.now)
        same(f"{name}'s phone screen", s["game"], self.screen)
        same(f"{name}'s phone balance", s["bank"], b.money()[name])
        same(f"{name}'s phone prizes", sorted((w["prize"], w["amount"]) for w in s["won"]),
             sorted((p, a) for p, (n, a) in b.sales.items() if n == name))
        if self.screen in ("auction", "final"):
            self.same_sales(f"{name}'s phone", s["auction"])
        if self.screen != "warmup":
            same(f"{name}'s phone shows a place", "standing" in s, not self.open)
            if not self.open:
                self.same_row(f"{name}'s phone place", s["standing"], name)
            earned = None
            if self.reveal:
                game, q = self.reveal
                if name in b.answers[game][q]:
                    earned = 0 if q in b.void[game] else b.pay(game, q).get(name, 0)
            same(f"{name}'s phone +$", s.get("earned"), earned)

    def tv(self):
        """The big screen: the board, the sales and the high bid."""
        t = self.send("GET", "/api/tv")
        b = self.books
        b.tick(self.now)
        same("big screen", t["game"], self.screen)
        if not self.open:
            same("big screen names", sorted(r["name"] for r in t["board"]), sorted(b.players))
            for row in t["board"]:
                self.same_row(f"big screen row for {row['name']}", row, row["name"])
        same("big screen has the sales", "auction" in t, self.screen in ("auction", "final"))
        if a := t.get("auction"):
            self.same_sales("big screen", a)
            if a["phase"] == "open":
                same("big screen high bid", a["high"] and (a["high"]["name"], a["high"]["amount"]), b.bids[-1] if b.bids else None)

    def phones(self):
        for name in self.pid:
            if name not in self.quiet:
                self.phone(name)

    def shown(self):
        """What /api/host would say, without the cost of the request."""
        m = self.m
        m.auto_reveal()
        m.settle()
        money, game = m.paid(), m.S["game"]
        h = {"game": game, "players": m.board(money)}
        if game in m.S["games"]:
            h["phase"] = m.S["games"][game]["phase"]
        if game in ("auction", "final"):
            h["auction"] = m.auction_view(money)
        return h

    def check(self, quick=False):
        """After every step: every balance, the sales, the bidding, and that the money adds up."""
        b = self.books
        b.tick(self.now)
        if not quick:  # an unrevealed answer or a bid changes nothing earned
            b.cache = None
        h = self.shown() if quick else self.send("GET", "/api/host")
        handed = b.handed()
        worth = b.worth(handed)
        mine = {n: max(0, v) for n, v in worth.items()}
        same("screen", h["game"], self.screen)
        shown = {p["name"]: p["score"] for p in h["players"]}
        same("balances", shown, mine)
        same("places", {p["name"]: p["place"] for p in h["players"]},
             {n: 1 + sum(x > v for x in mine.values()) for n, v in mine.items()})
        if any(v < 0 for v in shown.values()):
            raise Wrong(f"a balance below zero: {shown}")
        sales = []
        same("host has the sales", "auction" in h, self.screen in ("auction", "final"))
        if a := h.get("auction"):
            sales = [(s["prize"], s["name"], s["amount"]) for s in a["sales"]]
            if len({s[0] for s in sales}) != len(sales):
                raise Wrong(f"a prize sold twice: {sales}")
            same("sales", sorted(sales), sorted((p, *v) for p, v in b.sales.items()))
            same("room total", a["room"], sum(mine.values()))
            if h["game"] == "auction":
                same("auction phase", a["phase"], b.phase)
                if b.phase == "open":
                    top = b.bids[-1][1] if b.bids else 0
                    step, jumps = raise_at(top)
                    same("high bid", a["high"] and (a["high"]["name"], a["high"]["amount"]), b.bids[-1] if b.bids else None)
                    same("smallest bid and jumps", (a["lowest"], a["jumps"]), (top + step, [top + j for j in jumps]))
                    same("seconds left", round(a["closes_at"] - self.now, 3), round(b.closes - self.now, 3))
            short = sum(-v for v in worth.values() if v < 0)
            same("handed out = spent + left", sum(handed.values()) + short, sum(s[2] for s in sales) + sum(shown.values()))
        return h

    def join(self, name):
        self.pid[name] = self.send("POST", "/api/join", json_={"name": name})["pid"]
        self.books.players.append(name)
        self.check()

    def arrivals(self, when):
        for name in self.late:
            if self.arrive[name] == when and name not in self.pid:
                self.join(name)
                self.hit["joined late"] += 1

    def go_quiet(self):
        """A phone drops out for a while, or one that did comes back."""
        if self.quiet and self.r.random() < .3:
            name = self.quiet.pop()
            self.phone(name)
            self.hit["quiet phone came back"] += 1
        elif not self.quiet and self.pid and self.r.random() < .04:
            self.quiet.add(self.r.choice([n for n in self.pid if n not in self.twins]))

    def edit(self, name, money, refused=False):
        """A host's dollar correction. Someone who shows $0 but is really short gets all of a top-up."""
        b = self.books
        n = next(p["n"] for p in self.send("GET", "/api/host")["players"] if p["name"] == name)
        worth = b.worth()[name]
        self.send("POST", "/api/host/edit", 409 if refused else 200, json_={"n": n, "name": name, "money": money})
        if not refused:
            b.fix[name] += money - (min(0, worth) if money > 0 else 0)
            if money > 0 and worth < 0:
                self.hit["short player topped up"] += 1
        self.check()

    def correct(self, chance):
        """A host adds or takes money."""
        if self.r.random() >= chance:
            return
        b = self.books
        name = self.r.choice(list(self.pid))
        worth = b.worth()[name]
        held = b.bids[-1][1] if b.phase == "open" and b.bids and b.bids[-1][0] == name else 0
        money = self.r.choice((5, 20, 50, -5, -20, -50, -(worth - held), -(worth - held) - 10))
        refused = money < 0 and worth + money < held
        self.edit(name, money, refused)
        self.hit["correction refused" if refused else "balance corrected"] += 1

    def leave_short(self, game, q):
        """Take all of someone's money, throw out a question they were paid for, top them up, then put it all back."""
        b = self.books
        right = [n for n, (ok, _) in b.answers[game][q].items() if ok]
        if not right or q in b.void[game]:
            return False
        name = self.r.choice(right)
        had = b.worth()[name]
        if had < 0:
            return False
        self.edit(name, -had)
        b.void[game].add(q)
        self.act("void")
        if b.worth()[name] >= 0:
            raise Wrong(f"{name} was meant to be short and is not")
        self.phone(name)
        self.edit(name, 40)
        self.phone(name)
        b.void[game].discard(q)
        self.act("count")
        self.edit(name, had - b.worth()[name])
        return True

    def restart(self):
        """The server goes down and comes back from what it saved. An open prize gets at least a full clock again."""
        b = self.books
        with open(os.path.join(os.environ["PARTY_DATA"], "state.json"), "w") as f:
            f.write(self.saved)
        self.restart_server()
        self.seen = dict.fromkeys(self.pid.values(), self.now)  # it counts everyone as just heard from
        b.closes = max(b.closes, self.now + seconds_after(len(b.bids)))
        self.check()
        self.phones()

    # ---- the games

    def quiz(self, game, q, per_question):
        b, start_of_slot = self.books, self.now
        self.act("next", game="")
        self.open = True
        opens = self.send("GET", "/api/host")["opens_at"]
        self.now = opens
        right = self.key[game][q]["answer"]
        live = [n for n in self.pid if n not in self.quiet]
        for name in live:
            self.phone(name)
        hard = self.level == "hard" and game == "trivia"
        rates, deciles = HARD if hard else NORMAL[game]
        limit = 20 if game == "movies" else 10
        picks = {}
        for name in live:
            if self.r.random() < .02:  # looked away
                continue
            trivia, movies, slow, _, _ = self.who[name]
            own = trivia - .61 if game == "trivia" else movies - .70
            ok = self.r.random() < min(.98, max(.02, rates[q % len(rates)] + own))
            if not ok and self.level == "easy":
                ok = self.r.random() < .5
            x = self.r.random() * 10
            t = deciles[int(x)] + (deciles[min(10, int(x) + 1)] - deciles[int(x)]) * (x % 1)
            picks[name] = (round(min(limit - .1, max(.3, t * slow)) * 100), ok)
        fast = sorted((cs, name) for name, (cs, ok) in picks.items() if ok)
        if len(fast) >= 4 and self.r.random() < .3:  # two share third fastest, to the hundredth
            picks[fast[3][1]] = (fast[2][0], True)
        if len(self.twins) == 2 and set(self.twins) <= set(live):  # these two do exactly the same all round
            first, second = self.twins
            picks.pop(second, None)
            if first in picks:
                picks[second] = picks[first]
        given = b.answers[game].setdefault(q, {})
        # each answer reaches the server 0 to 2 s after its stopwatch time; it forgives up to 5 s, so the stopwatch counts
        for arrives, name, cs, ok in sorted((cs + self.r.randrange(201), name, cs, ok) for name, (cs, ok) in picks.items()):
            self.now = opens + arrives / 100
            choices = len(self.key[game][q]["choices"])
            choice = right if ok else (right + self.r.randrange(1, choices)) % choices
            self.send("POST", "/api/answer", json_={"pid": self.pid[name], "game": game, "q": q, "choice": choice, "t": cs / 100})
            given[name] = (ok, cs)
            if self.all_in(given):
                b.revealed[game].add(q)
            done = q in b.revealed[game]
            same("phase", self.check(quick=not done)["phase"], "revealed" if done else "open")
        if q not in b.revealed[game]:
            self.now = opens + limit + 3.1
            b.revealed[game].add(q)
            same("phase", self.check()["phase"], "revealed")
        self.open, self.reveal = False, (game, q)
        if self.r.random() < .025:
            b.void[game].add(q)
            self.act("void")
            self.hit["question thrown out"] += 1
            if self.r.random() < .25:
                b.void[game].discard(q)
                self.act("count")
        self.phones()
        self.tv()
        if self.asked >= self.short_at and self.leave_short(game, q):
            self.short_at = 99
        self.asked += 1
        self.correct(.02)
        self.now = max(self.now, start_of_slot + per_question)

    def pick_twins(self, column):
        """In about half the rounds someone copies the best player, so two tie for a place that pays."""
        self.twins = ()
        here = [n for n in self.pid if n not in self.quiet]
        if self.r.random() < .5:
            best = max(here, key=lambda n: self.who[n][column])
            self.twins = (best, self.r.choice([n for n in here if n != best]))
            self.hit["round with two identical players"] += 1

    def quiz_round(self, game, per_question):
        self.act("game", game=game)
        count = len(self.key[game])
        self.pick_twins(("trivia", "movies").index(game))
        cut = self.r.randrange(5, count) if self.r.random() < .06 else count
        for q in range(count):
            if q == cut:
                self.hit["round ended early"] += 1
                return  # the hosts move on; the bonus is paid then
            if q == count // 2:
                self.arrivals(game)
            self.go_quiet()
            self.quiz(game, q, per_question)
        self.books.paid_bonus.add(game)
        self.act("next")
        self.phones()
        self.tv()

    def math_race(self):
        b = self.books
        self.act("game", game="math")
        self.twins = ()
        self.arrivals("math")
        self.act("next")
        self.open = True
        opens = self.send("GET", "/api/host")["opens_at"]
        self.now = opens
        live = [n for n in self.pid if n not in self.quiet]
        for name in live:
            self.phone(name)
        right = [p["answer"] for p in self.key["math"]]
        sends = {}
        for name in live:
            _, _, _, good, secs = self.who[name]
            done = 10 if secs >= 220 else len(right)
            total = min(235.0, secs * self.r.uniform(.9, 1.1))
            goods = set(self.r.sample(range(done), min(good, done)))
            values = [right[i] if i in goods else right[i] + 1 for i in range(done)]
            sends[name] = [(round(total * part / done * 100), values[:part]) for part in (done // 2, done)]
        if self.r.random() < .6:  # two identical results at the top
            best = max(live, key=lambda n: (self.who[n][3], -self.who[n][4]))
            sends[self.r.choice([n for n in live if n != best])] = sends[best]
            self.hit["math with two identical results"] += 1
        early = self.r.uniform(60, 150) if self.r.random() < .06 else None
        unfinished, finished, asked = set(live), set(), opens
        for arrives, cs, name, values in sorted((cs + self.r.randrange(201), cs, n, v) for n, c in sends.items() for cs, v in c):
            if early and arrives / 100 > early:
                break
            while opens + arrives / 100 - asked > 20:  # anyone still working has a phone that keeps asking for news
                asked = self.now = asked + 20
                for other in sorted(unfinished):
                    self.send("GET", "/api/state", params={"pid": self.pid[other]})
            self.now = opens + arrives / 100
            if len(values) == len(right):
                unfinished.discard(name)
                finished.add(name)
            self.send("POST", "/api/math", json_={"pid": self.pid[name], "answers": values, "t": cs / 100})
            b.math[name] = (sum(v == a for v, a in zip(values, right)), cs)
            b.math_done = self.all_in(finished)
            self.open = not b.math_done
            same("math phase", self.check(quick=not b.math_done)["phase"], "done" if b.math_done else "open")
        if not b.math_done:
            b.math_done, self.open = True, False
            if early:
                self.now = max(self.now, opens + early)
                self.hit["round ended early"] += 1
                self.act("reveal", force=True)
            else:
                self.now = opens + 243.1
                same("math phase", self.check()["phase"], "done")
        self.phones()
        self.tv()
        if self.r.random() < .15:  # a phone died mid-race and the hosts type the result in
            name = self.r.choice(live)
            n = next(p["n"] for p in self.send("GET", "/api/host")["players"] if p["name"] == name)
            fixed = (self.r.randrange(8, 16), self.r.randrange(60, 200) * 100)
            worth, held = b.worth()[name], b.math.get(name)
            b.math[name], b.cache = fixed, None
            refused = b.worth()[name] < min(worth, 0)
            self.send("POST", "/api/host/edit", 409 if refused else 200,
                      json_={"n": n, "name": name, "money": 0, "right": fixed[0], "t": fixed[1] / 100})
            if refused:
                b.math[name], b.cache = held, None
            self.hit["math result typed in"] += 1
            self.check()
            self.tv()

    # ---- the auction

    def caps(self, k, taste, wanted, mood):
        """The most each player is ready to pay for this prize, with k prizes left including it.
        taste: per player, how much they like this prize, then each one still to come."""
        b = self.books.money()
        room = max(sum(b.values()), 1)
        out = {}
        for n in self.pid:
            mine = taste[n]
            fair = mood[n] * b[n] / max(1, k * b[n] / room) * mine[0] / (sum(mine) / len(mine))
            style = self.style[n]
            c = fair
            if style == "careful":
                c = .6 * fair
            elif style == "big spenders":
                c = max(fair * 1.6, b[n] * self.r.uniform(.2, .9) * (mine[0] > .8 * sum(mine) / len(mine)))
            elif style == "picky":
                c = max(fair * 2, b[n] * self.r.uniform(.35, .8)) if n in wanted else b[n] * .08
            elif style == "hoarders":
                c = fair * .35
            if k <= 3 and style != "careful":
                c = max(c, b[n] * self.r.uniform(.4, 1))
            out[n] = min(c, b[n])
        return out

    def place_bid(self, name, amount):
        b = self.books
        body = {"pid": self.pid[name], "prize": b.prize, "amount": amount}
        self.send("POST", "/api/bid", json_=body)
        b.bids.append((name, amount))
        b.closes = self.now + seconds_after(len(b.bids))
        self.check(quick=True)
        if self.r.random() < .03:
            self.send("POST", "/api/bid", json_=body)
            self.hit["same bid sent twice"] += 1
            self.check(quick=True)

    def someone(self, amount):
        """A phone that doesn't hold the high bid and could pay this much, so money can't be why it's refused."""
        b, money = self.books, self.books.money()
        able = [n for n in self.pid if n not in self.quiet and (not b.bids or n != b.bids[-1][0]) and money[n] >= amount]
        return self.r.choice(able) if able else None

    def refused_bid(self, what, name, amount, prize=None):
        """A bid the rules turn down. The caller checks that nothing moved."""
        out = self.send("POST", "/api/bid", 409, json_={"pid": self.pid[name], "prize": prize or self.books.prize, "amount": amount})
        self.hit[what] += 1
        return out["detail"]

    def bad_bids(self):
        b = self.books
        top = b.bids[-1][1] if b.bids else 0
        need = top + raise_at(top)[0]
        low = self.r.choice((top + 1, need - 1)) if b.bids else self.r.randrange(1, 10)
        if name := self.someone(low):
            self.refused_bid("under the smallest raise, refused", name, low)
        if name := self.someone(need):
            other = b.prize + 1 if b.prize == 1 else b.prize + self.r.choice((-1, 1))
            self.refused_bid("wrong prize number, refused", name, need, other)
        if b.bids and (name := self.someone(top)):
            why = self.refused_bid("old price refused", name, top)
            if f"${top:,}" not in why:
                raise Wrong(f"the refusal of an old price does not name ${top:,}: {why!r}")
        money = b.money()
        name = self.r.choice([n for n in self.pid if not b.bids or n != b.bids[-1][0]])
        self.refused_bid("overspending refused", name, max(money[name] + 1, need))
        self.check(quick=True)

    def squeeze_high_bidder(self):
        """A host takes money from whoever is winning: all they aren't bidding works, one dollar more is refused."""
        b = self.books
        name, held = b.bids[-1]
        spare = b.worth()[name] - held
        self.edit(name, -(spare + 1), refused=True)
        self.edit(name, -spare)
        self.edit(name, spare)
        self.hit["high bidder corrected"] += 1

    def one_prize(self, prize, cap, stallers):
        """Bidding on one prize. Returns seconds of bidding, or None when the host cancels it."""
        b = self.books
        b.phase, b.prize, b.bids, b.closes = "open", prize, [], self.now + seconds_after(0)
        self.act("start", n=prize)
        began = self.now
        cancel_after = self.r.randrange(0, 4) if self.r.random() < .04 else None
        sell_after = self.r.randrange(1, 6) if self.r.random() < .04 else None
        restart_after = self.r.randrange(0, 5) if self.r.random() < .04 else None
        restart_at_zero = self.r.random() < .04
        bad_after = self.r.randrange(0, 3)
        squeeze_after = self.r.randrange(1, 4) if self.r.random() < .15 else None
        while True:
            count = len(b.bids)
            top = b.bids[-1][1] if b.bids else 0
            need = top + raise_at(top)[0]
            if bad_after is not None and count >= bad_after:
                bad_after = None
                self.bad_bids()
            if count == squeeze_after:
                squeeze_after = None
                self.squeeze_high_bidder()
            newcomer = next((n for n in self.late if self.arrive[n] == "bidding" and n not in self.pid), None)
            if newcomer and prize >= self.join_prize and need <= START:
                self.join(newcomer)
                cap[newcomer] = START
                self.place_bid(newcomer, need)
                self.hit["joined mid-bid and bid"] += 1
                continue
            if count == restart_after:
                restart_after = None
                self.now += self.r.uniform(.5, 2)
                if self.now < b.closes:
                    down = self.r.uniform(0, 30)
                    self.now += down
                    began += down  # an outage is not bidding time
                    self.restart()
                    self.hit["server restarted mid-bid"] += 1
            if count == cancel_after:
                b.phase, b.bids = "between", []
                self.act("cancel")
                self.hit["prize cancelled"] += 1
                return None
            if count == sell_after:
                self.now += .2
                if self.now < b.closes:
                    b.close(self.now)
                    self.act("sell")
                    self.hit["sold by the host"] += 1
                    return self.now - began
            money = b.money()
            window = seconds_after(count)
            wait, who = None, None
            for n in self.pid:
                if n in self.quiet or (b.bids and b.bids[-1][0] == n) or money[n] < need or cap[n] < need:
                    continue
                if n in stallers:
                    w = window - self.r.uniform(.6, 1.8)
                elif self.r.random() < .93:
                    w = min(window - .4, .9 + self.r.lognormvariate(.6, .6))
                else:
                    continue
                if wait is None or w < wait:
                    wait, who = w, n
            if who is None or self.now + wait >= b.closes:
                if restart_at_zero:  # down as the clock ran out, before any screen saw it
                    restart_at_zero = False
                    down = self.r.uniform(.01, 3)
                    self.now = b.closes + down
                    began += down
                    self.restart()
                    self.hit["server restarted just after zero"] += 1
                    continue
                break
            self.now += max(wait, .8) if self.now + max(wait, .8) < b.closes else wait
            amount = need
            x = self.r.random()
            if who not in stallers and x > .65:
                amount = top + (25 if x <= .9 else 50) if not b.bids else top + raise_at(top)[1][x > .9]
            self.place_bid(who, amount if amount <= cap[who] else need)
            if self.r.random() < .1:
                self.tv()
        took = b.closes - began
        self.now = b.closes + self.r.choice((0, self.r.uniform(0, 1.9), self.r.uniform(0, 1.9), self.r.uniform(2, 8)))
        top = b.bids[-1][1] if b.bids else 0
        need = top + raise_at(top)[0]
        if name := self.someone(need):  # the first thing the server hears after zero
            self.refused_bid("late bid refused", name, need)
        self.check()
        return took

    def auction(self):
        b = self.books
        self.act("game", game="auction")
        self.act("prizes", n=self.prizes)
        b.phase = "rules"
        self.act("rules")
        self.arrivals("auction")
        self.now += 120  # reading the rules
        room = self.check()["auction"]["room"]
        self.phones()
        names = list(self.who)  # someone may still be on the way
        lots = [{n: self.r.lognormvariate(0, .6) * common for n in names}
                for common in (self.r.lognormvariate(0, .5) for _ in range(self.prizes))]
        want = {n: set(sorted(range(self.prizes), key=lambda i: -lots[i][n])[:4]) for n in names}
        mood = {n: self.r.uniform(.7, 1.2) for n in names}
        stallers = self.r.sample(names, self.r.randrange(5))  # a list: a set's order changes from run to run
        show, longest, again = 0.0, 0.0, []
        queue = list(range(1, self.prizes + 1))
        while queue or again:
            rerun = not queue
            prize = again.pop(0) if rerun else queue.pop(0)
            self.go_quiet()
            self.now += 30  # the hosts hold it up
            show += 30
            taste = {n: [lots[prize - 1][n]] + [lots[i][n] for i in range(prize, self.prizes)] for n in names}
            left = len(queue) + len(again) + 1
            cap = self.caps(left, taste, {n for n in names if prize - 1 in want[n]}, mood)
            for n in [n for n in stallers if n in self.pid]:
                money = b.money()
                cap[n] = max(cap[n], min(money[n], sum(money.values()) / left * self.r.uniform(.8, 1.6)))
            began = self.now
            took = self.one_prize(prize, cap, stallers)
            if took is None:
                show += self.now - began
                again.insert(0, prize)
                continue
            show += took
            longest = max(longest, took)
            self.order = [p for p in self.order if p != prize] + [prize]
            self.phones()
            self.tv()
            if prize not in b.sales and not rerun:  # nobody bid: it gets one more go at the end
                again.append(prize)
            if b.sales and self.r.random() < .03:
                back = self.r.choice(list(b.sales))
                del b.sales[back]
                self.order.remove(back)
                if b.phase == "sold" and b.prize == back:
                    b.phase = "between"
                self.act("undo", n=back)
                self.hit["sale undone and run again"] += 1
                self.phones()
                again.append(back)
            self.correct(.03)
        self.now += 6
        self.act("finish")
        self.quiet.clear()
        self.phones()
        self.tv()
        return room, show / 60, longest

    def play(self):
        for name in self.who:
            if name not in self.late:
                self.join(name)
        self.key = self.send("GET", "/api/key")
        began, self.asked = self.now, 0
        self.act("game", game="warmup")
        self.act("next")
        opens = self.send("GET", "/api/host")["opens_at"]
        for name, pid in self.pid.items():  # everyone tries the practice question: it must pay nothing
            self.now = opens + 1
            self.send("POST", "/api/answer", json_={"pid": pid, "game": "warmup", "q": 0, "choice": self.key["warmup"][0]["answer"], "t": 1})
        self.check()
        self.now = opens + 45
        self.quiz_round("trivia", 45)
        self.quiz_round("movies", 55)
        self.math_race()
        games = (self.now - began) / 60
        room, auction, longest = self.auction()
        b = self.books
        left = sum(b.money().values())
        spent = sum(a for _, a in b.sales.values())
        last5 = sum(b.sales.get(p, (None, 0))[1] for p in self.order[-5:]) / 5
        return {"room": room, "left": 100 * left / max(1, left + spent), "winners": len({n for n, _ in b.sales.values()}),
                "auction": auction, "longest": longest, "last5": last5, "night": 10 + games + 2 + auction}


def night(seed):
    with tempfile.TemporaryDirectory() as data:
        n = None
        try:
            n = Night(seed, data)
            return seed, n.play(), n.hit, None
        except Exception as e:
            why = str(e) if isinstance(e, Wrong) else traceback.format_exc()
            steps = "\n".join(n.log) if n else ""
            return seed, None, Counter(), f"seed {seed} ({RUNS[seed // 100000][0]} prizes): {why}\nlast steps:\n{steps}"


# name, column, how to print, the target, met(value, prizes) or None where the target does not apply
TARGETS = (("room total", "room", "${:,.0f}", "$6,000 to $9,500", lambda v, p: 6000 <= v <= 9500),
           ("money left", "left", "{:.0f}%", "25% or less (22+ prizes)", lambda v, p: v <= 25 if p >= 22 else None),
           ("win something", "winners", "{:.1f}", "10 or more of 11", lambda v, p: v >= 10),
           ("auction", "auction", "{:.0f} min", "30 min or less (22 prizes)", lambda v, p: v <= 30 if p == 22 else None),
           ("longest prize", "longest", "{:.0f} s", "under 120 s", lambda v, p: v < 120),
           ("last five prices", "last5", "${:.0f}", "$60 or more", lambda v, p: v >= 60),
           ("whole night", "night", "{:.0f} min", "75 min or less", lambda v, p: v <= 75))


def report(results):
    print("average (lowest to highest), nights that met the target; MISS marks any night that did not")
    print("ties are forced on some nights, which raises the room total by about $200")
    for name, column, fmt, words, met in TARGETS:
        print(f"\n{name}: target {words}")
        for i, (label, prizes, _, _) in enumerate(RUNS):
            values = [r[column] for s, r, _, _ in results if s // 100000 == i and r]
            if not values:
                continue
            verdicts = [met(v, prizes) for v in values]
            tail = "no target" if verdicts[0] is None else f"{sum(verdicts)}/{len(values)}" + ("" if all(verdicts) else "  MISS")
            mean = sum(values) / len(values)
            print(f"  {label:16} {fmt.format(mean):>8}  ({fmt.format(min(values))} to {fmt.format(max(values))})  {tail}")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("part", nargs="?", choices=("styles", "mixed"), help="half of the runs; all of them if left out")
    args.add_argument("--nights", type=int, default=20, help="nights per run")
    args.add_argument("--replay", type=int, help="play one seed again")
    args = args.parse_args()
    sys.path.insert(0, ROOT)
    if args.replay is not None:
        seed, result, hit, failed = night(args.replay)
        print(failed or f"seed {seed}: {result}\n{dict(hit)}")
        sys.exit(bool(failed))
    began = time.perf_counter()
    runs = [i for i, r in enumerate(RUNS) if args.part in (None, "mixed" if r[3] == "mixed" else "styles")]
    seeds = [run * 100000 + i for run in runs for i in range(args.nights)]
    with ProcessPoolExecutor(2, initializer=sys.path.insert, initargs=(0, ROOT)) as pool:
        results = list(pool.map(night, seeds))
    failed = [f for *_, f in results if f]
    report(results)
    print("\ntrouble that happened:", dict(sum((h for _, _, h, _ in results), Counter())))
    print(f"{len(seeds)} nights, {len(failed)} where the server and my count differed or a step failed, {time.perf_counter() - began:.0f} s")
    for f in failed[:3]:
        print("\n" + f)
    if failed:
        print(f"\nreplay: python e2e/nights.py --replay {next(s for s, *_, f in results if f)}")
    sys.exit(bool(failed))
