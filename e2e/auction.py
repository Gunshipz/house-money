"""The auction under trouble, with several real pages acting on one server at once: four guests' phones, two hosts'
phones, the hosts' Players page and the big screen, against a throwaway local server with its own empty data folder.

    python e2e/auction.py                  every case (about six minutes, half of it one long bidding war)
    python e2e/auction.py offline restart  only those cases

The script keeps its own count of every balance and every sale, from what it made happen. After each case every page has to
agree with that count, no balance may be below zero and every sold prize has exactly one owner. What one page does alone
is in phones.py, screens.py and admin.py and is not repeated here. Exit code 1 if anything failed.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

from bears import pick_if_asked

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "auction"
OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
PORT, KEY = 8851, "1225"
B, DATA = f"http://127.0.0.1:{PORT}", tempfile.mkdtemp()
AWAY = 6  # a phone silent this long counts as gone, so "the same name on another phone" doesn't take half a minute
api = httpx.Client(base_url=B, headers={"X-Key": KEY}, timeout=10)
bad, errors, phones, replies, sent = [], [], {}, [], []
# what reaches the buttons of a phone, for a tap that makes no bid
SPY = """() => { window.__taps = []; if (window.__spy) return; window.__spy = 1; ['pointerdown', 'click'].forEach(t => document.addEventListener(t, e => {
  const b = e.target.closest && e.target.closest('button'); window.__taps.push([t, b ? b.textContent : e.target.className, !!(b && b.disabled), e.detail]); }, true)); }"""
money, owned = {}, {}  # the script's own count: dollars by name, and prize -> (name, price)


def serve():
    proc = subprocess.Popen([sys.executable, "-c", f"import app.main as m, uvicorn; m.AWAY = {AWAY}; uvicorn.run(m.app, port={PORT}, log_level='critical')"],
                            cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": DATA}, creationflags=0x08000000 if os.name == "nt" else 0)
    for _ in range(100):
        try:
            api.get("/api/state")
            return proc
        except httpx.TransportError:
            time.sleep(.1)
    raise SystemExit("server did not start")


def check(what, ok, detail=""):
    print("  ok  " if ok else "  FAIL", what, "" if ok else detail)
    if not ok:
        bad.append(what)
    return bool(ok)


def pause(seconds):
    """Wait inside Playwright, so routes and page events keep being served."""
    idle.wait_for_timeout(max(0, seconds) * 1000)


def until(cond, secs=10):
    end = time.time() + secs
    while True:
        if cond():
            return True
        if time.time() > end:
            return False
        pause(.1)


def host_state():
    return api.get("/api/host").json()


def now():
    """The auction as the server has it."""
    return host_state()["auction"]


def high():
    h = now()["high"]
    return h and (h["name"], h["amount"])


def step(price):
    """The smallest raise in the rules, written out here on purpose."""
    return 100 if price >= 600 else 50 if price >= 300 else 25 if price >= 100 else 10


def clock_after(bids):
    return 8 if bids else 20


# ---------------------------------------------------------------- the count

def won(prize, name, amount):
    assert prize not in owned, f"prize {prize} already has an owner"
    owned[prize] = (name, amount)
    money[name] -= amount


def undone(prize):
    name, amount = owned.pop(prize)
    money[name] += amount


def give(target, *names):
    """A host's correction, so a case starts with the money it needs."""
    for name in names:
        n = next(p["n"] for p in host_state()["players"] if p["name"] == name)
        api.post("/api/host/edit", json={"n": n, "name": name, "money": target - money[name]}).raise_for_status()
        money[name] = target


def disagreements():
    """Everything that any page shows differently from the script's count."""
    out, h = [], host_state()
    server = {p["name"]: p["score"] for p in h["players"]}
    if server != money:
        out.append(f"server balances {server}, counted {money}")
    sales = h["auction"]["sales"]
    if len({x["prize"] for x in sales}) != len(sales):
        out.append(f"a prize with two owners: {sales}")
    if {x["prize"]: (x["name"], x["amount"]) for x in sales} != owned:
        out.append(f"server sales {sales}, counted {owned}")
    for name, pg in phones.items():
        have = pg.locator("#have").text_content()
        if have != f"You have ${money[name]:,}":
            out.append(f"{name}'s phone says {have!r}, counted ${money[name]:,}")
        mine = sorted(f"Prize {p} for ${amount:,}" for p, (who, amount) in owned.items() if who == name)
        listed = sorted(pg.locator("#app .card.rules p:has(strong)").all_text_contents())
        if listed != mine:
            out.append(f"{name}'s phone lists {listed}, counted {mine}")
    want = wanted_money()
    screen = dict(tv.evaluate("[].map.call(document.querySelectorAll('#app .a.row.bal'), r => [r.querySelector('.who').textContent, r.querySelector('b').textContent])"))
    if screen != want:
        out.append(f"big screen {screen}, counted {want}")
    return out + players_page() + host_pages()


