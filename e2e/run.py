"""Full-night rehearsal: 11 phones, the hosts' two phones and the big screen play every game and a 22-prize auction by tapping.

    PARTY_KEY=1225 PARTY_DATA=<empty folder> python e2e/practice.py 8812      the server it plays on
    PARTY_KEY=1225 python e2e/run.py [--base http://127.0.0.1:8812] [--wipe] [--quick] [--real] [--no-tv]

--real: the server is the party's own, with nothing sped up. All 11 join at the start and no trouble is staged in the quizzes (it needs the
practice server); the math race still reloads one phone and takes another offline.
--no-tv: no big screen here. Open /screen in another browser; the run waits for it, and before each movie for its clip to load.
What that screen shows is not checked.

One host uses /host (and the Players page); the other also plays, with the host code on their phone page.
The money is counted a second time by the Ledger of nights.py, from what the phones sent, and every balance any screen
shows is compared with it after each step.
It resets the games, so it refuses to start while real players are joined unless --wipe is given (which removes them).
Everyone it adds is named "TEST ..." and is removed at the end. Screenshots land in e2e/out/. Exit code 1 on any failure.
"""
import argparse
import asyncio
import json
import os
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.async_api import async_playwright

from nights import Ledger, raise_at
from words import WRITTEN

HERE = Path(__file__).parent
OUT = HERE / "out"
STATIC = HERE.parent / "app" / "static"
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
if sys.platform == "win32":  # below-normal priority, inherited by the browsers: someone may be using the computer
    import ctypes
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8812")
ap.add_argument("--wipe", action="store_true", help="remove real players too")
ap.add_argument("--quick", action="store_true", help="7 trivia and 3 movie questions instead of all of them")
ap.add_argument("--real", action="store_true", help="a server with nothing sped up: no staged trouble")
ap.add_argument("--no-tv", action="store_true", help="the big screen is open in another browser")
args = ap.parse_args()
BASE, KEY = args.base.rstrip("/"), os.environ["PARTY_KEY"]
HEAD = {"X-Key": KEY, "User-Agent": "curl/8.9"}
RNG = random.Random(7)

