"""Random tappers: eight guests, two hosts and the big screen play in real browsers and keep making human mistakes.

    python e2e/fuzz.py --seed 1 --minutes 4            one party on its own throwaway server
    python e2e/fuzz.py --seed 1 --port 8902 --root DIR  the same mistakes against another copy of the code

    python e2e/fuzz.py --worst --seed 1                 the worst night: eleven phones, a different person behind each
    python e2e/fuzz.py --persona slow,leaver            only those people (one name: everybody is that person)

The people: see PEOPLE below. With them, what the games paid is also counted again from the saved answers with nights.py's
own book of the rules, and every balance has to match it.

Nobody follows a script. Every step picks a person and something a person would do: tap a button a moment after seeing it
(so the screen may have changed), tap twice, tap where a button used to be, go back, reload, open a second tab, lose the
signal, come back in another browser, type a silly name; hosts tap together, open the wrong game, restart, throw out a
question, remove or edit someone. In the auction guests tap the bid buttons, type amounts and send nonsense, and hosts set
the prize count, start, sell, cancel, undo, start again, finish, clear and correct balances. After every step the rules in `rules()` and `settled()` are checked against the server's
own save file. What each game should pay is NOT counted here: the money rules start from the server's own earnings figures and
only check that balances are those plus corrections minus sales (nights.py counts the earnings by itself). From STRETCH on,
the party is the auction, and one Undo is made for sure at the end. A run in which the server took no bid, sold nothing
or undid nothing fails as "auction not tested". A seed repeats the mix of mistakes, not their exact timing. Every tap goes to e2e/out/fuzz/<seed>.jsonl; a broken rule also leaves pictures. Exit code 1 if any broke.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import argparse
import asyncio
import collections
import faulthandler
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import Error, sync_playwright


ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--minutes", type=float)
ap.add_argument("--port", type=int, default=8900)
ap.add_argument("--root", default=str(Path(__file__).parent.parent))
ap.add_argument("--worst", action="store_true", help="eleven phones, one of each kind of person")
ap.add_argument("--persona", default="", help="comma list of people to play")
ap.add_argument("--mouse", action="store_true", help="the masher clicks with a mouse instead of touching: the control for a lost tap")
A = ap.parse_args()
PEOPLE = ("masher", "prankster", "locked", "slow", "late", "leaver", "twotabs", "signal", "nobear", "hacker", "sibling")
CAST = [x for x in A.persona.split(",") if x] or (list(PEOPLE) if A.worst else [])
assert set(CAST) <= set(PEOPLE), f"people are: {', '.join(PEOPLE)}"
if len(CAST) == 1:
    CAST *= 8
A.minutes = A.minutes or (14 if CAST else 4)
sys.path[:0] = [str(Path(A.root) / "e2e"), A.root]
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
from words import WRITTEN
import nights  # its Ledger is a second copy of the money rules; it imports nothing from app/
from app.content import CONTENT
faulthandler.dump_traceback_later(A.minutes * 60 + 300, exit=True)  # a hung night says where it stuck
R, KEY, B = random.Random(A.seed), "1225", f"http://127.0.0.1:{A.port}"
OUT = Path(__file__).parent / "out" / "fuzz"
OUT.mkdir(parents=True, exist_ok=True)
DATA = Path(tempfile.mkdtemp())
LOG = open(OUT / f"{A.seed}{'-mouse' if A.mouse else ''}.jsonl", "w", encoding="utf-8")
T0 = time.time()
api = httpx.Client(base_url=B, headers={"X-Key": KEY}, timeout=10)
broken, wrong, counts = collections.OrderedDict(), collections.Counter(), collections.Counter()
AWAY = 6
STRETCH = .4  # from this share of the run the party is the auction
# Run inside the server: a line for every bid taken, sale made, prize cancelled and sale undone.
WATCH = """
import app.auction as au
def counted(name, happened):
    real = getattr(au, name)
    def f(a, *x):
        had = len(a['bids'])
        real(a, *x)
        if happened(a, had):
            with open(%r, 'a') as log:
                log.write(name + chr(10))
    setattr(au, name, f)
counted('bid', lambda a, had: len(a['bids']) > had)
counted('close', lambda a, had: a['phase'] == 'sold')
counted('cancel', lambda a, had: True)
counted('undo', lambda a, had: True)
"""
# the More tab's buttons the hosts press here. Looked for once at the start, so a renamed one can't be skipped quietly for a whole run.
RESETS = ("Restart Trivia", "Clear the auction", "Clear every score, keep the players", "Start over with nobody joined")

# What a page did with each touch: the button that was really hit, and which question was open at that moment.
SPY = """(() => { window.__hits = []; addEventListener('click', e => { const b = e.target.closest && e.target.closest('button,a,input,select');
  let st = null; try { st = s && {game: s.game, q: s.q, phase: s.phase, at: s.opens_at}; } catch (x) {}
  __hits.push({t: Date.now(), hit: b ? (b.textContent || b.placeholder || b.id || b.tagName).trim().slice(0, 40) : '', choice: b && b.className.indexOf('choice') >= 0 && !b.disabled
    ? [].indexOf.call(b.parentNode.children, b) : -1, off: !!(b && b.disabled), s: st}); }, true); })()"""
SEE = """() => { const out = []; document.querySelectorAll('button,a.jump,nav a,#start a').forEach(b => { if (b.disabled) return; const r = b.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  if (r.width < 4 || x < 0 || y < 0 || x > innerWidth || y > innerHeight) return; const top = document.elementFromPoint(x, y); if (top && (top === b || b.contains(top))) out.push({text: b.textContent.trim().slice(0, 40), x, y, id: b.id, cls: b.className, target: b.target || ''}); }); return out; }"""


def serve():
    code = WATCH % str(DATA / "did.txt") + ("import app.main as m, uvicorn; m.LEAD = 2; m.AWAY = %d; m.LIMIT.update(warmup=12, trivia=12, movies=12, math=25);"
            " uvicorn.run(m.app, port=%d, log_level='critical')" % (AWAY, A.port))
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=A.root, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": str(DATA)},
                            creationflags=0x08000000 if os.name == "nt" else 0)
    for _ in range(60):
        try:
            api.get("/api/state")
            return proc
        except httpx.TransportError:
            time.sleep(.2)
    raise SystemExit("server did not start")


def note(who, what, **kw):
    LOG.write(json.dumps({"t": round(time.time() - T0, 2), "who": who, "do": what, **kw}, ensure_ascii=False) + "\n")
    LOG.flush()


def fail(rule, detail, page=None):
    """The first time each rule breaks is kept with its moment; the log holds the taps before it."""
    note("RULE", rule, detail=detail)
    counts[rule] += 1
    if rule in broken:
        return
    broken[rule] = f"at {time.time() - T0:.1f} s: {detail}"
    print("  BROKEN", rule, "|", broken[rule])
    if page:
        try:
            page.screenshot(path=str(OUT / f"{A.seed}-{len(broken)}.png"))
        except Error:
            pass


def saved():
    for _ in range(5):
        try:
            return json.loads((DATA / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(.02)
    return {"game": "lobby", "players": {}, "games": {}}


NAMES = ["Emma", "emma", " Emma ", "Jack", "Grandma Dot", "Grandma Dot", "José", "🎄🎅", "<b>Bob</b>", "Maximiliankowalczyks the 3rd", "", "   ", "Lily", "Noah", "Uncle Christopher", "O'Brien", "9", "Ava"]


def page_cpu():
    """CPU ticks used so far by each process that runs a page's script (Linux only)."""
    used = {}
    for p in Path("/proc").glob("[0-9]*"):
        try:
            cmd = (p / "cmdline").read_bytes()
            if b"type=renderer" in cmd or b"WPEWebProcess" in cmd:
                stat = (p / "stat").read_text().rsplit(")", 1)[1].split()
                used[p.name] = int(stat[11]) + int(stat[12])
        except OSError:
            pass
    return used