def wanted_money():
    return {name: f"${m:,}" for name, m in money.items()}


def players_page():
    players = dict(keeper.evaluate("[].map.call(document.querySelectorAll('#players .row'), r => [r.querySelector('.who').firstChild.textContent.replace(' (away)', ''), r.querySelector('.total').textContent])"))
    return [] if players == wanted_money() else [f"Players page {players}, counted {wanted_money()}"]


def host_pages():
    out = []
    rows = sorted((f"Prize {p}", name, f"${amount:,}") for p, (name, amount) in owned.items())
    for i, pg in enumerate(hosts):
        shown = sorted(tuple(r) for r in pg.evaluate("""[].map.call(document.querySelectorAll('#sales .row, #older .row'), r =>
            [r.querySelector('.who').firstChild.textContent, r.querySelector('.who .soft').textContent, r.querySelector('.val').textContent])"""))
        if shown != rows:
            out.append(f"host {i + 1} lists {shown}, counted {rows}")
    return out


def audit(label):
    """Once the bidding has left the screens, every page agrees with the count."""
    until(lambda: now()["phase"] in ("rules", "between"), 30)
    seen = []

    def agree():
        seen[:] = disagreements()
        return not seen

    check(f"{label}: every page agrees on every balance and sale", until(agree, 8), "; ".join(seen)[:900])
    check(f"{label}: no balance below zero", min(p["score"] for p in host_state()["players"]) >= 0 and min(money.values()) >= 0, str(money))


# ---------------------------------------------------------------- hands

def watch(pg, who):
    pg.on("pageerror", lambda e: "access control" in str(e) or errors.append(f"{who}: {e}"))
    pg.on("request", lambda r: "/api/bid" in r.url and sent.append((who, r.post_data_json)))
    pg.on("response", lambda r: r.request.method == "POST" and ("/api/bid" in r.url or "/api/host/act" in r.url)
          and replies.append((who, r.request.post_data_json, r.status)))
    return pg


def device(browser, kind, who, path="", context=None):
    pg = watch((context or browser.new_context(**P.devices[kind])).new_page(), who)
    pg.goto(B + path)
    return pg


def join(pg, name):
    pg.fill("#app input", name)
    pg.locator("#app button.go").tap()
    pick_if_asked(pg)
    pg.locator("#app input").wait_for(state="detached")  # not the name: a bidding screen doesn't show it


def button(pg):
    """What the big bid button says, when it can be tapped."""
    loc = pg.locator("#foot .bid:not([disabled]) span")
    return loc.text_content() if loc.count() else None


def ready(pg, amount, secs=8):
    return until(lambda: button(pg) == f"Bid ${amount:,}", secs)


def tap_bid(pg, amount, hold=None):
    """A real finger on the big button, then wait for the server to have it. hold: waits for the moment to tap. It runs
    after the script has looked at the page, so those looks can't make a last-second tap late."""
    assert ready(pg, amount), f"no button for ${amount}: {pg.locator('#app').text_content()[:120]}"
    pg.evaluate(SPY)
    if hold:
        hold()
    left, out, back, began = now()["closes_at"] - time.time(), len(sent), len(replies), time.time()
    try:
        pg.locator("#foot .bid").tap()
        ok = until(lambda: (high() or ("", 0))[1] == amount, 5)
    except Exception as e:
        ok = str(e)
    if ok is not True:
        print(f"  TAP made no bid of ${amount}: {left:.2f} s were left, waited {time.time() - began:.1f} s, {ok if ok else ''}")
        print(f"      on the button: {pg.evaluate('window.__taps')}\n      sent: {sent[out:]}\n      replies: {replies[back:]}")
        print(f"      screen: {pg.locator('#app').text_content()[:300]!r}\n      server: {now()['phase']} {high()}")
        raise AssertionError(f"${amount} did not reach the server: {high()}")


def press(pg, text):
    """Wait for a host button with these words, then tap it."""
    b = pg.locator(f"button:text-is('{text}'):not([disabled])")
    b.first.wait_for(timeout=15000)
    b.first.tap()