SMALL = {"viewport": {"width": 320, "height": 568}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
PHONES = [("TEST SE", "webkit", "iPhone SE"), ("TEST 13", "webkit", "iPhone 13"), ("TEST ProMax", "webkit", "iPhone 14 Pro Max"),
          ("TEST Mini", "webkit", "iPhone 12 Mini"), ("TEST iPad", "webkit", "iPad (gen 7)"), ("TEST Host", "webkit", "iPhone 14"),
          ("TEST Pixel", "chromium", "Pixel 7"), ("TEST Pixel5", "chromium", "Pixel 5"), ("TEST Galaxy", "chromium", "Galaxy S9+"),
          ("TEST Small", "chromium", SMALL), ("TEST Landscape", "chromium", "Pixel 7 landscape")]
LATE = "TEST Landscape"
HOSTING = "TEST Host"  # plays too: the host code is on this phone, which gives it the hosts' button
PRIZES = 22

results, layout = [], defaultdict(set)
picks, chosen = defaultdict(dict), defaultdict(dict)  # (game, question) -> name -> choice: what was tapped, what was sent
maths = {}  # name -> (answers, stopwatch) as last sent
typed = {}  # name -> the math answers as typed
leaks = []
books = Ledger()
KEYS = {}  # the answer key


def check(ok, what, detail=""):
    results.append((bool(ok), what))
    print(("  ok   " if ok else "  FAIL ") + what + (f"  [{detail}]" if detail and not ok else ""))
    return ok


def dollars(v):
    return f"${v:,}"


def squash(name):
    """The big screen breaks a long name over two lines where the space was."""
    return "".join(name.split())


def heard(name, path, body):
    """The server took this from a phone: it goes in our own books."""
    if path == "/api/math":
        if len(body["answers"]) >= len(maths.get(name, ([], 0))[0]):
            maths[name] = (body["answers"], body["t"])
    elif body["game"] in books.answers:
        game, q = body["game"], body["q"]
        chosen[game, q].setdefault(name, body["choice"])
        books.answers[game].setdefault(q, {}).setdefault(name, (body["choice"] == KEYS[game][q]["answer"], round(body["t"] * 100)))
        books.cache = None


def round_order(game):
    """Names in the order a finished round's board shows them."""
    rows = books.rows(game)
    return sorted(rows, key=lambda n: (-rows[n][0], rows[n][1], books.players.index(n)))


def leaky(s):
    return s.get("phase") == "open" and '"answer"' in json.dumps(s)


class Api:
    def __init__(self):
        self.c = httpx.AsyncClient(base_url=BASE, headers=HEAD, timeout=15)

    async def get(self, path, **params):
        r = await self.c.get(path, params=params)
        r.raise_for_status()
        return r.json()

    async def act(self, action, **kw):
        return await self.c.post("/api/host/act", json={"action": action, **kw})

    async def host(self):
        return await self.get("/api/host")

    async def until(self, cond, secs, every=0.25):
        end = time.time() + secs
        while True:
            h = await self.host()
            if cond(h) or time.time() > end:
                return h
            await asyncio.sleep(every)


# ---- real browsers

WATCH = """window.__seen = []; setInterval(function () {
  var h = document.querySelector('#app h2'), b = document.querySelector('#app button.choice:not([disabled])');
  if (h && b && (!__seen.length || __seen[__seen.length - 1][0] !== h.textContent + b.textContent)) __seen.push([h.textContent + b.textContent, Date.now()]);
}, 40);"""
MEASURE = """sel => { var de = document.documentElement, bad = [];
  if (de.scrollWidth > innerWidth + 1) bad.push('sideways scroll ' + de.scrollWidth + '>' + innerWidth);
  document.querySelectorAll(sel).forEach(function (b) { var r = b.getBoundingClientRect();
    if (r.bottom > innerHeight + 1 || r.top < -1 || r.right > innerWidth + 1 || r.left < -1) bad.push('off screen: "' + b.textContent.slice(0, 14) + '" bottom ' + Math.round(r.bottom) + ' of ' + innerHeight);
    if (r.height < 44 || r.width < 44) bad.push('small target ' + Math.round(r.width) + 'x' + Math.round(r.height)); });
  return bad; }"""
HAVE = "() => document.querySelector('#have').textContent"
ADMIN = """() => { var out = {}; document.querySelectorAll('#players .row').forEach(r => out[r.querySelector('.who').firstChild.textContent.replace(' (away)', '')] =
  [r.querySelector('.total').textContent, r.querySelector('.scores').textContent]); return out; }"""
HOSTROWS = """() => [...document.querySelectorAll('#now .row')].map(r => [r.querySelector('.who').firstChild.textContent, r.querySelector('.val').textContent])"""
HOSTSALES = """() => [...document.querySelectorAll('#sales .row, #older .row')].map(r => [r.querySelector('.who').firstChild.textContent,
  r.querySelector('.who .soft').textContent, r.querySelector('.val').textContent]).sort()"""
TVBALANCES = """() => Object.fromEntries([...document.querySelectorAll('#app .row.bal:not(.last)')].map(r =>
  [r.querySelector('.who').textContent.replace(/\\s+/g, ''), r.querySelector('b').textContent]))"""
TVROUND = """() => { var out = {}, sq = t => t.replace(/\\s+/g, ''), c = document.querySelector('#app .champcard');
  if (c) sq(c.querySelector('.champ').textContent).split('&').forEach(n => out[n] = c.querySelector('p.num').textContent);
  document.querySelectorAll('#app .row.card').forEach(r => out[sq(r.querySelector('.who').textContent)] = r.querySelector('.pts').textContent);
  return out; }"""
TVEVERYONE = """() => [...document.querySelectorAll('#app .runner')].map(r => [r.querySelector('.who').textContent.replace(/\\s+/g, ''), r.querySelector('b').textContent]).sort()"""


async def settle_on(page, js, want, secs=12):
    """What the page shows, once it is `want` or the time is up."""
    end = time.time() + secs
    while True:
        got = await page.evaluate(js)
        if got == want or time.time() > end:
            return got
        await asyncio.sleep(0.25)


async def shows(page, words, secs=12):
    """The words (spacing apart) that never appeared on this screen."""
    end = time.time() + secs
    while True:
        text = squash(await page.locator("#app").evaluate(WRITTEN))
        missing = [w for w in words if squash(w) not in text]
        if not missing or time.time() > end:
            return missing
        await asyncio.sleep(0.25)


async def rules(pages, js, what):
    """Every one of these lines, taken from the page's own list, is on every one of these screens."""
    pages = [p for p in pages if p.page]  # not a big screen that is somewhere else
    if not pages:
        return
    lines = await pages[0].page.evaluate(js)
    async def look(p):
        missing = await shows(p.page, lines, 4)
        if missing and await p.page.evaluate("document.body.className") == "pick":  # came in the middle of a game: a bear first, before the next one
            await p.pick()
        return missing and await shows(p.page, lines)

    missing = await asyncio.gather(*map(look, pages))
    bad = [f"{p.name}: {m}" for p, m in zip(pages, missing) if m]
    check(lines and not bad, f"{what}: all {len(lines)} lines shown on {', '.join(p.name for p in pages) if len(pages) < 3 else f'{len(pages)} phones'}", "; ".join(bad)[:400])


async def gold_rules(pages, game, what):
    """A round's rules, with what there is to win until the first scored round is won and never after it."""
    first = game in ("warmup", "trivia")
    await rules(pages, f"RULES.{game}" + (".concat(GOLDEN)" if first else ""), what)
    if not first:
        shown = [p.name for p in pages if p.page and squash(await p.page.evaluate("GOLDEN")) in squash(await p.page.locator("#app").evaluate(WRITTEN))]
        check(not shown, f"{what}: the golden bear is not offered as a prize", str(shown))


class Phone:
    def __init__(self, name, browser, opts):
        self.name, self.browser, self.opts, self.errors = name, browser, opts, []
        self.alive, self.shots = args.real or name != LATE, set()  # the latecomer isn't here yet
        self.page = None

    async def open(self):
        self.ctx = await self.browser.new_context(**self.opts)
        self.page = await self.ctx.new_page()
        self.page.set_default_timeout(15000)
        await self.page.add_init_script(WATCH)
        if self.name == HOSTING:
            await self.page.add_init_script(f"localStorage.setItem('party-key', '{KEY}')")
        self.page.on("pageerror", lambda e: "cdn-cgi" in str(e) or "access control" in str(e) or self.errors.append(str(e)))
        self.page.on("dialog", lambda d: self.errors.append("dialog " + d.message))
        self.page.on("response", lambda r: asyncio.ensure_future(self.peek(r)) if "/api/" in r.url else None)
        await self.page.goto(BASE + "/")

    async def peek(self, r):
        path = urlsplit(r.url).path
        try:
            if path == "/api/state" and leaky(await r.json()):
                leaks.append(self.name)
            elif path in ("/api/answer", "/api/math") and r.status == 200:
                heard(self.name, path, r.request.post_data_json)
        except Exception:
            pass  # body gone because the page navigated or went offline

    async def tap(self, loc):
        await (loc.tap() if self.opts.get("has_touch") else loc.click())

    async def join(self, name=None):
        await self.page.fill("#app input", name or self.name)
        await self.tap(self.page.locator("#app button.go"))

    async def pick(self):
        await self.tap(self.page.locator("#app .head:not([disabled])").first)
        await self.page.wait_for_selector("#mybear .go:not([disabled])")
        await self.measure("pick", "#mybear button")
        await self.shot("pick")
        await self.tap(self.page.locator("#mybear .go"))

    async def shot(self, state):
        if self.page and state not in self.shots:
            self.shots.add(state)
            await self.page.screenshot(path=str(OUT / f"{self.name[5:]}-{state}.png"))

    async def measure(self, state, sel):
        for b in await self.page.evaluate(MEASURE, sel):
            layout[self.name].add(f"{state}: {b}")

    async def question(self, text, choices):
        await self.page.wait_for_function(
            "([t, c, n]) => { var h = document.querySelector('#app h2'), b = document.querySelectorAll('#app button.choice:not([disabled])');"
            " return h && h.textContent === t && b.length === n && b[0].textContent.slice(1) === c; }", arg=[text, choices[0], len(choices)], timeout=20000)

    async def answer(self, game, q, item, pause=0.0):
        await self.question(item["text"], item["choices"])
        await self.measure(f"{game} question", "#app button.choice")
        await self.shot(f"{game}-question")
        await asyncio.sleep(pause)
        c = item["answer"] if RNG.random() < 0.65 else RNG.randrange(len(item["choices"]))
        await self.tap(self.page.locator("#app button.choice").nth(c))
        picks[game, q][self.name] = c
        # on the party's own server the last answer shows the result at once: "Look up!", never "Locked in"
        await self.page.wait_for_function("() => (document.querySelector('#app h2') || {}).textContent === 'Locked in' || (document.querySelector('#app h1') || {}).textContent === 'Look up!'")
        await self.shot(f"{game}-locked")

    async def text(self):
        return await self.page.locator("#app").evaluate(WRITTEN)


class Host(Phone):
    async def login(self):
        self.ctx = await self.browser.new_context(**self.opts)
        self.page = await self.open_page("/host")
        await self.page.fill("#code", KEY)
        await self.tap(self.page.locator("#enter"))
        await self.page.wait_for_selector("#main")
        self.players = await self.open_page("/admin")  # the Players page, on the same phone

    async def open_page(self, path):
        page = await self.ctx.new_page()
        page.set_default_timeout(15000)
        page.on("pageerror", lambda e: "cdn-cgi" in str(e) or "access control" in str(e) or self.errors.append(str(e)))
        await page.goto(BASE + path)
        return page

    async def game(self, g, api):
        if not await self.page.is_visible("#games"):
            await self.tap(self.page.locator("#other"))
        await self.tap(self.page.locator(f".tabs [data-game={g}]"))
        h = await api.until(lambda h: h["game"] == g, 5)
        check(h["game"] == g, f"host tab opens {g}")


async def press(api, who, cond, what, reads=None):
    """The hosts' big button, on the host page or on the playing host's phone, until the server gets where we want.
    reads: wait for these words on it first. The other host's page can be a second behind, still showing the last step."""
    label = h = None
    for attempt in range(4):
        await who.page.wait_for_function("w => { var b = document.querySelector('#main'); return b && b.offsetParent && !b.disabled && (!w || b.textContent === w); }",
                                         arg=reads, timeout=30000)
        label = await who.page.text_content("#main")  # as written: the style sheet puts it in capitals
        closes = (await api.host())["auction"]["closes_at"] if label == "Sell now" else None
        await who.tap(who.page.locator("#main"))
        if who.name == HOSTING and label == "Sell now":  # under the host's own bid buttons it takes two taps
            check(await who.page.text_content("#main") == "Tap again to sell" and (await api.host())["auction"]["phase"] == "open",
                  "one tap on 'Sell now' on the playing host's phone sells nothing", f"{await who.page.text_content('#main')!r} {(await api.host())['auction']}"[:300])
            await asyncio.sleep(0.6)
            await who.tap(who.page.locator("#main"))
        h = await api.until(cond, 3)
        if cond(h):
            if closes:  # the clock sells too: a tap that did nothing must not pass for a sale
                check(h["now"] < closes, f"{what}: 'Sell now' sold it before the clock ran out", f"seen {h['now'] - closes:+.1f} s from the clock's end")
            return h
        if attempt == 0:
            check(False, f"{who.name}'s first tap gets to {what}", f"button {label!r}")
    check(False, f"{who.name}'s main button gets to {what}", f"button {label!r}")
    raise RuntimeError("host stuck")


def at(phase, q=None):
    return lambda h: h.get("phase") == phase and (q is None or h["q"] == q)


def auction_at(phase, prize=None):
    return lambda h: h["game"] == "auction" and h["auction"]["phase"] == phase and (prize is None or h["auction"]["prize"] == prize)


# ---- every balance, everywhere

async def balances(phones, host, what):
    """Every phone and the Players page show what our books say."""
    books.cache = None
    want, earned = books.money(), books.earned()
    here = [p for p in phones if p.alive and p.name in books.players]
    got = await asyncio.gather(*(settle_on(p.page, HAVE, f"You have {dollars(want[p.name])}") for p in here))
    bad = [f"{p.name} shows {g!r}, books {dollars(want[p.name])}" for p, g in zip(here, got) if g != f"You have {dollars(want[p.name])}"]
    rows = {n: [dollars(want[n]), f"Trivia {dollars(earned['trivia'][n])} · Movies {dollars(earned['movies'][n])} · Math {dollars(earned['math'][n])}"] for n in books.players}
    admin = await settle_on(host.players, ADMIN, rows)
    bad += [f"Players page {n}: {admin.get(n)}, books {rows[n]}" for n in rows if admin.get(n) != rows[n]]
    check(not bad, f"{what}: every balance on {len(here)} phones and the Players page", "; ".join(bad)[:500])


async def host_top(host, what, game=None):
    """The host page's top three: of a finished round, else of the whole evening."""
    books.cache = None
    if game:
        paid = books.earned()[game]
        top = [n for n in round_order(game) if paid[n]][:3]
        want = [[n, dollars(paid[n])] for n in top]
    else:
        money = books.money()
        want = [[n, dollars(money[n])] for n in sorted(books.players, key=lambda n: (-money[n], books.players.index(n))) if money[n]][:3]
    got = await settle_on(host.page, HOSTROWS, want)
    check(got == want, f"{what}: the host page's top three", f"{got}, books {want}")


async def tv_round(tv, game):
    if not tv.page:
        return
    books.cache = None
    paid = books.earned()[game]
    want = {squash(n): dollars(paid[n]) for n in round_order(game)[:10] if paid[n]}
    got = await settle_on(tv.page, TVROUND, want)
    check(got == want, f"{game}: the big screen's winners and their money", f"{got}, books {want}")


async def round_done(phones, host, tv, game):
    """A finished round: money on every screen, and how to win on every phone."""
    books.cache = None  # the round bonus is in now
    live = [p for p in phones if p.alive]
    await rules(live, "SCORING.map(r => r[0] + r[1])", f"after {game}, how to win")
    if game in books.answers:
        paid = books.earned()[game]
        places = books.round_board(game)
        # only the top ten hear their place; the others just the money
        missing = await asyncio.gather(*(shows(p.page, [dollars(paid[p.name]) + (" this round" if places[p.name][2] <= 10 else "")]) for p in live))
        check(not any(missing), f"{game}: every phone shows what the round paid it", str([(p.name, m) for p, m in zip(live, missing) if m])[:300])
        await tv_round(tv, game)
        await host_top(host, game, game)
    elif game == "warmup":
        await host_top(host, game)
    await balances(phones, host, f"{game} finished")


async def quiz(api, host, tv, phones, game, count, events):
    """One round through the hosts' buttons; `events` maps a question number to extra trouble."""
    await gold_rules([p for p in phones if p.alive], game, f"{game} rules on the phones")
    await gold_rules([tv], game, f"{game} rules on the big screen")
    await balances(phones, host, f"{game} released")
    await host_top(host, f"{game} released")
    gaps = []
    for q in range(count):
        item = KEYS[game][q]
        if game == "movies" and not tv.page:  # a host waits for "Next clip is loaded"
            h = await api.until(lambda h: h.get("clip_ready"), 30)
            check(h.get("clip_ready"), f"movies {q + 1}: the big screen has the clip loaded")
        h = await press(api, host, at("open", q), f"{game} question {q + 1}")
        busy = await events[q](item, q) if q in events else set()
        live = [p for p in phones if p.alive]
        todo = [p for p in live if p.name not in busy]
        # one after another, far enough apart that who was faster is never in doubt
        order = RNG.sample(range(len(todo)), len(todo))
        done = await asyncio.gather(*(p.answer(game, q, item, 0.2 + 0.15 * k) for p, k in zip(todo, order)), return_exceptions=True)
        for p, e in zip(todo, done):
            if isinstance(e, Exception):
                check(False, f"{p.name} answered {game} {q + 1}", str(e).splitlines()[0])
        if q == 0 and game == "movies" and tv.page:
            await tv.page.wait_for_timeout(1500)
            await tv.shot("movies-clip")
        if ("after", q) in events:
            await events["after", q](item, q)
        # same question on every phone, how far apart did it appear?
        if q not in events:
            seen = []
            for p in live:
                t = await p.page.evaluate("t => { var r = (window.__seen || []).filter(x => x[0].indexOf(t) === 0).pop(); return r && r[1]; }", item["text"] + "A" + item["choices"][0])
                if t:
                    seen.append(t)
            if len(seen) == len(live):
                gaps.append((max(seen) - min(seen)) / 1000)
        h = await api.host()
        if h["phase"] == "open":
            h = await api.until(lambda h: not h.get("waiting_names"), 40)
            if h.get("waiting_names"):
                check(False, f"{game} {q + 1}: everyone's answer landed", str(h["waiting_names"]))
                await api.act("reveal", force=True)
            elif h["phase"] == "open":  # the party's own server may have shown it by itself
                await press(api, host, at("revealed", q), f"{game} {q + 1} revealed")
        h = await api.host()
        if game not in books.answers:  # the warm-up pays nothing
            await balances(phones, host, f"{game} question")
            continue
        books.revealed[game].add(q)
        books.cache = None
        sent = chosen[game, q]
        end = time.time() + 3
        while sent != picks[game, q] and time.time() < end:
            await asyncio.sleep(0.25)
        if sent != picks[game, q]:
            check(False, f"{game} {q + 1}: each phone sent what was tapped, and none was lost", f"tapped {picks[game, q]}, sent {sent}")
        right = {n for n, (ok, _) in books.answers[game].get(q, {}).items() if ok}
        if {r["name"] for r in h["fastest"]} != right:
            check(False, f"{game} {q + 1}: right answers match what was tapped", f"server {sorted(r['name'] for r in h['fastest'])}, books {sorted(right)}")
        board, pay = books.round_board(game), books.pay(game, q)
        for p in live:  # phones hold "Look up!" for 3 s
            paid, _, place = board[p.name]
            want = [f"This round: {dollars(paid)}, {nth(place)} place" if place <= 10 else f"{dollars(paid)} this round"] + ([f"+{dollars(pay[p.name])}"] if p.name in pay else [])
            missing = await shows(p.page, want)
            if missing:
                check(False, f"{p.name} shows its money after {game} {q + 1}", f"wanted {missing}, shows {(await p.text())[-80:]!r}")
            if q < 3:
                await p.measure(f"{game} reveal", "#none")
                await p.shot(f"{game}-reveal")
        await balances(phones, host, f"{game} question {q + 1}")
        if q == 0:
            await asyncio.gather(host.shot(f"{game}-reveal"), tv.shot(f"{game}-reveal"))
    if gaps:
        check(max(gaps) <= 1.5, f"{game}: phones show each question together (worst gap {max(gaps):.2f} s, median {statistics.median(gaps):.2f} s)")


def nth(n):
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


# ---- the auction

async def bid(p, how):
    """One bid by tapping. how: "big" (the smallest raise), 0 or 1 (a jump button) or "typed". The buttons must offer our own amounts."""
    top = books.bids[-1][1] if books.bids else 0
    step, jumps = raise_at(top)
    lowest, raises = top + step, [top + j for j in jumps]
    have = books.money()[p.name]
    page = p.page
    await page.wait_for_function("w => { var b = document.querySelector('#foot .go.bid span'); return b && b.textContent === w[0] && !b.parentNode.disabled"
                                 " && [...document.querySelectorAll('#foot .raise span')].map(e => e.textContent).join() === w[1]; }",
                                 arg=[f"Bid {dollars(lowest)}", ",".join(map(dollars, raises))])
    await p.measure("bidding", "#app button")
    await p.shot("bidding")
    amount = lowest
    if how in (0, 1) and raises[how] <= have:
        amount, button = raises[how], page.locator("#foot .raise button").nth(how)
    elif how == "typed":
        amount = min(lowest + 7, have)
        await p.tap(page.locator("#foot .other"))
        for d in str(amount):
            await p.tap(page.locator(f"#foot .pad button:text-is('{d}')"))
        await p.measure("number pad", "#app button")
        await p.shot("typed")
        button = page.locator("#foot button.go.bid:not(.why)")
        check(await button.text_content() == f"Bid {dollars(amount)}", f"{p.name}'s number pad offers the amount typed", await button.text_content())
    else:
        button = page.locator("#foot .go.bid")
    async with page.expect_response(lambda r: r.url.endswith("/api/bid")) as got:
        await p.tap(button)
    r = await got.value
    ok = r.status == 200 and r.request.post_data_json["amount"] == amount
    if not ok:
        check(False, f"{p.name}'s bid of {dollars(amount)} is taken", f"{r.status} {await r.text()} sent {r.request.post_data_json}")
        return
    before = books.bids[-1][0] if books.bids else None
    books.bids.append((p.name, amount))
    missing = await shows(page, ["You're winning", dollars(amount)])
    check(not missing, f"{p.name} is told it is winning at {dollars(amount)}", str(missing))
    return before


async def auction_money(phones, host, tv, what):
    """Between prizes: phones, Players page, big screen, and the host page's sales and money in the room."""
    await balances(phones, host, what)
    money = books.money()
    want = {squash(n): dollars(money[n]) for n in books.players}
    if tv.page:
        got = await settle_on(tv.page, TVBALANCES, want)
        check(got == want, f"{what}: every balance on the big screen", str({n: (got.get(n), v) for n, v in want.items() if got.get(n) != v}))
    sales = sorted([f"Prize {p}", n, dollars(a)] for p, (n, a) in books.sales.items())
    got = await settle_on(host.page, HOSTSALES, sales)
    room = f"{dollars(sum(money.values()))} in the room"
    each = await settle_on(host.page, f"() => document.querySelector('#each').textContent.slice(0, {len(room)})", room)
    check(got == sales and each == room, f"{what}: the host page's sales and money in the room", f"{got} / {each!r}, books {sales} / {room!r}")


async def prize(api, phones, host, tv, n, hows, end, starter, again=False):
    """One prize from Start to its end. end: "sell", "clock" (let it run out), "cancel" or "none" (nobody bids)."""
    if again:  # one tap, even right as the last sale leaves the screen: the server takes it
        await host.tap(host.page.locator(f"#tools button:text-is('Start Prize {n} again')"))
        h = await api.until(auction_at("open", n), 5)
        check(auction_at("open", n)(h), f"prize {n} starts again from the host page")
    else:
        await press(api, starter, auction_at("open", n), f"prize {n}", f"Start Prize {n}")
    books.phase, books.prize, books.bids = "open", n, []
    outbid = {}
    for how in hows:
        money, top = books.money(), books.bids[-1][1] if books.bids else 0
        lowest = top + raise_at(top)[0]
        can = [p for p in phones if money[p.name] >= lowest and (not books.bids or p.name != books.bids[-1][0])]
        if not can:
            break
        # a war is fought by the two richest
        p = max(can, key=lambda p: money[p.name]) if len(hows) > 4 else RNG.choice(can)
        before = await bid(p, how)
        if before and before not in outbid:
            q = next(x for x in phones if x.name == before)
            outbid[before] = missing = await shows(q.page, ["Outbid!"], 4)
            check(not missing, f"{before} is told it was outbid", str(missing))
            await q.shot("outbid")
        if len(books.bids) == 1 and tv.page:
            want = f"() => [document.querySelector('#app .d.amt').textContent, document.querySelector('#app .d.who').textContent.replace(/\\s+/g, '')]"
            high = [dollars(books.bids[-1][1]), squash(books.bids[-1][0])]
            got = await settle_on(tv.page, want, high, 4)
            check(got == high, f"prize {n}: the big screen has the high bid", f"{got}, books {high}")
            await tv.shot("bidding")
    if end == "sell" and args.real:
        h = await api.host()
        left = h["auction"]["closes_at"] - h["now"]
        if left < 3:  # too late for a tap: recorded, and the real clock sells it
            check(False, f"prize {n}: still time to tap 'Sell now'", f"{left:.1f} s left")
            end = "clock"
    if end == "sell":
        await press(api, starter, lambda h: h["auction"]["phase"] != "open", f"prize {n} sold", "Sell now")
    elif end == "clock":
        await api.until(lambda h: h["auction"]["phase"] != "open", 25)
    elif end == "none":
        await api.until(auction_at("passed", n), 25)
    elif end == "cancel":
        button = host.page.locator("#tools button")
        await host.tap(button)
        await asyncio.sleep(0.6)
        await host.tap(button)
        await api.until(auction_at("between", n), 5)
    if end == "cancel":
        books.phase, books.bids = "between", []
        check((await api.host())["auction"]["phase"] == "between", f"prize {n} cancelled with a bid standing")
    else:
        books.close(0)
        a = (await api.host())["auction"]
        if books.bids:
            name, amount = books.bids[-1]
            winner = next(p for p in phones if p.name == name)
            other = RNG.choice([p for p in phones if p.name != name])
            checks = [(winner, ["You won", f"Prize {n}", dollars(amount), "Come and get it."]), (other, ["Sold", name, f"Prize {n} for {dollars(amount)}"]),
                      (tv, ["Sold", name, dollars(amount)])]
            checks = [c for c in checks if c[0].page]
            missing = await asyncio.gather(*(shows(p.page, w, 4) for p, w in checks))
            head = f"{name} pays {dollars(amount)}"
            line = await settle_on(host.page, f"() => document.querySelector('#now').textContent.indexOf({json.dumps(head)}) >= 0", True, 4)
            check(not any(missing) and line, f"prize {n}: sold to the high bid, told to the winner, a loser{', the big screen' if tv.page else ''} and the host",
                  str([(p.name, m) for (p, _), m in zip(checks, missing) if m]) + f" host {line}")
            await asyncio.gather(winner.shot("won"), tv.shot("sold"), host.shot("sold"))
        else:
            missing = await asyncio.gather(*(shows(p.page, ["No bids"], 4) for p in (*phones, tv) if p.page))
            check(end == "none" and a["phase"] == "passed" and not any(missing), f"prize {n}: nobody bid, every {'screen' if tv.page else 'phone'} says so", str(missing))
    await auction_money(phones, host, tv, f"prize {n} {end}")


async def auction(api, host, tv, phones):
    player = next(p for p in phones if p.name == HOSTING)
    await press(api, host, lambda h: h["game"] == "auction", "the auction")
    await auction_money(phones, host, tv, "the auction opens")
    await host.page.fill("#prizes", str(PRIZES))
    await host.tap(host.page.locator("#count button"))
    await api.until(lambda h: h["auction"]["prizes"] == PRIZES, 5)
    await host.shot("prize-count")
    await press(api, player, auction_at("rules"), "the auction rules", "Show the auction rules")
    await rules(phones, f"auctionRules({PRIZES})", "auction rules on the phones")
    await rules([tv], f"auctionRules({PRIZES})", "auction rules on the big screen")
    await asyncio.gather(tv.shot("auction-rules"), *(p.shot("auction-rules") for p in phones))
    await balances(phones, host, "auction rules")

    cycle = (["big", "typed"], ["big", 0], [1, "big"], ["typed", 1])
    special = {3: ([1] * 8, "sell"), 5: ([], "none"), 8: (["big", 0], "clock"), 9: (["big"], "cancel")}
    for n in range(1, PRIZES + 1):
        hows, end = special.get(n, (cycle[n % 4], "sell"))
        await prize(api, phones, host, tv, n, hows, end, player if n % 2 == 0 else host)
        if n == 12 and n in books.sales:  # a mistake: the newest sale is taken back from the host page
            button = host.page.locator("#sales .row button")
            await host.tap(button)
            await asyncio.sleep(0.6)
            await host.tap(button)
            await api.until(lambda h: all(x["prize"] != n for x in h["auction"]["sales"]), 8)
            del books.sales[n]
            await host.shot("undone")
            await auction_money(phones, host, tv, f"sale of prize {n} undone")
    for n in (5, 9, 12):  # passed, cancelled, undone
        await prize(api, phones, host, tv, n, ["big"], "sell", host, again=True)
    check(sorted(books.sales) == list(range(1, PRIZES + 1)), f"all {PRIZES} prizes have an owner", str(sorted(books.sales)))


async def final(api, host, tv, phones):
    """Money left over is worth nothing: no phone puts anyone in order of it. The big screen goes by what was won in the games."""
    await press(api, host, lambda h: h["game"] == "final", "the end", "Finish the auction")
    money = books.money()
    ordinal = re.compile(r"\b\d+(st|nd|rd|th)\b|\bplace\b|You won!|Top 3", re.I)
    ranked = []
    for p in phones:
        mine = sorted((n, a) for n, (name, a) in books.sales.items() if name == p.name)
        want = ["Champion of the night", "That's a wrap" if mine else "No prizes this time", f"Left over: {dollars(money[p.name])}"] + [f"Prize {n} for {dollars(a)}" for n, a in mine]
        missing = await shows(p.page, want)
        check(not missing, f"{p.name}: the final screen lists what it won and what is left", str(missing))
        if ordinal.search(await p.text()):
            ranked.append(p.name)
        await p.measure("final", "#none")
        await p.shot("final")
    await balances(phones, host, "the night is over")
    if tv.page:
        ends = (await api.get("/api/tv"))["ranking"]
        crowned = [r["name"] for r in ends if r["place"] == 1 and r["won"] > 0]
        want = sorted([squash(r["name"]), dollars(r["won"])] for r in ends if r["name"] not in crowned)
        got = await settle_on(tv.page, TVEVERYONE, want, 60)
        check(got == want, "big screen: everyone beside the champion, with what they won in the games", f"{got}, server {want}")
        check([sorted(r["prizes"]) for r in ends] == [sorted(p for p, (n, a) in books.sales.items() if n == r["name"]) for r in ends], "and the prizes each one bought", str(ends)[:300])
        await tv.shot("final")
    said = await host.page.locator("#now").text_content()
    check("Results are showing" in said, "host page says the results are showing", said)
    if ordinal.search(said):
        ranked.append("host page")
    sales = sorted([f"Prize {p}", n, dollars(a)] for p, (n, a) in books.sales.items())
    check(await settle_on(host.page, HOSTSALES, sales) == sales, "host page lists who won what")
    check(not ranked, "leftover money ranks nobody at the end", str(ranked))
    await host.shot("final")


def static_check():
    """Old phones: does the script parse as 2017 JavaScript, and does anything need newer than iOS 13 Safari?"""
    tools = Path(tempfile.gettempdir()) / "party-acorn"
    tools.mkdir(exist_ok=True)
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    if not (tools / "node_modules" / "acorn").exists():
        subprocess.run([npm, "install", "--silent", "--prefix", str(tools), "acorn@8"], check=True, capture_output=True)
    newer = {r"\.replaceAll\(": "replaceAll (iOS 13.4)", r"\.at\(": ".at() (15.4)", r"replaceChildren": "replaceChildren (14)", r"structuredClone": "structuredClone (15.4)",
             r"randomUUID": "randomUUID (15.4)", r"Promise\.any": "Promise.any (14)", r"AbortSignal\.timeout": "AbortSignal.timeout (16)", r"ResizeObserver": "ResizeObserver (13.4)",
             r"aspect-ratio\s*:": "aspect-ratio (15)", r"[;{\s]inset\s*:": "inset (14.1)", r":has\(": ":has (15.4)", r":where\(|:is\(": ":is/:where (14)", r"clamp\(": "clamp() (13.4)",
             r"color-mix": "color-mix (16.2)", r"[;{\s]gap\s*:": "flex gap (14.1)", r"\bshowModal\b|<dialog": "dialog (15.4)", r"@layer": "@layer (15.4)", r"[^-]overflow\s*:\s*clip": "overflow: clip (16)"}
    for f in sorted(STATIC.glob("*.*")):
        if f.suffix not in (".js", ".html", ".css"):
            continue
        src = f.read_text(encoding="utf-8")
        code = src if f.suffix == ".js" else "\n".join(re.findall(r"<script>(.*?)</script>", src, re.S)) if f.suffix == ".html" else ""
        if code:
            r = subprocess.run(["node", "-e", "require('acorn').parse(require('fs').readFileSync(0,'utf8'),{ecmaVersion:2017})"], input=code.encode(), cwd=tools, capture_output=True)
            check(r.returncode == 0, f"{f.name} parses as ES2017", r.stderr.decode()[-200:])
        hits = [label for rx, label in newer.items() if re.search(rx, src)]
        if f.name != "screen.html":  # the big screen is the laptop, never an old phone
            check(not hits, f"{f.name} uses nothing newer than iOS 13", ", ".join(hits))


async def tidy(api, action, **kw):
    """A cleanup step. A refusal is reported and the rest still happens."""
    try:
        r = await api.act(action, **kw)
        if r.status_code != 200:
            check(False, f"cleanup: {action}", f"{r.status_code} {r.text[:200]}")
    except httpx.HTTPError as e:
        check(False, f"cleanup: {action}", repr(e))


async def night(pw, api):
    KEYS.update(await api.get("/api/key"))
    n_trivia, n_movies = (7, 3) if args.quick else (len(KEYS["trivia"]), len(KEYS["movies"]))
    here = await api.host()
    real = [p["name"] for p in here["players"] if not p["name"].startswith("TEST")]
    if real and not args.wipe:
        sys.exit(f"Real players are joined ({', '.join(real)}). This rehearsal resets the games; pass --wipe if that's fine.")
    await api.act("empty")  # also forgets removed players, so nobody is asked "Is that you?" about an earlier rehearsal

    engines = {"webkit": await pw.webkit.launch(), "chromium": await pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])}
    phones = [Phone(n, engines[e], dict(pw.devices[d]) if isinstance(d, str) else d) for n, e, d in PHONES]
    by = {p.name: p for p in phones}
    host = Host("TEST hostpage", engines["webkit"], dict(pw.devices["iPhone 14"]))
    tv = Phone("TEST screen", engines["chromium"], {"viewport": {"width": 1366, "height": 768}})
    try:
        await host.login()
        if args.no_tv:
            print(f"Open {BASE}/screen in your own browser now, type the host code and start it. Waiting up to 5 minutes.")
        else:
            await tv.open()
            await tv.page.goto(BASE + "/screen")
            if await tv.page.locator("#code").is_visible():
                await tv.page.fill("#code", KEY)
            await tv.page.click("#begin")
        on = await api.until(lambda h: h.get("screen_on"), 300 if args.no_tv else 10)
        check(on.get("screen_on"), "host sees the big screen is on")

        print("\n== joining")
        early = [p for p in phones if p.alive]
        await asyncio.gather(*(p.open() for p in early))
        for p in early:
            await p.measure("join", "#app button")
            await p.shot("join")
        await rules([p for p in early if p.name != HOSTING], "[TEAM]", "join screen")
        for p in early:  # one at a time, so the order they joined in is known
            await p.join()
            await p.pick()
            await p.page.wait_for_function("() => (document.querySelector('#app h1') || {}).textContent === \"You're in!\"")
            books.players.append(p.name)
            await p.shot("lobby")
        h = await api.until(lambda h: h["joined"] == len(early), 15)
        check(h["joined"] == len(early), f"{len(early)} players joined")
        await rules(early, "SCORING.map(r => r[0] + r[1]).concat(LENGTH)", "waiting to start, how to win and how long")
        await rules([tv], "[LENGTH, TEAM]", "join screen on the big screen")
        await balances(phones, host, "joining")
        await host_top(host, "joining")
        await asyncio.gather(tv.shot("lobby"), host.shot("lobby"))

        print("\n== warm-up")
        await press(api, host, lambda h: h["game"] == "warmup", "the warm-up")
        await quiz(api, host, tv, phones, "warmup", 1, {})
        await press(api, host, at("done"), "the warm-up finished")
        await round_done(phones, host, tv, "warmup")

        # ---- trouble during trivia
        async def hold_up(item, q):
            slow, fast = by["TEST 13"], by["TEST Pixel"]
            await fast.question(item["text"], item["choices"])
            await fast.page.evaluate("() => { var b = document.querySelectorAll('#app button.choice'); b[2].click(); b[1].click(); b[2].click(); }")
            picks["trivia", q][fast.name] = 2
            return {slow.name, fast.name}

        async def hold_up_after(item, q):
            h = await api.until(lambda h: h["waiting_names"] == ["TEST 13"], 15)
            check(h["waiting_names"] == ["TEST 13"], "host is told exactly who is still answering", str(h["waiting_names"]))
            await asyncio.sleep(1.5)
            check("TEST 13" in await host.page.inner_text("#waiting"), "host's phone lists the person still answering")
            await host.shot("waiting")
            await tv.shot("waiting")
            if await host.page.locator("#main").is_enabled():
                await host.tap(host.page.locator("#main"))
            a, b = await api.act("reveal"), await api.act("next")
            h = await api.host()
            check((h["phase"], h["q"], a.status_code, b.status_code) == ("open", 0, 409, 409), "host cannot move on while someone is still answering")
            await by["TEST 13"].answer("trivia", q, item)

        async def reloads(item, q):
            se, gal = by["TEST SE"], by["TEST Galaxy"]
            await se.question(item["text"], item["choices"])
            await se.page.reload()
            await se.answer("trivia", q, item)
            await gal.answer("trivia", q, item)
            await gal.page.reload()
            await gal.page.wait_for_function("() => (document.querySelector('#app h2') || {}).textContent === 'Locked in'")
            mine = await gal.page.locator("#app .choice.mine").inner_text()
            check(item["choices"][picks["trivia", q]["TEST Galaxy"]] in mine, "reloading mid-question keeps the locked answer, and an unanswered phone can still answer")
            return {"TEST SE", "TEST Galaxy"}

        async def drop(item, q):
            p, c = by["TEST Pixel"], (item["answer"])
            await p.question(item["text"], item["choices"])
            await p.ctx.set_offline(True)
            await p.tap(p.page.locator("#app button.choice").nth(c))
            await asyncio.sleep(3)  # under the 5 s of network delay the server forgives, so the stopwatch still counts
            h = await api.host()
            check("TEST Pixel" in h["waiting_names"], "(control) an offline phone's answer has not arrived yet")
            await p.ctx.set_offline(False)
            h = await api.until(lambda h: "TEST Pixel" not in h["waiting_names"], 12)
            check("TEST Pixel" not in h["waiting_names"], "an answer tapped with no signal lands once the phone is back online")
            picks["trivia", q][p.name] = c
            await by[LATE].open()  # starts typing now, joins on the next question
            await by[LATE].page.fill("#app input", "TEST half a na")
            return {p.name}

        async def latecomer(item, q):
            p = by[LATE]
            check(await p.page.input_value("#app input") == "TEST half a na", "a new question does not wipe the name a latecomer is typing")
            await p.shot("join")
            await p.join("test se")
            await p.page.wait_for_function("() => /already playing/.test((document.querySelector('.err') || {}).textContent)")
            check(True, "a duplicate name is refused with a clear message")
            await p.join()
            await p.question(item["text"], item["choices"])
            p.alive = True
            books.players.append(p.name)
            books.cache = None
            check(True, "a latecomer joins mid-question and gets the current question")
            await p.answer("trivia", q, item)
            return {p.name}

        async def dies(item, q):
            p = by["TEST iPad"]
            await p.ctx.close()
            p.alive, t0 = False, time.time()
            others = [x for x in phones if x.alive]
            await asyncio.gather(*(x.answer("trivia", q, item, 0.15 * k) for k, x in enumerate(others)))
            h = await api.until(lambda h: not h["waiting_names"], 45)
            check(not h["waiting_names"], f"a dead phone stops holding up the game ({time.time() - t0:.0f} s after it vanished)", str(h["waiting_names"]))
            return {x.name for x in phones}

        async def back(item, q):
            p = by["TEST iPad"]
            before = next(r["score"] for r in (await api.host())["players"] if r["name"] == p.name)
            await p.open()
            await p.join()
            await p.page.wait_for_selector("text=Is that you?")
            await p.tap(p.page.locator("text=Yes, that's me"))
            await p.question(item["text"], item["choices"])
            p.alive = True
            rows = [r for r in (await api.host())["players"] if r["name"] == p.name]
            check(len(rows) == 1 and rows[0]["score"] == before, "the same person rejoining from a fresh browser gets their name and money back")
            await p.answer("trivia", q, item)
            return {p.name}

        async def skip_one(item, q):
            p = by["TEST Small"]
            others = [x for x in phones if x.alive and x is not p]
            await p.question(item["text"], item["choices"])
            await asyncio.gather(*(x.answer("trivia", q, item, 0.15 * k) for k, x in enumerate(others)))
            await api.until(lambda h: h["waiting_names"] == [p.name], 15)
            force = host.page.locator("#force")
            await force.wait_for(state="visible")
            await host.tap(force)
            await asyncio.sleep(0.6)
            check((await api.host())["phase"] == "open", "one tap on 'reveal anyway' does nothing yet")
            await host.tap(force)
            h = await api.until(lambda h: h["phase"] == "revealed", 5)
            check(h["phase"] == "revealed", "second tap on 'reveal anyway' reveals without the missing person")
            check(not await shows(p.page, ["No answer"]), "the person who was skipped sees 'No answer'")
            return {x.name for x in phones}

        events = {0: hold_up, ("after", 0): hold_up_after, 1: reloads, 2: drop, 3: latecomer, 4: dies, 5: back, 6: skip_one}
        for game, count, trouble in (("trivia", n_trivia, {} if args.real else events), ("movies", n_movies, {})):
            print(f"\n== {game}")
            if args.quick and game == "movies":
                await host.game(game, api)  # a round left early pays its bonus once the hosts are elsewhere
                books.paid_bonus.add("trivia")
            else:
                await press(api, host, lambda h: h["game"] == game, game)
            await quiz(api, host, tv, phones, game, count, trouble)
            if not args.quick:
                await press(api, host, at("done"), f"{game} winners")
                if game == "movies":
                    check((await api.act("next")).status_code == 409, "Next is refused after the last movie")
                books.paid_bonus.add(game)
                await asyncio.gather(tv.shot(f"{game}-done"), host.shot(f"{game}-done"), *(p.shot(f"{game}-done") for p in phones))
                await round_done(phones, host, tv, game)

        print("\n== math")
        if args.quick:
            await host.game("math", api)
            books.paid_bonus.add("movies")
        else:
            await press(api, host, lambda h: h["game"] == "math", "the math race")
        await gold_rules(phones, "math", "math rules on the phones")
        await gold_rules([tv], "math", "math rules on the big screen")
        await balances(phones, host, "math released")
        await asyncio.gather(tv.shot("math-intro"), *(p.shot("math-intro") for p in phones))
        await press(api, host, at("open"), "the race")

        async def typist(p, wrong):
            await p.page.wait_for_selector("#typed", timeout=20000)
            await p.measure("math", "#app .pad button")
            await p.shot("math")
            pad = p.page.locator("#app .pad button")
            order = "123456789<0>"
            typed[p.name] = []
            for j, pr in enumerate(KEYS["math"]):
                if p.name == "TEST ProMax" and j == 8:
                    await p.page.reload()
                    await p.page.wait_for_selector("#typed")
                    check("9 of 15" in await p.text(), "reloading mid-race returns to the same problem", (await p.text())[:40])
                if p.name == "TEST Pixel" and j == 5:
                    await p.ctx.set_offline(True)
                if p.name == "TEST Pixel" and j == 9:
                    await p.ctx.set_offline(False)
                val = pr["answer"] + (j < wrong)
                shown = await p.page.inner_text(".problem")
                if shown != pr["text"]:
                    check(False, f"{p.name} math problem {j + 1} in order", shown)
                for d in str(val):
                    await p.tap(pad.nth(order.index(d)))
                if await p.page.inner_text("#typed") != str(val):
                    check(False, f"{p.name} keypad typed {val}", await p.page.inner_text("#typed"))
                await p.tap(pad.nth(order.index(">")))
                typed[p.name].append(val)
            # the last to finish may go straight to "Look up!": the party's own server ends the race by itself
            await p.page.wait_for_function("() => /^(Finished!|Look up!)$/.test((document.querySelector('#app h1') || {}).textContent) || /of 15 right/.test(document.querySelector('#app').textContent)")
            await p.shot("math-finished")

        run = asyncio.gather(*(typist(p, i % 4) for i, p in enumerate(phones)), return_exceptions=True)
        await asyncio.sleep(9)
        await asyncio.gather(tv.shot("math-race"), host.shot("math-race"))
        for p, e in zip(phones, await run):
            if isinstance(e, Exception):
                check(False, f"{p.name} finished the math race", str(e).splitlines()[0])
        h = await api.until(lambda h: not h["waiting_names"], 60)
        check(not h["waiting_names"], "all math sheets arrived complete, including from the phone that lost signal", str(h["waiting_names"]))
        if (await api.host())["phase"] != "done":  # the party's own server ends the race by itself
            await press(api, host, at("done"), "the math results")
        h = await api.host()
        sent = {n: v for n, (v, _) in maths.items()}
        check(sent == typed, "math: each phone sent exactly what was typed on it",
              str({n: (typed.get(n), sent.get(n)) for n in {*typed, *sent} if typed.get(n) != sent.get(n)})[:500])
        for name, (v, t) in maths.items():
            books.math[name] = (sum(x == p["answer"] for x, p in zip(v, KEYS["math"])), round(t * 100))
        books.math_done, books.cache = True, None
        right = {n: r for n, (r, _) in books.math.items()}
        check({r["name"]: r["right"] for r in h["race"]} == right and len(right) == len(PHONES), "math scores match an independent count")
        for p in phones:
            place = 1 + sum((-r, t) < (-books.math[p.name][0], books.math[p.name][1]) for r, t in books.math.values())  # a tie shares the better place
            await p.page.wait_for_function("() => /of 15 right/.test(document.querySelector('#app').textContent)")
            t = await p.text()
            shown = re.findall(r"\b(\d+)(?:st|nd|rd|th) place", t)
            if f"{right[p.name]} of 15 right" not in t or shown != ([str(place)] if place <= 10 else []):
                check(False, f"{p.name} shows its math result", f"want {right[p.name]} right, place {place}: {t!r}")
            await p.shot("math-done")
        await asyncio.gather(tv.shot("math-done"), host.shot("math-done"))
        await rules(phones, "SCORING.map(r => r[0] + r[1])", "after math, how to win")
        await tv_round(tv, "math")
        await balances(phones, host, "math finished")

        print("\n== auction")
        await auction(api, host, tv, phones)
        print("\n== final")
        await final(api, host, tv, phones)

        for p in [*phones, host, *([tv] if tv.page else [])]:
            errs = [e for e in p.errors if "youtube" not in e.lower()]
            check(not errs, f"{p.name}: no script errors", "; ".join(errs)[:300])
        check(not leaks, "no phone was ever sent an answer before the reveal", str(set(leaks)))
        for p in phones:
            check(not layout[p.name], f"{p.name}: everything fits, no scrolling, big enough buttons", " | ".join(sorted(layout[p.name]))[:500])
    except Exception:
        for p in [*phones, host, tv]:
            try:
                await p.page.screenshot(path=str(OUT / f"{p.name[5:]}-CRASH.png"))
            except Exception:
                pass
        raise
    finally:
        try:
            await tidy(api, "reset")
            for p in (await api.host())["players"]:
                if p["name"].startswith("TEST"):
                    await tidy(api, "kick", n=p["n"])
            if not (await api.host())["players"]:
                await tidy(api, "empty")
        finally:
            for e in engines.values():
                await e.close()


async def go():
    OUT.mkdir(exist_ok=True)
    for f in OUT.glob("*.png"):
        f.unlink()
    static_check()
    api = Api()
    try:
        async with async_playwright() as pw:
            await night(pw, api)
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(False, "rehearsal ran to the end", repr(e).splitlines()[0][:300])
    left = [p["name"] for p in (await api.host())["players"] if p["name"].startswith("TEST")]
    check(not left, "test players removed", str(left))
    bad = [w for ok, w in results if not ok]
    print(f"{len(results) - len(bad)} passed, {len(bad)} failed" + ("\nNOT CHECKED: big screen" if args.no_tv else "") + "".join("\n  FAIL " + w for w in bad))
    sys.exit(1 if bad else 0)


asyncio.run(go())