class Phone:
    kind = "guest"

    def __init__(self, i, browser, size, url="/"):
        self.i, self.browser, self.size, self.url = i, browser, size, url
        self.name = f"{self.kind}{i}"
        self.sure = 0
        self.old, self.back_at, self.fresh_at, self.calls = [], 0, 0, []
        self.open()

    def open(self):
        self.ctx = self.browser.new_context(viewport={"width": self.size[0], "height": self.size[1]}, has_touch=True)
        self.ctx.add_init_script(SPY)
        self.first, self.wiped = {}, True
        self.page = self.tab()

    def tab(self):
        pg = self.ctx.new_page()
        pg.set_default_timeout(6000)
        pg.on("pageerror", lambda e: "access control" in str(e) or fail("a page crashed", f"{self.name}: {str(e)[:200]}", pg))
        pg.on("dialog", lambda d: (note(self.name, "dialog", say=d.message[:100]), d.dismiss()))
        for what in ("popup", "crash", "close", "filechooser"):
            pg.on(what, lambda _, what=what: note(self.name, what))
        pg.on("framenavigated", lambda f: f == pg.main_frame and note(self.name, "goes to", url=f.url[len(B):]))
        pg.on("request", self.asked)
        pg.on("response", self.got)
        self.visit(pg)
        return pg

    def visit(self, pg=None, url=None):
        """Open a page; with no signal the person waits for it to come back and tries again."""
        pg, url = pg or self.page, B + (url or self.url)
        try:
            pg.goto(url)
        except Error:
            self.ctx.set_offline(False)
            self.back_at = 0
            pg.wait_for_timeout(300)
            pg.goto(url)
        self.fresh_at = time.time()

    def asked(self, r):
        if r.method == "POST" and r.url.startswith(B + "/api/"):
            body = r.post_data_json if r.post_data else {}
            self.calls.append((time.time(), r.url.split("/api/")[1], body))
            note(self.name, "POST " + r.url.split("/api/")[1], body={k: v for k, v in body.items() if k not in ("pid", "key")})

    def got(self, r):
        if "/api/state" in r.url and r.status == 200:
            try:
                j = r.json()
            except (Error, ValueError):
                return
            if j.get("phase") == "open" and "answer" in (j.get("question") or {}):
                fail("a phone got the answer before the reveal", f"{self.name} {j['game']} {j['q']}")

    def js(self, code, arg=None):
        try:
            return self.page.evaluate(code, arg)
        except Error:
            return None

    def tap(self, x, y):
        note(self.name, "tapping", x=round(x), y=round(y))  # the last line of a hung night is the call that never came back
        hand = self.page._impl_obj
        try:
            self.limited(hand.mouse.click(x, y) if A.mouse and getattr(self, "who", "") == "masher" else hand.touchscreen.tap(x, y))
        except asyncio.TimeoutError:
            self.lost(x, y)
        except Error:
            pass

    def limited(self, call, secs=10):
        """A Playwright call with a time limit: a tap on its own waits for ever."""
        return self.page._sync(asyncio.wait_for(call, secs))

    def lost(self, x, y):
        """A tap that never came back: write down whether the page, the browser or the tap is stuck."""
        pg, seen = self.page._impl_obj, {}

        def ask(what, call):
            try:
                got = self.limited(call(), 3)
                seen[what] = "taken" if isinstance(got, bytes) else str(got)[:600]
            except asyncio.TimeoutError:
                seen[what] = "no answer in 3 s"
            except Error as e:
                seen[what] = str(e)[:150]

        async def stack():
            cdp = await self.ctx._impl_obj.new_cdp_session(pg)
            got = asyncio.get_running_loop().create_future()
            cdp.on("Debugger.paused", lambda e: got.done() or got.set_result(e))
            await cdp.send("Debugger.enable")
            await cdp.send("Debugger.pause")
            return [(f["functionName"], f["url"], f["location"]["lineNumber"] + 1) for f in (await got)["callFrames"]]

        before = page_cpu()
        time.sleep(5)
        seen["page processes, percent of a core over 5 s"] = {k: (v - before.get(k, v)) // 5 for k, v in page_cpu().items()}
        ask("1+1", lambda: pg.evaluate("1+1"))
        ask("under the finger", lambda: pg.evaluate("""([x, y]) => { var e = document.elementFromPoint(x, y);
            return [location.href, document.body.className, document.visibilityState, e && e.outerHTML.slice(0, 160)]; }""", [x, y]))
        ask("another phone 1+1", lambda: next(p for p in phones if p is not self).page._impl_obj.evaluate("1+1"))
        ask("screenshot", lambda: pg.screenshot(path=str(OUT / f"{A.seed}-lost.png")))
        if seen["1+1"].startswith("no answer"):
            ask("call stack", stack)
        seen["tabs"] = [p.url for p in self.ctx.pages]
        note(self.name, "LOST TAP", x=round(x), y=round(y), seen=seen)
        print(f"  lost tap by {self.name} at {round(time.time() - T0)} s, ({round(x)}, {round(y)}): {seen}")
        # headless Chromium drops a touch now and then: the page still answers, and with --mouse it never happens. A page that stopped answering is ours
        if seen["1+1"] != "2":
            fail("a tap never came back", f"{self.name} at ({round(x)}, {round(y)}): {seen}")
        try:
            self.limited(self.ctx._impl_obj.close())
        except (asyncio.TimeoutError, Error):
            print("  and its browser context would not close")
        self.open()

    def see(self):
        return [b for b in self.js(SEE) or [] if b["target"] != "_blank"]

    def aim(self, b, late=None):
        """A finger lands a moment after the eye chose the button. Did it land on something else that matters?"""
        self.old = (self.old + [b])[-6:]
        n = self.js("() => __hits.length") or 0
        wait(R.uniform(.05, .6) if late is None else late)
        self.tap(b["x"], b["y"])
        hit = self.js("n => __hits.slice(n)", n) or []
        note(self.name, "tap", at=b["text"], hit=[h["hit"] for h in hit])
        for h in hit:
            if h["hit"] and not h["off"] and h["hit"] != b["text"] and b["text"] != "Tap again to confirm" and h["hit"] != "Tap again to confirm":
                wrong[f"{self.kind}: aimed at '{b['text'][:28]}', hit '{h['hit'][:28]}'"] += 1

    def offline(self, secs):
        self.ctx.set_offline(True)
        self.back_at = time.time() + secs
        note(self.name, "no signal", secs=round(secs, 1))

    def tick(self):
        if self.back_at and time.time() >= self.back_at:
            self.ctx.set_offline(False)
            self.back_at = 0
            self.fresh_at = time.time()
            note(self.name, "signal back")

    def reload(self):
        note(self.name, "reload")
        try:
            self.page.reload()
        except Error:
            self.visit()
        self.fresh_at = time.time()


class Guest(Phone):
    def pid(self):
        return self.js("() => localStorage.getItem('party-pid')")

    def seat(self, st):
        """The seat this phone's ID opens: a phone let in by name has an ID of its own."""
        own = self.pid()
        return st.get("spare", {}).get(own, own)

    def nonsense(self):
        """A bid no button would send, straight from this phone's seat."""
        a, pid = saved().get("auction", {}), self.pid()
        body = {"pid": R.choice((pid, pid, pid, "nobody", "", None)), "prize": R.choice((a.get("prize"), a.get("prize"), 0, -1, 61, "3", 1.5, None)),
                "amount": R.choice((0, -50, 1, 5, 100, 99999, 10 ** 12, 12.5, "100", "NaN", None, True))}
        note(self.name, "nonsense bid", **{k: v for k, v in body.items() if k != "pid"})
        r = api.post("/api/bid", json=body)
        if r.status_code not in (200, 404, 409, 422):
            fail("a nonsense bid broke the server", f"{body['prize']!r} {body['amount']!r}: {r.status_code}")
        real = pid and body["pid"] == pid and type(body["prize"]) is int and body["prize"] == a.get("prize") and type(body["amount"]) is int and body["amount"] >= 10
        if r.status_code == 200 and not real:
            fail("a nonsense bid was taken", f"{'own' if body['pid'] == pid else body['pid']!r} phone, prize {body['prize']!r} (on {a.get('prize')}), amount {body['amount']!r}")

    def step(self):
        if self.js("() => !!s && !s.me") and time.time() - T0 < self.i * A.minutes * 6:
            return  # guests keep arriving through the first part of the party
        roll, see = R.random(), self.see()
        if self.js("() => !!document.querySelector('#app input')"):
            name = R.choice(NAMES[:4] if R.random() < .5 else NAMES)  # families share first names
            note(self.name, "type", name=name)
            try:
                self.page.fill("#app input", name, timeout=1500)
            except Error:
                return
            for b in self.see()[:1]:
                self.aim(b, .1)
            wait(.6)
            if self.pid() and R.random() < .25:  # joined; the phone goes into a pocket
                self.offline(R.choice((AWAY + 6, AWAY + 15)))
            return
        if self.js("() => document.body.className === 'pick'") and see and roll < .8:
            done = [b for b in see if b["text"] == "That's me"]
            return self.aim(R.choice(done * 4 + [b for b in see if b not in done]))
        yes = next((b for b in see if b["text"].startswith("Yes")), None)
        if yes:  # "Is that you?": people answer that truthfully
            asked = self.js("() => document.querySelector('#app .window').textContent") or ""
            mine = any(n and n.casefold() in asked.casefold() for n in seats.get(self.i, {}).values())
            return self.aim(yes if mine else next(b for b in see if b["text"].startswith("No")))
        pad = [b for b in see if b["text"] in ("Next", "⌫") or (b["text"].isdigit() and len(b["text"]) == 1)]
        if len(pad) > 9 and roll < .8:
            for _ in range(R.randint(3, 14)):
                b = R.choice(pad)
                self.tap(b["x"] + R.uniform(-20, 20), b["y"] + R.uniform(-14, 14))
            return note(self.name, "mash the pad")
        bidding = self.js("() => !!s && s.game === 'auction' && s.auction.phase === 'open'")
        if bidding and roll < (.8 if stretched() else .5):
            buttons = [b for b in see if b["text"].startswith(("Bid $", "$", "Other"))]
            if R.random() < .12:
                return self.nonsense()
            if buttons:
                return self.aim(R.choice(buttons[:1] * 3 + buttons), R.uniform(.05, 1.2))
        if roll < .56 and see:
            self.aim(R.choice(see))
        elif roll < .63 and see:
            b = R.choice(see)
            self.aim(b)
            self.tap(b["x"] + 3, b["y"] + 3)
        elif roll < .70 and self.old:
            b = R.choice(self.old)
            note(self.name, "tap an old spot", was=b["text"])
            self.tap(b["x"], b["y"])
        elif roll < .74:
            self.tap(R.uniform(5, self.size[0] - 5), R.uniform(5, self.size[1] - 5))
        elif roll < .79:
            self.reload()
        elif roll < .82:
            note(self.name, "back, then forward")
            try:
                self.page.goto("about:blank")
                self.page.go_back()
            except Error:
                self.visit()
            self.fresh_at = time.time()
        elif roll < .85:
            note(self.name, "second tab, first one closed" if R.random() < .5 else "second tab, first one left open")
            before = self.page
            self.page = self.tab()
            if R.random() < .5 or len(self.ctx.pages) > 2:
                before.close()
        elif roll < .95:
            self.offline(R.choice((1, 3, AWAY + 3, AWAY + 8)))
        elif time.time() - T0 > 20:
            note(self.name, "comes back in another browser")
            self.ctx.close()
            self.open()


class Person(Guest):
    """A guest with a habit. step() does the habit, then, mostly, what any guest does."""

    def __init__(self, kind, i, browser, size):
        self.who, self.gone, self.saw, self.since = kind, False, None, 0
        self.arrives = A.minutes * 60 * R.uniform(.25, .7) if kind == "late" else 0
        super().__init__(i, browser, size)
        self.name = f"{kind}{i}"

    def see(self):
        all_ = super().see()
        if self.who == "nobear":  # looks at the bears, never takes one
            return [b for b in all_ if b["text"] != "That's me" and not b["cls"].startswith("head")]
        return all_

    def anywhere(self, n):
        for _ in range(n):
            self.tap(R.uniform(2, self.size[0] - 2), R.uniform(2, self.size[1] - 2))

    def step(self):
        if self.gone or time.time() - T0 < self.arrives:
            return
        who = self.who
        if who != "late" and self.js("() => !!document.querySelector('#app input')") and R.random() < .8:
            nick = R.choice(("Host", "Everyone", "Sold", "W" * 20, "\u200b\u200b", "<b>x</b>")) if who == "prankster" else f"{who} {self.i}"
            note(self.name, "type", name=nick)
            try:
                self.page.fill("#app input", nick, timeout=1500)
                self.page.locator("#app button.go").tap(timeout=1500)
            except Error:
                pass
            return wait(.5)
        if who in ("masher", "sibling") and R.random() < .7:
            note(self.name, "mashes")
            return self.anywhere(25 if who == "masher" else 6)
        if who == "prankster" and R.random() < .7:
            tiles = [b for b in self.see() if b["cls"].startswith("target")]
            if tiles:
                note(self.name, "snowballs")
                for _ in range(4):
                    b = R.choice(tiles)
                    self.tap(b["x"], b["y"])
                    wait(.25)
                return
        if who == "slow":  # reads for nine seconds, then taps what is on the first screen. Never scrolls.
            now = self.js("() => [document.body.className, s && s.game, s && s.q].join()")
            if now != self.saw:
                self.saw, self.since = now, time.time()
            if time.time() - self.since < 9:
                return
        if who == "twotabs" and len(self.ctx.pages) > 1 and R.random() < .5:
            self.page = R.choice(self.ctx.pages)
            note(self.name, "switches tab")
        elif who == "twotabs" and len(self.ctx.pages) == 1:
            self.tab()
        if who == "hacker" and R.random() < .35:
            return self.forge()
        if who == "leaver" and time.time() - T0 > A.minutes * 30:
            high = self.js("() => !!s && s.game === 'auction' && s.auction.phase === 'open' && !!s.auction.high && s.auction.high.n === s.me.n")
            if high:
                note(self.name, "walks out holding the high bid")
                print(f"  {self.name} left holding the high bid at {time.time() - T0:.0f} s")
                self.gone = True
                for pg in self.ctx.pages:
                    pg.close()
                return
        super().step()
        if who == "locked" and R.random() < .35 and not self.back_at:
            self.offline(R.choice((AWAY + 3, AWAY + 12)))
        if who == "signal" and R.random() < .35 and not self.back_at:
            self.offline(R.choice((1, 2, 4, AWAY + 2)))

    def forge(self):
        """What no button sends: another game's question, a math sheet all at once, a bid with a seat number, a host's tap."""
        st, pid = saved(), self.pid()
        if not pid or self.seat(st) not in st["players"]:
            return
        other = R.choice([str(p["n"]) for p in st["players"].values()])
        kind = R.choice(("old answer", "math", "bid as", "host", "nonsense"))
        note(self.name, "forges", kind=kind)
        if kind == "old answer":
            r = api.post("/api/answer", json={"pid": pid, "game": "trivia", "q": R.randint(-1, 20), "choice": R.randint(0, 3), "t": -5})
        elif kind == "math":
            r = api.post("/api/math", json={"pid": pid, "answers": [R.randint(0, 999)] * 15, "t": 0})
        elif kind == "bid as":
            r = api.post("/api/bid", json={"pid": other, "prize": st["auction"]["prize"], "amount": 10})
            if r.status_code == 200:
                fail("a bid with a seat number for an ID was taken", other)
        elif kind == "host":
            r = httpx.post(B + "/api/host/act", json={"action": "empty"}, timeout=10)
            if r.status_code != 401:
                fail("a host action went through without the code", str(r.status_code))
        else:
            return self.nonsense()
        if r.status_code >= 500:
            fail("a forged request broke the server", f"{kind}: {r.status_code}")


class Host(Phone):
    kind = "host"

    def step(self):
        code = self.js("() => { const f = document.getElementById('start'); return !!f && !f.hidden; }")
        if code:
            self.page.fill("#code", KEY)
            self.page.keyboard.press("Enter")
            return wait(.5)
        if "/admin" in self.page.url:
            return self.keeper()
        if "/host" not in self.page.url:  # a tap on Answers in the bar
            return self.visit()
        see, roll = self.see(), R.random()
        by = lambda *w: next((b for b in see if any(b["text"].startswith(x) for x in w)), None)
        main = next((b for b in see if b["id"] == "main"), None)
        st = saved()
        if st["game"] == "auction" and roll < .86:
            return self.auctioneer(st["auction"], main, by, roll)
        if st["game"] != "auction" and (stretched() and roll < .86 or st["game"] in ("lobby", "final") and roll < .7):
            pick = self.unfold("Auction" if stretched() else R.choice(("Warm-up", "Trivia", "Movies", "Math", "Auction")))
            return self.aim(pick) if pick else None
        if main and roll < .66:
            self.aim(main)
            if roll < .1:
                self.tap(main["x"], main["y"])
        elif by("Reveal anyway", "End the race") and roll < .75:
            f = by("Reveal anyway", "End the race")
            self.aim(f)
            wait(.6)
            self.tap(f["x"], f["y"])
        elif roll < .81 and by("Don't count", "Count this"):
            self.aim(by("Don't count", "Count this"))
        elif roll < .86:
            pick = self.unfold(R.choice(("Warm-up", "Trivia", "Movies", "Math", "Auction", "Results", "Join screen")))
            if pick:
                self.aim(pick)
                if R.random() < .4:  # where a second tap is asked for, some mean it
                    wait(.7)
                    self.tap(pick["x"], pick["y"])
                    self.sure = time.time()
        elif roll < .90:
            self.reload()
        elif roll < .97:
            note(self.name, "opens Players")
            self.visit(url="/admin")
        elif see:
            self.aim(R.choice(see))

    def auctioneer(self, a, main, by, roll):
        opened = a["phase"] == "open"
        told = self.js("() => document.getElementById('err').textContent") or ""
        if told.startswith(("Finish the math", "Reveal the last")) and roll < .5:  # a round was left open: a host goes back to it
            pick = self.unfold("Math" if "math" in told else "Movies" if "movie" in told else "Trivia")
            return self.aim(pick) if pick else None
        if not opened and (not a["prizes"] and roll < .7 or roll < .04):
            n = R.choice(("", "0", "1", "3", "8", "8", "22", "22", "60", "61", "-2"))
            note(self.name, "prize count", n=n)
            try:
                self.page.fill("#prizes", n, timeout=1500)
                self.page.locator("#count button").tap(timeout=1500)
            except Error:
                pass
            return
        twice = None
        if opened and roll < .08:
            twice = by("Cancel this one")
        elif not opened and a["sales"] and roll < .3:  # the Undo buttons are far down the page: scroll to one first
            self.js("() => { const b = [].find.call(document.querySelectorAll('#sales button, #older button'), b => b.textContent === 'Undo'); if (b) b.scrollIntoView({block: 'center'}); }")
            twice = next((b for b in self.see() if b["text"] == "Undo"), None)
        if twice:  # both of these ask again
            self.aim(twice)
            wait(R.uniform(.6, 1))
            if R.random() < .8:
                self.tap(twice["x"], twice["y"])
            return
        if not opened and roll < .4 and by("Start Prize"):
            return self.aim(by("Start Prize"))  # the big button, or one that starts an earlier prize again
        sure = by("Tap again to sell")  # a playing host's phone asks twice; the Run page does not
        if sure:
            return self.aim(sure)
        if main and roll < (.2 if opened else .8):
            self.aim(main)
            if R.random() < .1:
                self.tap(main["x"], main["y"])
        elif not opened:  # corrections and clearing are on the other tab
            self.visit(url="/admin#more" if R.random() < .15 else "/admin")

    def unfold(self, name):
        """Another game: open "Play a different game" if it is folded, scroll there, then find the button."""
        self.js("() => { const g = document.getElementById('games'); if (g.hidden) document.getElementById('other').click(); g.scrollIntoView({block: 'center'}); }")
        return next((b for b in self.see() if b["text"].startswith(name)), None)

    def keeper(self):
        roll = R.random()
        if self.js("() => { const e = document.getElementById('edit'); return !!e && !e.hidden; }"):
            if roll < .08:
                note(self.name, "removes someone")
                self.js("() => { const x = [].find.call(document.querySelectorAll('#edit button'), b => b.textContent.startsWith('Remove ')); x.click(); setTimeout(() => x.click(), 700); }")
                wait(.9)
            elif roll < .75:
                add = R.choice((0, 0, 100, 500, -50, -500))
                note(self.name, "edits someone", add=add)
                self.js("""([add, name]) => { const e = document.getElementById('edit'), i = e.querySelectorAll('input'); if (add) i[1].value = Math.abs(add);
                    e.querySelector('select').selectedIndex = add < 0 ? 1 : 0; if (name) i[0].value = name;
                    [].find.call(e.querySelectorAll('button'), b => b.textContent === 'Save').click(); }""", [add, R.choice(("", "", "Renamed", "Emma"))])
            else:
                self.js("() => [].find.call(document.querySelectorAll('#edit button'), b => b.textContent === 'Cancel').click()")
            return wait(.4)
        if roll < .5:
            self.js("() => { const b = [].filter.call(document.querySelectorAll('#players button'), b => b.textContent === 'Edit'); if (b.length) b[%d %% b.length].click(); }" % R.randint(0, 9))
            return wait(R.uniform(.2, 2))
        if roll < .58 or "#more" in self.page.url and roll < .75:
            # mostly the one that keeps the night going: the other two empty the auction for a long stretch, so none
            # of those in the auction stretch (restarting trivia leaves the auction alone)
            which = RESETS[0] if stretched() else R.choice((*[RESETS[0]] * 3, *[RESETS[1]] * 4, *RESETS[2:]))
            note(self.name, which)
            self.js("w => { const b = [].find.call(document.querySelectorAll('#resets button'), b => b.textContent === w); if (b) { b.click(); setTimeout(() => b.click(), 700); } }", which)
            wait(.9)
        note(self.name, "back to Run")
        self.visit(url="/host")


def stretched():
    return time.time() - T0 > A.minutes * 60 * STRETCH


def into_the_auction():
    """The hosts' own actions, sent straight: finish any round left open (it would block the first prize) and open the auction."""
    def act(**body):
        api.post("/api/host/act", json=body)

    for game, g in saved()["games"].items():
        if g["phase"] == "open":
            act(action="game", game=game)
            act(action="reveal", force=True)
    act(action="game", game="auction")
    a = saved()["auction"]
    if not a["prizes"]:
        act(action="prizes", n=22)
    if a["phase"] == "setup":
        act(action="rules")


def did():
    try:
        return collections.Counter((DATA / "did.txt").read_text().split())
    except OSError:
        return collections.Counter()


def sure_undo():
    """One Undo for certain, by a host's two real taps. With nothing sold there is nothing to undo, and the run fails below."""
    if not saved()["auction"]["sales"]:
        return
    into_the_auction()
    h, had = hosts[0], did()["undo"]
    h.ctx.set_offline(False)
    h.back_at = 0
    for _ in range(3):
        try:
            h.visit(url="/host")
            wait(1.5)
            if h.page.is_visible("#code"):
                h.page.fill("#code", KEY)
                h.page.keyboard.press("Enter")
            button = h.page.locator("#sales button, #older button").first
            button.tap()
            wait(.8)
            button.tap()
            wait(1)
        except Error as e:
            note("host0", "sure undo did not work", why=str(e)[:200])
        if did()["undo"] > had:
            return rules()
    fail("a host could not undo a sale", f"{saved()['auction']['sales']}", h.page)


def wait(secs):
    phones[0].page.wait_for_timeout(secs * 1000) if phones else time.sleep(secs)


def loss(since):
    """Did a host do something that is allowed to take points or seats away?"""
    for h in hosts:
        for t, path, body in h.calls:
            if t >= since and (path == "host/edit" or body.get("action") in ("restart", "reset", "empty", "kick", "void", "count", "game")):
                return True
    return False


def rules():
    """True after every single step, whatever anyone just did."""
    global before
    now = time.time()
    for _ in range(5):  # a sale, undo or correction can land between the server's reply and the reading of its file
        first = saved()
        people = api.get("/api/host").json()
        st = saved()
        if all(first.get(k) == st.get(k) for k in ("auction", "fix", "players", "games", "game")):
            break
    else:
        return
    books(people, st)
    # what each player has been handed, before anything was spent
    spent = collections.Counter()
    for sale in st.get("auction", {}).get("sales", []):
        spent[sale["pid"]] += sale["amount"]
    by_n = {p["n"]: pid for pid, p in st["players"].items()}
    score = {p["n"]: p["score"] + spent[by_n.get(p["n"])] for p in people["players"]}
    if before and not loss(before[0] - 1.5):
        for n, had in before[1].items():
            if n not in score:
                fail("a seat vanished and no host removed it", f"player {n}")
            elif score[n] < had:
                fail("money went down and nothing was bought or taken", f"player {n}: {had} to {score[n]}")
    before = (now, score)
    # nobody shares a seat with a different person
    owner = {}
    for g in guests:
        pid = g.seat(st)
        if not pid or pid not in st["players"]:
            continue
        if pid in owner:
            fail("two people share one seat", f"{owner[pid].name} and {g.name} are both '{st['players'][pid]['name']}'", g.page)
        owner[pid] = g
        seats.setdefault(g.i, {})[pid] = st["players"][pid]["name"]
        hits = g.js("() => { try { return {locked: [].some.call(document.querySelectorAll('#app h2'), h => h.textContent === 'Locked in'), mine: picked && picked.c, game: s.game, q: s.q, at: s.opens_at, hits: __hits}; } catch (e) { return null; } }")
        if not hits:
            continue
        for h in hits["hits"]:
            if h["choice"] >= 0 and h["s"]:
                g.first.setdefault((pid, h["s"]["at"]), h["choice"])
        st = saved()  # the phone was read after the first copy
        if hits["locked"] and hits["game"] in st["games"]:
            game = st["games"][hits["game"]]
            has = game["answers"].get(str(hits["q"]), {}).get(pid)
            if game["opens_at"] == hits["at"]:  # not restarted this very second
                if not has:
                    fail("a phone says Locked in and the server has nothing", f"{g.name} {hits['game']} {hits['q']}", g.page)
                elif has["c"] != hits["mine"]:
                    fail("a phone shows a different answer than the server has", f"{g.name}: shows {hits['mine']}, saved {has['c']}", g.page)
                elif len(g.ctx.pages) == 1 and g.first.get((pid, hits["at"]), has["c"]) != has["c"]:
                    fail("the first tap was not the one that counted", f"{g.name}: tapped {g.first[(pid, hits['at'])]}, saved {has['c']}", g.page)
    watch(st, now)


def counted(st):
    """What every game has paid, by phone ID, worked out again from the saved answers."""
    b = nights.Ledger()
    b.answers = {g: {} for g in ("trivia", "movies")}
    for game in b.answers:
        g = st["games"][game]
        for q, given in g["answers"].items():
            b.answers[game][int(q)] = {pid: (x["c"] == CONTENT[game][int(q)]["answer"], round(x["t"] * 100)) for pid, x in given.items()}
        b.revealed[game] = {q for q in range(g["q"] + (g["phase"] != "open")) if q >= 0}
        b.void[game] = set(g["void"])

    def over(game):
        """A round is over when it says done, or its last answer is up and the night has moved past it."""
        g = st["games"][game]
        if g["phase"] != "revealed" or st["game"] == game:
            return g["phase"] == "done"
        if st["game"] not in ("lobby", "final"):
            return True
        return bool(st["auction"]["tried"]) or any(st["games"][o]["q"] >= 0 for o in ("trivia", "movies", "math") if o != game)

    b.paid_bonus = {g for g in b.answers if over(g)}
    math = st["games"]["math"]
    b.math_done = over("math")
    for pid in {**math["answers"], **math["adj"]}:
        if pid in math["adj"]:
            b.math[pid] = (math["adj"][pid]["right"], round(math["adj"][pid]["t"] * 100))
        else:
            a = math["answers"][pid]
            b.math[pid] = (sum(v == p["answer"] for v, p in zip(a["v"], CONTENT["math"])), round(a["t"] * 100))
    everyone = {**st.get("removed", {}), **st["players"]}
    for rows in (*b.answers["trivia"].values(), *b.answers["movies"].values(), b.math):
        for pid in [p for p in rows if p not in everyone]:
            del rows[pid]
    return b.earned()


def books(people, st):
    """Money = $100 + what the games paid + the hosts' corrections - what was bought; one owner a prize; nothing below zero.
    What the games themselves should pay is counted from the rules in nights.py, not here."""
    a = st.get("auction")
    if not a or len(st["players"]) != len(people["players"]):  # someone joined or left between the two reads
        return
    owners = collections.Counter(x["prize"] for x in a["sales"])
    if any(k > 1 for k in owners.values()):
        fail("a prize has two owners", str(a["sales"]))
    if any(x["prize"] not in a["tried"] or x["pid"] not in {**st.get("removed", {}), **st["players"]} or x["amount"] < 10 for x in a["sales"]):
        fail("a sale that can't have happened", str(a["sales"]))
    if a["phase"] == "open" and a["prize"] in owners:
        fail("a sold prize is open for bids", str(a["prize"]))
    by_n = {p["n"]: pid for pid, p in st["players"].items()}
    mine = counted(st)
    for p in people["players"]:
        pid = by_n.get(p["n"])
        spent = sum(x["amount"] for x in a["sales"] if x["pid"] == pid)
        real = 100 + sum(p["scores"].values()) + st.get("fix", {}).get(pid, 0) - spent
        if p["score"] < 0 or a["tried"] and real < 0:
            fail("a balance below zero", f"{p['name']}: shows {p['score']}, really {real}")
        if p["score"] != max(0, real):
            fail("money is not what was earned less what was spent", f"{p['name']}: {p['score']}, counted {real}")
        again = max(0, 100 + sum(g[pid] for g in mine.values()) + st.get("fix", {}).get(pid, 0) - spent)
        if p["score"] != again:
            fail("money differs from the separate count of the games", f"{p['name']}: {p['score']}, counted {again}; "
                 f"server {p['scores']}, mine { {k: v[pid] for k, v in mine.items()} }")
        if a["phase"] == "open" and a["bids"] and a["bids"][-1]["pid"] == pid and a["bids"][-1]["amount"] > p["score"]:
            fail("the high bid is more than the bidder has", f"{p['name']}: bid {a['bids'][-1]['amount']}, has {p['score']}")


last_seen = {}


def watch(st, now):
    """Accidents a host would regret: a result nobody had time to see, or an open question left behind by one tap."""
    global prev
    game, g = st["game"], st["games"].get(st["game"], {})
    cur = (game, g.get("q"), g.get("phase"))
    if prev and cur != prev[0]:
        (pg, pq, pp), since = prev
        if pg == game and pq is not None and cur[1] is not None and cur[1] > pq + 1:
            fail("a question was skipped", f"{pg} {pq} to {cur[1]}")
        if pg == game and pp == "revealed" and cur[2] == "open" and now - since < 2:
            fail("a result was gone before anyone could read it", f"{pg} {pq}")
        if any(now - h.sure < 4 for h in hosts):
            pass
        elif pp == "open" and game == "final":
            fail("one tap showed the final score during an open question", f"{pg} {pq}")
        elif game == "final" and pp not in ("done", None):
            fail("one tap showed the final score in the middle of a game", f"{pg} {pq} {pp}")
        prev = (cur, now)
    elif not prev:
        prev = (cur, now)


def settled():
    """Everyone puts their phone down with signal for a few seconds: now every screen has to be right."""
    for p in phones:
        if p.back_at:
            p.back_at = time.time()
        p.tick()
    wait(4.6)
    st = saved()
    game, g = st["game"], st["games"].get(st["game"], {})
    host = api.get("/api/host").json()
    if (host["game"], host.get("q"), host.get("phase")) != (game, g.get("q"), g.get("phase")):
        return
    look = ("() => { try { return {have: document.getElementById('have').textContent, auction: s.auction && [s.auction.prize, s.auction.phase, s.auction.high && s.auction.high.amount], game: s.game, q: s.q, phase: s.phase, me: s.me && s.me.name, text: (%s)(document.getElementById('app')), off: !document.getElementById('offline').hidden, cls: document.getElementById('app').className, wide: document.documentElement.scrollWidth > innerWidth + 1}; } catch (e) { return null; } }" % WRITTEN)
    for p in guests:
        if getattr(p, "gone", False) or time.time() - T0 < getattr(p, "arrives", 0):
            continue
        v = p.js(look)
        pid, seat = p.seat(st), None
        if pid and pid in st["players"]:
            seat = st["players"][pid]["name"]
        if v and v["off"]:
            wait(8)  # a request that was cut off gives up after 10 s
            v = p.js(look)
            if v and not v["off"]:
                continue
        if not v and p.page.url.startswith("chrome-error"):  # a link tapped with no signal: the browser's own page, so open the game again
            p.visit()
            continue
        if not v and "/host" in p.page.url:  # reading Host sign-in, not stuck
            continue
        if not v or v["off"]:
            fail("a phone with signal is stuck", f"{p.name}: {v and v['text'][:80]!r}", p.page)
            continue
        if v["wide"]:
            fail("a phone page scrolls sideways", f"{p.name}: {v['text'][:80]!r}", p.page)
        if not seat:
            if "Join the party" not in v["text"] and "Is that you?" not in v["text"]:
                fail("a phone without a seat isn't asked to join", f"{p.name}: {v['text'][:80]!r}", p.page)
            continue
        if (v["game"], v.get("q"), v.get("phase")) != (game, g.get("q"), g.get("phase")) or v["me"] != seat:
            fail("a phone shows something else than the server", f"{p.name}: {v['game']} {v['q']} {v['phase']} as {v['me']!r} vs {game} {g.get('q')} {g.get('phase')} seat {seat!r}; its ID {p.pid()} is seat {pid}", p.page)
        elif g.get("phase") == "open" and game != "math" and host["question"]["text"] not in v["text"] and not any(w in v["text"] for w in ("Locked in", "Time's up", "Sending", "Get ready")):
            fail("an open question isn't on a phone", f"{p.name}: {v['text'][:80]!r}", p.page)
        elif "Join the party" in v["text"]:
            fail("a seated guest is asked to join again", f"{p.name}", p.page)
        money_agrees(p, pid)
    if game == "auction":
        screens_agree()
    if game in ("warmup", "trivia", "movies") and g.get("phase") == "revealed":
        right = host["question"]["answer"]
        should = sorted(st["players"][pid]["name"] for pid, a in g["answers"].get(str(g["q"]), {}).items() if pid in st["players"] and a["c"] == right)
        if sorted(f["name"] for f in host["fastest"]) != should:
            fail("who to pay is wrong", f"{host['fastest']} vs {should}")
    t = tv.js("() => { try { return {on: document.getElementById('start').hidden, game: s && s.game, q: s && s.q, phase: s && s.phase}; } catch (e) { return null; } }")
    if t and t["on"] and (t["game"], t.get("q"), t.get("phase")) != (game, g.get("q"), g.get("phase")):
        fail("the big screen shows something else than the server", f"{t} vs {game} {g.get('q')} {g.get('phase')}", tv.page)


def looking():
    """The auction and every balance, as the server has them this moment."""
    h = api.get("/api/host").json()
    a = h.get("auction")
    return a and [a["prize"], a["phase"], a["high"] and a["high"]["amount"]], {p["n"]: (p["name"], p["score"]) for p in h["players"]}


def money_agrees(p, pid):
    """A phone's balance line. During a result's reveal it is held back, so only auction and final screens are asked."""
    for _ in range(3):
        auction, balances = looking()
        v = p.js("() => { try { return {game: s.game, n: s.me.n, have: document.getElementById('have').textContent, auction: [s.auction.prize, s.auction.phase, s.auction.high && s.auction.high.amount]}; } catch (e) { return null; } }")
        if not v or v["game"] not in ("auction", "final"):
            return
        if v["n"] in balances and v["auction"] == auction and v["have"] == f"You have ${balances[v['n']][1]:,}":
            return
        wait(1.2)  # the clock may have just run out
    fail("a phone's money or auction differs from the server's", f"{p.name}: {v['have']!r} {v['auction']} vs {balances.get(v['n'])} {auction}", p.page)


def screens_agree():
    """Between prizes the big screen lists every balance."""
    for _ in range(3):
        auction, balances = looking()
        if not auction or auction[1] not in ("setup", "between"):
            return
        rows = tv.js("() => document.getElementById('start').hidden ? [].map.call(document.querySelectorAll('#app .a.row.bal'), r => [r.querySelector('.who').textContent, r.querySelector('b').textContent]) : null")
        want = sorted([name, f"${m:,}"] for name, m in balances.values())
        if rows is None or sorted(rows) == want:
            return
        wait(1.2)
    fail("the big screen's money differs from the server's", f"{sorted(rows)} vs {want}", tv.page)


def start_tv():
    try:
        tv.page.fill("#code", KEY, timeout=1500) if tv.page.is_visible("#code") else None
        tv.page.click("#begin", timeout=3000)
    except Error:
        pass


def recover():
    """After all that: can one host get a clean question in front of everyone with a few taps?"""
    h = hosts[0]
    h.page.goto(B + "/host")
    wait(1.5)
    taps = 0
    for _ in range(12):
        st = saved()
        locked = bool(st["auction"]["tried"])
        if st["game"] == "trivia" and st["games"]["trivia"]["phase"] == "open":
            break
        if locked or st["game"] == "trivia" and st["games"]["trivia"]["phase"] == "done":  # played out: More, Restart, back to Run
            if "/admin" not in h.page.url:
                h.page.goto(B + "/admin#more")
                wait(1)
            h.js("() => document.querySelector('#resets button').scrollIntoView({block: 'center'})")
            label = RESETS[1] if locked else RESETS[0]
            h.js("w => [].find.call(document.querySelectorAll('#resets button'), b => b.textContent === w || b.textContent === 'Tap again to confirm').scrollIntoView({block: 'center'})", label)
            want = next((b for b in h.see() if b["text"] in (label, "Tap again to confirm")), None)
        elif "/admin" in h.page.url:
            h.page.goto(B + "/host")
            want = None
        elif st["game"] != "trivia":
            want = h.unfold("Trivia") or next((b for b in h.see() if b["text"] == "Tap again to confirm"), None)
        else:
            want = next((b for b in h.see() if b["id"] == "main"), None)
        if want:
            h.tap(want["x"], want["y"])
            taps += 1
        wait(1.3)
    else:
        fail("a host could not get the game going again", f"after {taps} taps: {saved()['game']}", h.page)
    print(f"  recovery: open question after {taps} host taps")
    settled()


phones, seats, before, prev = [], {}, None, None
with sync_playwright() as p:
    server = serve()
    wk, cr = p.webkit.launch(), p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    sizes = [(320, 568), (375, 548), (390, 664), (402, 660), (360, 640), (393, 727), (412, 790), (375, 667)]
    if CAST:
        cast = R.sample(CAST, len(CAST))  # who holds which phone changes with the seed
        print("  the people:", ", ".join(cast))
        sizes += [(360, 740), (375, 635), (393, 852)]
        guests = [Person(who, i, wk if i % 2 == 0 else cr, sizes[i]) for i, who in enumerate(cast)]
    else:
        guests = [Guest(i, wk if i % 2 == 0 else cr, sizes[i]) for i in range(8)]
    hosts = [Host(0, wk, (390, 664), "/host"), Host(1, cr, (393, 727), "/host")]
    tv = Phone("tv", cr, (1366, 768), "/screen")
    phones = guests + hosts
    start_tv()
    hosts[0].visit(url="/admin#more")
    have = hosts[0].js("() => [].map.call(document.querySelectorAll('#resets button'), b => b.textContent)") or []
    for label in RESETS:
        if label not in have:
            fail("a button the hosts need is not on the More tab", f"{label!r} not in {have}", hosts[0].page)
    hosts[0].visit()
    steps, calm, auction_on = 0, time.time(), False
    try:
        while time.time() - T0 < A.minutes * 60:
            steps += 1
            if stretched() and not auction_on:
                note("hosts", "the auction stretch begins")
                into_the_auction()
                auction_on, before, prev = True, None, None
            for x in phones:
                x.tick()
            roll = R.random()
            if roll < .72:
                R.choice(guests).step()
            elif roll < .94:
                R.choice(hosts).step()
            elif roll < .97:  # both hosts go for the big button together
                note("hosts", "both tap the main button")
                spots = [next((b for b in h.see() if b["id"] == "main"), None) for h in hosts]
                for h, b in zip(hosts, spots):
                    if b:
                        h.tap(b["x"], b["y"])
            elif roll < .985:
                note("tv", "reload")
                tv.page.reload()
                start_tv()
            else:
                note("server", "restart")
                server.kill()
                server.wait()
                server = serve()
                before = None
            rules()
            if time.time() - calm > 25:
                settled()
                calm = time.time()
        sure_undo()
        recover()
    finally:
        server.kill()
    print(f"seed {A.seed}: {steps} steps in {time.time() - T0:.0f} s, {len(broken)} rules broken")
    done = did()
    print(f"  the server took {done['bid']} bids, made {done['close']} sales, {done['cancel']} cancels and {done['undo']} undos")
    untested = [word for word, key in (("bids", "bid"), ("sales", "close"), ("undos", "undo")) if not done[key]]
    if untested:
        print(f"  auction not tested: no {', no '.join(untested)}")
    for r, d in broken.items():
        print(f"  {counts[r]:3}x {r} | first {d}")
    for w, n in wrong.most_common(12):
        print(f"  finger {n}x {w}")
sys.exit(bool(broken or untested))