def at_once(*taps, secs=.8):
    """Each (page, button text) is clicked at the same moment by the clock all the pages share."""
    for pg, text in taps:
        pg.locator(f"button:text-is('{text}'):not([disabled])").first.wait_for(timeout=15000)
    at = int((time.time() + secs) * 1000)
    for pg, text in taps:
        pg.evaluate("([t, at]) => setTimeout(() => [].find.call(document.querySelectorAll('button'), b => b.textContent === t && !b.disabled).click(), at - Date.now())", [text, at])
    pause(secs + 1.5)


def next_prize():
    return now()["next"]


def start(prize=None, host=None):
    """A host's tap on Start, then the phones' buttons."""
    again = prize is not None
    prize = prize or next_prize()
    host = host or hosts[0]
    # a page still showing the last sale would be told "already moved on": wait for it, as a host reading the screen does
    until(lambda: not (host.locator("#now h2").all_text_contents() or [""])[0].endswith(" sold"), 8)
    mark = len(replies)
    press(host, f"Start Prize {prize}" + (" again" if again else ""))
    assert until(lambda: now()["phase"] == "open" and now()["prize"] == prize, 5), f"prize {prize} did not start: {now()['phase']}, {said(mark, 'start')}"
    return prize


def sell(prize, name, amount):
    check(f"prize {prize}: the high bid before Sell now is {name}'s ${amount}", high() == (name, amount), str(high()))
    press(hosts[0], "Sell now")
    assert until(lambda: now()["phase"] != "open", 5), "Sell now did not sell"
    won(prize, name, amount)


def cancel():
    press(hosts[0], "Cancel this one")
    pause(.7)  # one quick double tap is not a yes
    press(hosts[0], "Tap again to confirm")
    assert until(lambda: now()["phase"] != "open", 5), "Cancel did not cancel"


def said(since, action=None):
    """(who, status) of every bid answered since, or of every host tap of one action."""
    return [(who, status) for who, body, status in replies[since:] if body.get("action") == action]


# ---------------------------------------------------------------- cases

def case_war():
    """Two guests who only ever raise by the smallest amount, each waiting to the last second."""
    ann, bo = phones["Ann"], phones["Bo"]
    give(1100, "Ann", "Bo")
    prize, began = start(), time.time()
    price, bids, wrong, calls, shown, cut = 0, 0, [], set(), [], []

    def connected(pg):
        return not pg.locator("#offline:visible").count() and "Reconnecting" not in pg.locator("#app").text_content()

    while True:
        name, pg = (("Ann", ann), ("Bo", bo))[bids % 2]
        amount = price + step(price)
        if amount > money[name]:
            break
        if not ready(pg, amount):
            wrong.append(f"bid {bids + 1}: {name}'s button says {button(pg)!r}, the rules say ${amount}")
            break
        def last_second():
            end = now()["closes_at"]
            while time.time() < end - .9:
                calls.add(tv.evaluate("(document.querySelector('#app .price .lab') || {}).textContent"))
                pause(.1)

        tap_bid(pg, amount, last_second if bids else None)
        price, bids = amount, bids + 1
        a = now()
        left = a["closes_at"] - time.time()
        if a["clock"] != clock_after(bids) or not clock_after(bids) - 1 <= left <= clock_after(bids) + .1:
            wrong.append(f"bid {bids}: clock {a['clock']} with {left:.1f} s left, the rules say {clock_after(bids)}")
        secs = pg.locator("#where b")  # it read 1 just before the tap: anything near the full clock means it started over
        if until(lambda: secs.count() and clock_after(bids) - 1 <= int(secs.text_content()) <= clock_after(bids), 1.5):
            shown.append(bids)
        if not (until(lambda: pg.locator("#hi.win").count() and connected(pg), 2) and button(pg) is None):
            cut.append(bids)
    check("war: every raise and every clock is what the rules say", not wrong, "; ".join(wrong[:4]))
    check("war: the phone's countdown starts over after every raise, and shrinks", len(shown) == bids, f"{len(shown)} of {bids}")
    check("war: the leader's phone has no button and is connected", not cut, f"not so after bids {cut[:8]}")
    loser = ("Ann", ann, "Bo", bo)[0 if bids % 2 == 0 else 2]
    lp = phones[loser]
    check("war: the one who can't raise is connected and has no button to tap", until(lambda: lp.locator("#hi.out, #hi:not(.win)").count() and button(lp) is None and connected(lp), 3),
          f"{button(lp)!r} {lp.locator('#hi').text_content()}")
    check("war: it ends", until(lambda: now()["phase"] != "open", 12), now()["phase"])
    took = time.time() - began
    winner = ("Ann", "Bo")[(bids - 1) % 2]
    won(prize, winner, price)
    print(f"       the war: {bids} bids, {took:.0f} s from Start to sold, ${price:,} at the end")
    check("war: no longer than its clocks add up to", took <= 20 + 8 * bids, f"{took:.0f} s")
    check("war: the big screen called it", {"Going once", "Going twice"} <= calls, str(calls))
    audit("war")


def case_together():
    ann, bo = phones["Ann"], phones["Bo"]
    give(500, "Ann", "Bo")
    for round_ in (1, 2, 3):
        prize = start()
        assert ready(ann, 10) and ready(bo, 10)
        mark = len(replies)
        at = int((time.time() + .8) * 1000)
        for pg in (ann, bo):
            pg.evaluate("at => setTimeout(() => document.querySelector('#foot .bid').click(), at - Date.now())", at)
        until(lambda: len(said(mark)) >= 2, 5)
        got = said(mark)
        if not check(f"same instant {round_}: both phones sent it, one got it", sorted(s for _, s in got) == [200, 409], str(got)):
            cancel()
            continue
        winner = next(who for who, s in got if s == 200)
        loser = "Bo" if winner == "Ann" else "Ann"
        check(f"same instant {round_}: the server has one bid of $10", high() == (winner, 10) and not now()["last"], f"{high()} {now()['last']}")
        check(f"same instant {round_}: the other is told the new price", until(lambda: f"{winner} is at $10 now." in phones[loser].locator("#hi").text_content(), 3),
              phones[loser].locator("#hi").text_content())
        check(f"same instant {round_}: the winner is told so", until(lambda: phones[winner].locator("#hi.win").count() == 1, 3))
        sell(prize, winner, 10)
        audit(f"same instant {round_}")


def case_lastsecond():
    ann, bo = phones["Ann"], phones["Bo"]
    give(500, "Ann", "Bo")
    prize = start()
    tap_bid(ann, 10)
    assert ready(bo, 20)
    end = now()["closes_at"]
    pause(end - .6 - time.time())
    bo.locator("#foot .bid").tap()
    tapped = time.time()
    took = until(lambda: high() == ("Bo", 20), 3)
    a = now()
    check(f"last second: a bid {end - tapped:.2f} s before zero counts", took and tapped < end, f"{a['phase']} {high()}")
    check("last second: and restarts the clock", a["closes_at"] > end and 7.5 <= a["closes_at"] - time.time() <= 9.1, f"{a['closes_at'] - time.time():.1f} s left")
    check("last second: the big screen's clock starts over", until(lambda: int(tv.locator("#app .tclock strong").text_content() or 0) >= 7, 3))

    assert ready(ann, 30)
    pid = ann.evaluate("localStorage.getItem('party-pid')")
    old = api.get("/api/state", params={"pid": pid}).json()
    ann.route("**/api/state**", lambda r: r.fulfill(json={**old, "now": time.time()}))  # a phone a moment behind: the button is still there
    pause(old["auction"]["closes_at"] + .2 - time.time())
    mark = len(replies)
    check("just after zero: (control) the button is still on the phone", button(ann) == "Bid $30", str(button(ann)))
    ann.locator("#foot .bid").tap()
    until(lambda: said(mark), 5)
    check("just after zero: the bid is refused", said(mark) == [("Ann", 409)], str(said(mark)))
    ann.unroute("**/api/state**")
    check("just after zero: the phone says so", until(lambda: "Bidding is closed." in ann.locator("#app").text_content(), 3), ann.locator("#app").text_content()[:150])
    ann.screenshot(path=str(OUT / "after-zero.png"))
    won(prize, "Bo", 20)
    audit("last second")


def case_dies():
    give(500, "Cy")
    cy = phones.pop("Cy")
    prize = start()
    tap_bid(cy, 10)
    context = cy.context
    cy.close()
    check("phone dies: the prize still sells to the high bidder", until(lambda: now()["phase"] != "open", 14) and any(s["prize"] == prize and s["name"] == "Cy" for s in now()["sales"]), str(now()["sales"]))
    won(prize, "Cy", 10)
    until(lambda: now()["phase"] == "between", 10)
    phones["Cy"] = device(None, None, "Cy", context=context)
    phones["Cy"].locator("#who:visible").wait_for()
    audit("phone dies, same phone opens the page again")

    phones.pop("Cy").context.close()
    pause(AWAY + 1)
    other = device(cr, "Pixel 5", "Cy")  # a borrowed phone that knows nothing: only the name
    other.fill("#app input", "Cy")
    other.locator("#app button.go").tap()
    other.locator("button:text-is(\"Yes, that's me\"):not([disabled])").tap()
    other.locator("#who:visible").wait_for()
    phones["Cy"] = other
    audit("phone dies, another phone types the same name")


GIVE_UP = 5  # seconds after the tap, a bid the server never answered is dropped for good


def offline_bid(di, amount):
    """Di taps with no signal: the phone holds the bid and keeps trying. Returns when the finger landed."""
    assert ready(di, amount)
    di.context.set_offline(True)
    di.locator("#foot .bid").tap()
    tapped = time.time()
    check(f"offline: the phone says ${amount} is on its way, not that it counted", until(lambda: f"Sending ${amount}" in di.locator("#hi").text_content(), 3) and not di.locator("#hi.win").count(),
          di.locator("#hi").text_content())
    return tapped


def case_offline():
    ann, bo, di = phones["Ann"], phones["Bo"], phones["Di"]
    give(500, "Ann", "Bo", "Di")
    # back while the phone is still trying: the next prize is on already, so this is done by the hosts in a hurry
    first = start()
    tap_bid(ann, 10)
    tapped = offline_bid(di, 20)
    api.post("/api/host/act", json={"action": "sell"}).raise_for_status()
    won(first, "Ann", 10)
    second = next_prize()
    api.post("/api/host/act", json={"action": "start", "n": second}).raise_for_status()
    mark = len(replies)
    di.context.set_offline(False)
    until(lambda: said(mark), 15)
    check("offline, back in a later prize: the old bid is refused", said(mark)[:1] == [("Di", 409)], f"{said(mark)}, {time.time() - tapped:.1f} s after the tap")
    check("offline, back in a later prize: nothing lands on it", high() is None and now()["prize"] == second, str(high()))
    check("offline, back in a later prize: the phone shows the prize that is on", until(lambda: f"Prize {second} of" in di.locator("#where").text_content() and button(di) == "Bid $10", 8),
          di.locator("#where").text_content())
    cancel()
    audit("offline")

    # the same prize number, run a second time: a tap made for the first run must not turn into a bid in the second
    prize = start()
    tap_bid(ann, 10)
    tapped = offline_bid(di, 20)
    cancel()
    start(prize)
    pause(tapped + GIVE_UP + .5 - time.time())
    mark = len(replies)
    di.context.set_offline(False)
    pause(3)
    check("offline, prize cancelled and started again: the bid from before the cancel does not count", high() is None,
          f"server has {high()} on prize {prize}, which nobody has bid on since it started again; reply {said(mark)}")
    check("offline: the phone says the bid may not have gone through", "may not have gone through" in di.locator("#app").text_content(), di.locator("#app").text_content()[:200])
    di.screenshot(path=str(OUT / "old-bid-on-restarted-prize.png"))
    cancel()
    audit("offline over a cancel")


def case_restart():
    global srv
    ann, bo = phones["Ann"], phones["Bo"]
    give(500, "Ann", "Bo")

    def kill():
        srv.kill()
        srv.wait()

    prize = start()
    tap_bid(ann, 10)
    tap_bid(bo, 20)
    kill()
    pause(12)  # longer than the clock that was running
    check("restart: the pages say they are reconnecting", all(pg.locator("#offline:visible").count() for pg in (ann, bo, tv, *hosts)))
    check("restart: no phone offers a bid or a countdown on old news", all("Reconnecting" in pg.locator("#hi").text_content() and button(pg) is None and not pg.locator("#where b").count() for pg in (ann, bo)),
          f"{ann.locator('#hi').text_content()} / {button(ann)!r}")
    srv = serve()
    a = now()
    left = a["closes_at"] - time.time()
    check("restart: same prize, same high bid", (a["phase"], a["prize"], high()) == ("open", prize, ("Bo", 20)), f"{a['phase']} {a['prize']} {high()}")
    check(f"restart: a full clock ({left:.1f} s of {clock_after(2)})", clock_after(2) - 1.5 <= left <= clock_after(2) + .1)
    check("restart: the phones carry on by themselves", until(lambda: not ann.locator("#offline:visible").count() and bo.locator("#hi.win").count() and button(ann) == "Bid $30", 6),
          f"{button(ann)!r} / {bo.locator('#hi').text_content()}")
    check("restart: the big screen carries on", until(lambda: tv.locator("#app .price .amt").count() and tv.locator("#app .price .amt").text_content() == "$20" and not tv.locator("#offline:visible").count(), 4))
    check("restart: both hosts' pages carry on", until(lambda: all(pg.locator("#main:text-is('Sell now'):not([disabled])").count() for pg in hosts), 4))
    sell(prize, "Bo", 20)
    audit("restart with a clock running")

    prize = start()
    tap_bid(ann, 10)
    assert ready(bo, 20)
    mark = len(replies)
    kill()
    bo.locator("#foot .bid").tap()  # mid-bid: the server is gone as the finger lands
    pause(1)
    check("restart mid-bid: the phone does not say it counted", not bo.locator("#hi.win").count() and "Sending $20" in bo.locator("#hi").text_content(), bo.locator("#hi").text_content())
    srv = serve()
    # whether the server is back inside the five seconds depends on the computer: either way the phone has to tell the truth
    gave_up = lambda: "may not have gone through" in bo.locator("#app").text_content()
    until(lambda: bo.locator("#hi.win").count() or gave_up(), 7)
    landed = high() == ("Bo", 20)
    print(f"       the bid tapped while the server was down {'arrived' if landed else 'was given up'}")
    check("restart mid-bid: the bid arrives once, or the phone says it may not have gone through",
          (bo.locator("#hi.win").count() == 1 and [x["amount"] for x in now()["last"]] == [10]) if landed else (gave_up() and high() == ("Ann", 10) and not bo.locator("#hi.win").count()),
          f"{high()} {said(mark)} {bo.locator('#app').text_content()[:150]}")
    sell(prize, *(("Bo", 20) if landed else ("Ann", 10)))
    audit("restart mid-bid")

    prize = start()
    tap_bid(ann, 10)
    assert ready(bo, 20)
    kill()
    bo.locator("#foot .bid").tap()
    pause(GIVE_UP + 1)
    srv = serve()
    check("restart too slow for the bid: the phone says it may not have gone through", until(lambda: "may not have gone through" in bo.locator("#app").text_content(), 4), bo.locator("#app").text_content()[:200])
    pause(2)
    check("restart too slow for the bid: it never arrives later", high() == ("Ann", 10), str(high()))
    sell(prize, "Ann", 10)
    audit("restart, bid given up")


def case_hosts():
    ann, (one, two) = phones["Ann"], hosts
    give(500, "Ann")

    def one_of_two(label, mark, actions):
        got = [(who, s) for a in actions for who, s in said(mark, a)]
        return check(f"{label}: one action happens, the other host's is turned down", sorted(s for _, s in got) == [200, 409], str(got))

    prize = next_prize()
    mark = len(replies)
    at_once((one, f"Start Prize {prize}"), (two, f"Start Prize {prize}"))
    one_of_two("both tap Start", mark, ["start"])
    check("both tap Start: that prize is open and the next one is untouched", (now()["phase"], now()["prize"], next_prize()) == ("open", prize, prize + 1), f"{now()['phase']} {now()['prize']} {next_prize()}")

    tap_bid(ann, 10)
    mark = len(replies)
    at_once((one, "Sell now"), (two, "Sell now"))
    one_of_two("both tap Sell now", mark, ["sell"])
    won(prize, "Ann", 10)
    audit("both tap Sell now")

    def both_confirm(first, second):
        """Both hosts arm their button, then confirm at the same moment."""
        for pg, text in ((one, first), (two, second)):
            if text == "Cancel this one":
                press(pg, text)
        pause(.8)
        mark = len(replies)
        at_once((one, "Tap again to confirm" if first == "Cancel this one" else first), (two, "Tap again to confirm" if second == "Cancel this one" else second), secs=.3)
        return mark

    prize = start()
    tap_bid(ann, 10)
    mark = both_confirm("Cancel this one", "Cancel this one")
    one_of_two("both tap Cancel", mark, ["cancel"])
    check("both tap Cancel: nobody pays and the prize can be started again", now()["phase"] == "between" and prize in now()["again"], f"{now()['phase']} {now()['again']}")
    audit("both tap Cancel")

    start(prize)
    tap_bid(ann, 10)
    mark = both_confirm("Sell now", "Cancel this one")
    one_of_two("one taps Sell now as the other taps Cancel", mark, ["sell", "cancel"])
    if 200 in [s for _, s in said(mark, "sell")]:
        won(prize, "Ann", 10)
    audit("Sell now against Cancel")

    # Undo from one host while the other starts the next prize
    old = start()
    tap_bid(ann, 10)
    sell(old, "Ann", 10)
    nxt = next_prize()
    undo = one.locator(f".row:has(.who:has-text('Prize {old}')) button:not([disabled])")
    undo.wait_for(timeout=15000)
    undo.tap()
    two.locator(f"button:text-is('Start Prize {nxt}'):not([disabled])").wait_for(timeout=15000)
    pause(.8)
    mark = len(replies)
    at_once((one, "Tap again to confirm"), (two, f"Start Prize {nxt}"), secs=.3)
    undos, starts = ([s for _, s in said(mark, a)] for a in ("undo", "start"))
    check("Undo against Start: the undo happens, and the Start too unless the undo got there first", undos == [200] and starts in ([200], [409]), str(replies[mark:]))
    if starts == [409]:  # act() turns down a tap that saw a sale which is gone by then; that host taps again
        at_once((two, f"Start Prize {nxt}"), secs=.3)
    undone(old)
    check("Undo against Start: the next prize is open and the undone one can run again", (now()["phase"], now()["prize"]) == ("open", nxt) and old in now()["again"], f"{now()['phase']} {now()['prize']} {now()['again']}")
    cancel()
    audit("Undo against Start")


def case_aftersale():
    """start() waits for a page to catch up after a sale. A host doesn't: this page is held a moment behind on purpose."""
    ann, one = phones["Ann"], hosts[0]
    give(500, "Ann")
    prize = start()
    tap_bid(ann, 10)
    sell(prize, "Ann", 10)
    one.locator(f"#now h2:text-is('Prize {prize} sold')").wait_for()
    old = api.get("/api/host").json()
    one.route("**/api/host", lambda r: r.fulfill(json={**old, "now": time.time()}))
    until(lambda: now()["phase"] == "between", 10)
    nxt, mark = next_prize(), len(replies)
    press(one, f"Start Prize {nxt}")
    opened = until(lambda: (now()["phase"], now()["prize"]) == ("open", nxt), 4)
    check("Start tapped just as a sale leaves the screen: the first tap opens the prize", opened,
          f"{said(mark, 'start')} {one.locator('#err').text_content()!r}")
    one.unroute("**/api/host")
    if opened:
        cancel()
    audit("Start after a sale")


def case_playinghost():
    cy = phones["Cy"]
    give(500, "Cy")
    cy.evaluate(f"localStorage.setItem('party-key', '{KEY}')")
    cy.reload()
    prize = next_prize()
    press(cy, f"Start Prize {prize}")
    check("playing host: starts a prize from their own phone", until(lambda: (now()["phase"], now()["prize"]) == ("open", prize), 5))
    tap_bid(cy, 10)
    check("playing host: bids from the same phone", until(lambda: cy.locator("#hi.win").count() == 1, 3))
    press(cy, "Sell now")
    pause(.7)
    check("playing host: one tap under their own bid buttons does not sell", now()["phase"] == "open", now()["phase"])
    press(cy, "Tap again to sell")
    check("playing host: sells from the same phone", until(lambda: now()["phase"] != "open", 5))
    won(prize, "Cy", 10)
    check("playing host: and is told they won", until(lambda: "You won" in cy.locator("#app").text_content(), 4), cy.locator("#app").text_content()[:120])
    audit("playing host")
    cy.evaluate("localStorage.removeItem('party-key')")
    cy.reload()
    cy.locator("#who:visible").wait_for()


def case_latecomer():
    ann, bo = phones["Ann"], phones["Bo"]
    give(500, "Ann", "Bo")
    eve = device(wk, "iPhone SE", "Eve")
    eve.fill("#app input", "Eve")  # typed already: a prize's clock is shorter than opening a page and typing a name
    prize = start()
    tap_bid(ann, 10)
    assert ready(bo, 20)
    bo.locator("#foot .raise button:has-text('$60')").tap()
    assert until(lambda: high() == ("Bo", 60), 5)
    eve.locator("#app button.go").tap()
    eve.locator("#app input").wait_for(state="detached")
    money["Eve"] = 100
    phones["Eve"] = eve
    check("joins mid-bid: sees the bidding with $100", until(lambda: button(eve) == "Bid $70" and eve.locator("#have").text_content() == "You have $100", 5), str(button(eve)))
    eve.locator("#foot .other").tap()
    for digit in "100":
        eve.locator(f"#foot .pad button:text-is('{digit}')").tap()
    eve.locator("#foot .bid:not([disabled])").wait_for()
    eve.locator("#foot .bid").tap()
    check("joins mid-bid: bids all $100", until(lambda: high() == ("Eve", 100), 5), str(high()))
    sell(prize, "Eve", 100)
    audit("joins mid-bid")


def case_end():
    api.post("/api/host/act", json={"action": "finish"}).raise_for_status()  # prizes are left over, so no page offers it yet
    for name, pg in phones.items():
        check(f"end: {name}'s phone shows what is left over", until(lambda: f"Left over: ${money[name]:,}" in pg.locator("#app").text_content(), 6), pg.locator("#app").text_content()[:150])
    check("end: the server's count is still the script's", {p["name"]: p["score"] for p in host_state()["players"]} == money, str(money))
    for what, differs in (("both hosts' pages list every sale", host_pages), ("the Players page has every balance", players_page)):
        check(f"end: {what}", until(lambda: not differs(), 8), "; ".join(differs())[:600])
    ends = api.get("/api/tv").json()["ranking"]
    want = {r["name"]: f"${r['won']:,}" for r in ends if r["won"] < ends[0]["won"] or not ends[0]["won"]}
    seen = {}

    def everyone():  # beside the champion, fourteen at a time: collect the rows as they come round
        seen.update(tv.evaluate("[].map.call(document.querySelectorAll('#app .runner'), l => [l.querySelector('.who').textContent, l.querySelector('b').textContent])"))
        return seen == want

    check("end: the big screen says what everyone won in the games", until(everyone, 40), f"{seen}, server {want}")


CASES = {n[5:]: f for n, f in list(globals().items()) if n.startswith("case_")}
wanted = sys.argv[1:] or list(CASES)
srv = serve()
try:
    with sync_playwright() as P:
        wk, cr = P.webkit.launch(), P.chromium.launch()
        idle = cr.new_page()
        tv = watch(cr.new_context(viewport={"width": 1366, "height": 768}).new_page(), "screen")
        tv.route("**/*youtube*/**", lambda r: r.abort())
        tv.goto(B + "/screen")
        tv.fill("#code", KEY)
        tv.click("#begin")
        for name, browser, kind in (("Ann", wk, "iPhone 13"), ("Bo", cr, "Pixel 5"), ("Cy", cr, "Pixel 5"), ("Di", wk, "iPhone SE")):
            phones[name] = device(browser, kind, name)
            join(phones[name], name)
            money[name] = 100
        hosts = []
        for i, (browser, kind) in enumerate(((wk, "iPhone 13"), (cr, "Pixel 5"))):
            pg = device(browser, kind, f"host{i + 1}", "/host")
            pg.fill("#code", KEY)
            pg.locator("#enter").tap()
            pg.locator("#main").wait_for()
            hosts.append(pg)
        keeper = device(None, None, "players page", "/admin", context=hosts[0].context)
        for action in ({"action": "game", "game": "auction"}, {"action": "prizes", "n": 40}, {"action": "rules"}):
            api.post("/api/host/act", json=action).raise_for_status()
        for name in wanted:
            print(f"-- {name}")
            try:
                CASES[name]()
            except Exception as e:  # one stuck case is a failure; the others still run
                check(f"{name}: ran to the end", False, repr(e).splitlines()[0][:300])
                print(str(e)[:3000])  # whole: Playwright's call log says why a tap never landed
                for who, pg in [*phones.items(), ("host", hosts[0]), ("screen", tv)]:
                    try:
                        pg.screenshot(path=str(OUT / f"{name}-{who}.png"))
                    except Exception:
                        pass
                # leave the next case a clean table, and take the server's count so one failure isn't reported twice
                for pg in phones.values():
                    pg.unroute_all(behavior="ignoreErrors")
                    pg.context.set_offline(False)
                if now()["phase"] == "open":
                    api.post("/api/host/act", json={"action": "cancel"})
                h = host_state()
                money = {p["name"]: p["score"] for p in h["players"]}
                owned = {x["prize"]: (x["name"], x["amount"]) for x in h["auction"]["sales"]}
        check("no script errors on any page", not errors, str(errors[:3]))
finally:
    srv.kill()
print("FAILED: " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
