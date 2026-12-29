"""The big screen's keyboard, two hosts, disputes, late and gone guests, breaks, bad Wi-Fi, restarts and a slow phone:
Every case starts its own server on port 8990 with an empty data folder.

    python e2e/hosts.py                  every case (about 15 minutes, half of it waiting out two-minute outages)
    python e2e/hosts.py sale dispute     only those cases

Phones that go through bad Wi-Fi reach the server through a small proxy on port 8991, which can be slowed, can stall
like a lost packet, can go silent and can change the address the server sees. PHONES=3 keeps a run light.
A FAIL here is a finding, not a broken test.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

from bears import pick_if_asked
from words import WRITTEN

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "hosts"
OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
PORT, PROXY, KEY = 8990, 8991, "1225"
B, VIA = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{PROXY}"
PHONES = int(os.environ.get("PHONES", "11"))
api = httpx.Client(base_url=B, headers={"X-Key": KEY}, timeout=10)
bad, errors, contexts = [], [], []
srv, DATA, P, wk, cr, idle = None, None, None, None, None, None
# the stand-in for YouTube is trouble.py's, plus a record of whether the clip's sound is on
STUB = re.search(r'SLOW_YT = """(.*?)"""', (ROOT / "e2e" / "trouble.py").read_text(encoding="utf-8"), re.S).group(1).replace(
    "p.mute = p.unMute = p.setVolume = p.unloadModule = function () {};",
    "p.mute = function () { window.muted = true; }; p.unMute = function () { window.muted = false; }; p.setVolume = p.unloadModule = function () {};")
CLOCK = "(() => { var real = Date.now.bind(Date); window.__off = 0; Date.now = () => real() + window.__off; })()"


def check(what, ok, detail=""):
    print("  ok  " if ok else "  FAIL", what, "" if ok else detail)
    if not ok:
        bad.append(what)
    return bool(ok)


def note(*words):
    print("      ", *words)


def serve(patch="pass", keep=False):
    """A server whose clock can be moved forward through the file `off` in its data folder. keep: the same data again."""
    global srv, DATA
    stop()
    if not keep:
        DATA = Path(tempfile.mkdtemp())
    code = ("import os, time, pathlib, uvicorn, app.main as m\n"
            "off = pathlib.Path(os.environ['PARTY_DATA']) / 'off'\n"
            "m.clock = lambda: time.time() + (float(off.read_text() or 0) if off.exists() else 0)\n"
            f"{patch}\nuvicorn.run(m.app, port={PORT}, log_level='critical')")
    srv = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": str(DATA)},
                           creationflags=0x08000000 if os.name == "nt" else 0, stderr=subprocess.DEVNULL if "damaged" in sys.argv else None)
    for _ in range(100):
        try:
            api.get("/api/state")
            return True
        except httpx.TransportError:
            if srv.poll() is not None:
                return False
            time.sleep(.1)
    return False


def stop():
    global srv
    if srv:
        srv.kill()  # SIGKILL on Linux
        srv.wait()
        srv = None


def pause(seconds):
    """Wait inside Playwright, so page events keep being served."""
    idle.wait_for_timeout(max(0, seconds) * 1000)


def until(cond, secs=10):
    end = time.time() + secs
    while True:
        if cond():
            return True
        if time.time() > end:
            return False
        pause(.1)


def act(action, **kw):
    r = api.post("/api/host/act", json={"action": action, **kw})
    assert r.status_code == 200, f"{action}: {r.text}"


def hs():
    return api.get("/api/host").json()


def saved():
    """The game as saved on disk, for what the host pages don't show. Read in one quick go: on Windows an open file can't be replaced."""
    for _ in range(50):
        try:
            return json.loads((DATA / "state.json").read_text())
        except (OSError, ValueError):  # caught mid-replace
            time.sleep(.02)
    raise AssertionError("state.json can't be read")


def balances():
    return {p["name"]: p["score"] for p in hs()["players"]}


def number(name):
    return next(p["n"] for p in hs()["players"] if p["name"] == name)


def jump(seconds, pages=()):
    """Time passes: the server's clock and the pages' clocks move on together."""
    off = DATA / "off"
    off.write_text(str((float(off.read_text()) if off.exists() else 0) + seconds))
    for pg in pages:
        pg.evaluate(f"window.__off += {seconds * 1000}")


def page(browser=None, device="iPhone 13", init=None, url=None, **kw):
    ctx = (browser or wk).new_context(**(kw or P.devices[device]))
    contexts.append(ctx)
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: "access control" in str(e) or errors.append(str(e)))
    pg.add_init_script(CLOCK)
    if init:
        pg.add_init_script(init)
    if url:
        pg.goto(url)
    return pg


def seat(name):
    pid = api.post("/api/join", json={"name": name, "key": name}).json()["pid"]
    return pid


def phone(name, browser=None, base=B):
    """A phone that is already joined as `name`, with a bear, showing the game."""
    pid = seat(name)
    free = [file for _, heads in api.get("/api/bears").json() for file, _ in heads]
    for bear in free:
        if api.post("/api/bear", json={"pid": pid, "bear": bear}).status_code == 200:
            break
    browser = browser or wk
    pg = page(browser, "iPhone 13" if browser is wk else "Pixel 5", f"localStorage.setItem('party-pid', '{pid}')", base)
    pg.pid, pg.who = pid, name
    pg.wait_for_selector("#app > *")
    return pg


def host_page(browser=None, path="/host", viewport=None):
    kw = {"viewport": viewport, "has_touch": True, "is_mobile": True} if viewport else {}
    pg = page(browser, url=B + path, **kw)
    pg.fill("#code", KEY)
    pg.locator("#start button").click()
    pg.locator("#host").wait_for()
    return pg


def screen(viewport=None, start=True, ctx=None, **kw):
    if ctx:
        pg = ctx.new_page()
    else:
        ctx = cr.new_context(viewport=viewport or {"width": 1366, "height": 768}, **kw)
        contexts.append(ctx)
        ctx.route("https://www.youtube.com/iframe_api", lambda r: r.fulfill(content_type="text/javascript", body=STUB))
        ctx.add_init_script("window.__wake = 0; navigator.wakeLock && (navigator.wakeLock.request = () => { window.__wake++; return Promise.resolve({}); });")
        pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(B + "/screen")
    if start:
        pg.fill("#code", KEY)
        pg.click("#begin")
        pg.locator("#start").wait_for(state="hidden")
    return pg


def text(pg, sel="#app"):
    return " ".join(pg.locator(sel).evaluate(WRITTEN).split())


def choices(pg):
    return pg.locator("#app .choice:not([disabled])")


def question(*phones, game="trivia"):
    act("game", game=game)
    act("next")
    for pg in phones:
        choices(pg).first.wait_for(timeout=20000)


def auction(prizes=3):
    act("game", game="auction")
    act("prizes", n=prizes)
    act("rules")


def bid(pid, prize, amount):
    return api.post("/api/bid", json={"pid": pid, "prize": prize, "amount": amount})


# ---------------------------------------------------------------- the big screen

def case_keys():
    serve()
    act("game", game="movies")
    tv = screen()
    full = lambda: tv.evaluate("!!document.fullscreenElement")
    check("(control) starting the screen goes full screen", until(full, 3))
    check("the screen asks the laptop to stay awake", tv.evaluate("window.__wake") >= 1, "no wake lock requested")
    act("next")
    check("(control) a clip plays with sound", until(lambda: tv.evaluate("window.muted === false && document.getElementById('stage').className === ''"), 20))
    tv.keyboard.press("m")
    check("M turns the screen's sound effects off", tv.evaluate("sound.on") is False)
    note("with effects off, the clip that is playing is", "muted" if tv.evaluate("window.muted") else "still audible")
    act("reveal", force=True)
    pause(1)
    check("M: the screen says Sound off while muted", tv.locator("#muted").is_visible() and tv.inner_text("#muted") == "Sound off")
    tv.screenshot(path=str(OUT / "tv-muted.png"))
    tv.keyboard.press("m")
    check("and the sign goes when the sound is back", tv.locator("#muted").is_hidden() and tv.evaluate("sound.on"))
    ends = []
    for n in (10, 11):
        tv.evaluate("sound.on = true")
        for _ in range(n):
            tv.keyboard.down("m")  # a held key repeats
        tv.keyboard.up("m")
        ends.append(tv.evaluate("sound.on"))
        note(f"M held for {n} repeats leaves the effects {'on' if tv.evaluate('sound.on') else 'OFF'}")
    check("a held M key counts once", ends == [False, False], "every repeat toggles it, so where it ends is luck")
    tv.evaluate("sound.on = true")
    act("game", game="trivia")
    act("next")
    asked = hs()["question"]["text"]
    check("(control) the question is on the screen", until(lambda: asked in text(tv), 15))
    keys = ["Space", "Enter", "Tab", "Escape", "F11", "F5", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Backspace",
            "Delete", "PageUp", "PageDown", "Home", "End", "Alt", "Control", "Meta", "a", "s", "0", "7", "/", "'"]
    for k in keys:
        for _ in range(8):
            tv.keyboard.down(k)
        tv.keyboard.up(k)
    for k in keys:
        tv.keyboard.press(k)
    pause(1)
    state = tv.evaluate("[location.pathname, scrollX, scrollY, document.getElementById('start').hidden, document.activeElement.tagName]")
    check("every key held and pressed: same page, same question, nothing scrolled", state[:4] == ["/screen", 0, 0, True] and asked in text(tv), str(state))
    note("(browser keys such as F11, F5, Escape-from-full-screen and Ctrl+W never reach a headless page: not tested here)")
    tv.evaluate("document.exitFullscreen()")
    pause(.5)
    tv.mouse.click(600, 400)
    check("after full screen is lost, a click on the page brings it back", until(full, 3), "still in a window")
    tv.reload()
    pause(1)
    check("reload: the effects are back on and the code is not asked again", tv.evaluate("sound.on && document.getElementById('code').hidden"))
    tv.keyboard.press("Enter")
    pause(1)
    check("reload: Enter alone starts the screen again", tv.locator("#start").is_hidden(), "nothing happened")


def case_zoom():
    serve()
    for i in range(11):
        seat(f"Guest number {i}")
    outside = """() => [].filter.call(document.querySelectorAll('#app *, .bar *'), e => { if (e.children.length || !e.textContent.trim() || !e.offsetParent) return false;
        var r = e.getBoundingClientRect(); return r.right > innerWidth + 2 || r.bottom > innerHeight + 2 || r.left < -2 || r.top < -2; }).map(e => e.textContent.trim().slice(0, 30))"""
    tvs = []
    for w, h in ((1366, 768), (1920, 1080)):
        for z in (.8, 1, 1.25, 1.5, 1.75, 2):
            size = {"width": round(w / z), "height": round(h / z)}
            tv = screen(size, start=False, device_scale_factor=z)
            box = tv.locator("#begin").bounding_box()
            check(f"{w}x{h} at {int(z * 100)}%: the Start button is on screen", box and box["y"] + box["height"] <= size["height"] and box["x"] >= 0, str(box))
            tv.fill("#code", KEY)
            tv.click("#begin")
            tvs.append((w, h, z, tv))
    for label, step in (("lobby", lambda: None), ("question", lambda: question()), ("auction", lambda: (act("reveal", force=True), auction(), act("start", n=1)))):
        step()
        pause(7 if label == "question" else 2)
        for w, h, z, tv in tvs:
            out = tv.evaluate(outside)
            check(f"{w}x{h} at {int(z * 100)}%, {label}: all words inside the screen", not out, str(out[:4]))
            if z in (.8, 2) and w == 1366:
                tv.screenshot(path=str(OUT / f"tv-zoom-{int(z * 100)}-{label}.png"))


def case_reopen():
    serve()
    pids = [seat(n) for n in ("Ann", "Bo")]
    host = host_page()
    tv = screen()
    ctx = tv.context

    def back(label, right, settle=0):
        nonlocal tv
        pause(settle)
        tv.close()
        if label == "mid-question":
            check("the host's page says the big screen is gone", until(lambda: "isn't connected" in text(host, "#now"), 15))
        t0 = time.time()
        tv = screen(ctx=ctx, start=False)
        until(lambda: tv.evaluate("document.getElementById('code').hidden"), 3)
        asked = tv.locator("#code").is_visible()
        check(f"{label}: opened again, it does not ask for the code", not asked)
        tv.click("#begin")
        ok = until(lambda: right(tv), 20)
        check(f"{label}: right again after one click, under 30 s", ok and time.time() - t0 < 30, f"{time.time() - t0:.1f} s")
        note(f"{label}: {time.time() - t0:.1f} s from opening /screen to the right picture; full screen again: {tv.evaluate('!!document.fullscreenElement')}")

    question(game="trivia")
    asked = hs()["question"]["text"]
    pause(5)
    back("mid-question", lambda t: asked in text(t))
    act("reveal", force=True)
    act("game", game="movies")
    act("next")
    clip = lambda t: t.evaluate("window.muted === false && document.getElementById('stage').className === ''")
    check("(control) the clip is showing", until(lambda: clip(tv), 20))
    back("mid-clip", clip)
    act("reveal", force=True)
    auction()
    act("start", n=1)
    bid(pids[0], 1, 10).raise_for_status()
    back("mid-bid", lambda t: "$10" in text(t) and "Ann" in text(t))


# ---------------------------------------------------------------- the hosts

def together(a, b, ms=30):
    """Two (page, javascript that finds a button) clicked `ms` apart by the clock both pages share."""
    at = int(time.time() * 1000) + 900
    for i, (pg, find) in enumerate((a, b)):
        pg.evaluate(f"at => setTimeout(() => ({find}).click(), at - Date.now())", at + i * ms)
    pause(2.5)


def button(label):
    return f"[].find.call(document.querySelectorAll('button'), b => b.textContent === {json.dumps(label)} && !b.disabled)"


def ready(pg, label, secs=12):
    pg.locator(f"button:text-is(\"{label}\"):not([disabled])").first.wait_for(timeout=secs * 1000)


def case_hosts():
    """Two different buttons. trouble.py `hosts` and auction.py `hosts` already press the same one together."""
    serve()
    pid = seat("Ann")
    one, two = host_page(wk, viewport={"width": 390, "height": 844}), host_page(cr, viewport={"width": 390, "height": 844})
    same = lambda: text(one, "#now") == text(two, "#now")
    question()
    act("reveal", force=True)
    for pg, label in ((one, "Don't count this question"), (two, "Next question")):
        ready(pg, label)
    together((one, button("Don't count this question")), (two, button("Next question")))
    s = saved()["games"]["trivia"]
    note(f"'Don't count' then 'Next' 30 ms later: question {s['q'] + 1} {s['phase']}, thrown out: {s['void']}; second host saw: {text(two, '#err')!r}")
    check("throw out against Next: one state, both hosts see it", until(same, 4), f"{text(one, '#now')[:80]} / {text(two, '#now')[:80]}")
    act("reveal", force=True)
    for pg in (one, two):
        pg.click("#other")
    act("game", game="lobby")
    pause(4)
    for pg in (one, two):
        pg.is_visible("#games") or pg.click("#other")
    together((one, button("Math")), (two, button("Movies")))
    note(f"'Math' and 'Movies' 30 ms apart: the game is {saved()['game']}")
    check("two different games tapped together: one is on, both hosts see it", saved()["game"] in ("math", "movies") and until(same, 4))
    # the complaint both hosts hear: each adds $20 for it
    a, b = host_page(wk, "/admin"), host_page(cr, "/admin")
    had = balances()["Ann"]
    for pg in (a, b):
        pg.locator("#players button:text-is('Edit')").first.click()
        pg.locator("#edit label:has-text('Dollars') input").fill("20")
    together((a, button("Save")), (b, button("Save")))
    pause(1)
    check("both hosts Save the same $20 fix together: it is added once", balances()["Ann"] == had + 20, f"Ann went from ${had} to ${balances()['Ann']}")
    told = [pg for pg in (a, b) if "Already added on another phone." in text(pg, "#err")]
    if check("and one of them is told why", len(told) == 1, f"{text(a, '#err')!r} / {text(b, '#err')!r}"):
        told[0].screenshot(path=str(OUT / "added-twice.png"))
        told[0].locator("button:text-is('Save')").click()
        check("saving again on that phone adds it on purpose", until(lambda: balances()["Ann"] == had + 40), str(balances()))
    now = balances()["Ann"]
    auction()
    act("start", n=1)
    bid(pid, 1, 10).raise_for_status()
    act("sell")
    for pg in (one, two):
        ready(pg, "Undo")
        pg.locator("button:text-is('Undo')").first.click()
    pause(.8)
    together((one, button("Tap again to confirm")), (two, button("Tap again to confirm")))
    check("both hosts Undo one sale together: undone once, money back", balances()["Ann"] == now and not saved()["auction"]["sales"], str(balances()))
    note(f"the second host saw: {text(two, '#err') or text(one, '#err')!r}")


def case_dies():
    """One host's phone dies with a prize open and the other carries the auction to the end alone."""
    serve()
    pids = {n: seat(n) for n in ("Ann", "Bo")}
    auction(2)
    phone_size = {"width": 390, "height": 844}
    one, two = host_page(wk, viewport=phone_size), host_page(cr, viewport=phone_size)

    def tap(pg, label):
        ready(pg, label)
        pg.locator(f"button:text-is(\"{label}\"):not([disabled])").first.tap()

    tap(one, "Start Prize 1")
    until(lambda: hs()["auction"]["phase"] == "open")
    bid(pids["Ann"], 1, 10).raise_for_status()
    check("(control) the second host's phone shows the bid", until(lambda: "$10" in text(two, "#now"), 5), text(two, "#now")[:100])
    one.context.close()  # mid-prize, with no goodbye to the server
    tap(two, "Sell now")
    check("the other host sells the open prize", until(lambda: len(saved()["auction"]["sales"]) == 1), str(saved()["auction"]))
    tap(two, "Start Prize 2")
    until(lambda: hs()["auction"]["phase"] == "open")
    bid(pids["Bo"], 2, 10).raise_for_status()
    tap(two, "Sell now")
    tap(two, "Finish the auction")
    s = lambda: saved()["auction"]["sales"]
    check("and runs the next one and finishes the auction", until(lambda: saved()["game"] == "final") and len(s()) == 2, f"{saved()['game']} {s()}")
    three = host_page(wk, viewport=phone_size)  # the dead phone, charged: the code again, and it is where the other one is
    check("the first phone comes back to where the other got to", until(lambda: text(three, "#now") == text(two, "#now"), 5),
          f"{text(three, '#now')[:80]!r} / {text(two, '#now')[:80]!r}")


def case_two_phones():
    """One guest on two of their own phones: the host says so once and both phones stay in. And one host counts as one page."""
    serve()
    one = phone("Ann", wk)
    host = host_page(cr)
    two = page(cr, "Pixel 5", url=B)
    pause(1)
    with_name = api.post("/api/join", json={"name": "Ann", "me": True})
    if with_name.status_code != 200:  # Ann's first phone is awake: a minute later it has gone quiet
        one.context.set_offline(True)
        jump(60)
        with_name = api.post("/api/join", json={"name": "Ann", "me": True})
        one.context.set_offline(False)
    two.evaluate("pid => localStorage.setItem('party-pid', pid)", with_name.json()["pid"])
    two.reload()
    fine = host.locator("button:text-is('Both are theirs')")
    check("two phones: the host page says so, and so do both phones", until(lambda: fine.count() == 1 and one.is_visible("#shared") and two.is_visible("#shared"), 10))
    host.screenshot(path=str(OUT / "two-phones-host.png"))
    fine.click()
    check("Both are theirs: every warning goes", until(lambda: fine.count() == 0 and not one.is_visible("#shared") and not two.is_visible("#shared"), 10))
    pause(4)
    check("and stays gone, with both phones still Ann", fine.count() == 0 and all("Ann" in text(pg, "#who") for pg in (one, two)) and len(hs()["players"]) == 1)
    before = hs()["pages_open"]
    for path in ("/admin", "/host", "/admin", "/host"):
        host.goto(B + path)
        pause(1.5)
    check("one host going between pages is still one page", hs()["pages_open"] == before, f"{before}, then {hs()['pages_open']}")


def night(gap):
    """A whole (short) night from one host's page, every big button double-tapped `gap` seconds apart."""
    serve("m.AWAY = 1\nfor g in ('trivia', 'movies'): m.CONTENT[g] = m.CONTENT[g][:2]")
    pid = seat("Ann")
    host = host_page(cr, viewport={"width": 390, "height": 844})
    host.on("dialog", lambda d: d.dismiss())
    quiz = ["Start question 1", "Reveal the answer", "Next question", "Reveal the answer", "Show the winners"]
    want = (["Release Warm-up", "Start question 1", "Reveal the answer", "Finish the warm-up", "Release Trivia"] + quiz + ["Release Guess the Movie"] + quiz
            + ["Release Math Race", "Start the race", "Show the results", "Go to the auction", "Show the auction rules",
               "Start Prize 1", "Sell now", "Start Prize 2", "Sell now", "Finish the auction"])
    seen, odd = [], []
    main = host.locator("#main")
    for i, label in enumerate(want):
        if label == "Show the auction rules":
            act("prizes", n=2)
        if label == "Sell now":
            bid(pid, saved()["auction"]["prize"], 10).raise_for_status()
        if not until(lambda: main.is_enabled() and main.text_content() == label, 25):
            odd.append(f"step {i + 1}: expected {label!r}, the button says {main.text_content()!r} ({'live' if main.is_enabled() else 'resting'})")
            break
        box = main.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        host.touchscreen.tap(x, y)
        pause(gap)
        host.touchscreen.tap(x, y)
        seen.append(label)
        pause(.9)
        if text(host, "#err"):
            odd.append(f"{label}: {text(host, '#err')!r}")
    pause(2)
    s = saved()
    check(f"double tap {int(gap * 1000)} ms apart at all {len(want)} steps: nothing skipped or done twice",
          len(seen) == len(want) and not odd and s["game"] == "final" and len(s["auction"]["sales"]) == 2,
          f"{odd} game={s['game']} sales={s['auction']['sales']}")


def case_doubles():
    for gap in (.15, .7):
        night(gap)


def case_sale():
    serve()
    pids = {n: seat(n) for n in ("Ann", "Bo")}
    auction(3)
    host = host_page(cr, viewport={"width": 390, "height": 844})
    main = host.locator("#main")

    def on_first_screen(label):
        """Where the button is without scrolling: clear of the bar at the bottom."""
        b = host.locator(f"button:text-is(\"{label}\")").first
        box, dock = b.bounding_box(), host.locator(".dock").bounding_box()
        return box["y"] >= 0 and box["y"] + box["height"] <= dock["y"] and host.evaluate("scrollY") >= 0

    def tap(label):
        ready(host, label)
        seen = on_first_screen(label) if label != main.text_content() else True
        host.locator(f"button:text-is(\"{label}\"):not([disabled])").first.tap()
        return seen

    tap("Start Prize 1")
    until(lambda: hs()["auction"]["phase"] == "open")
    bid(pids["Ann"], 1, 10).raise_for_status()
    ready(host, "Sell now")
    tap("Sell now")
    until(lambda: "sold" in text(host, "#now"))
    host.screenshot(path=str(OUT / "sale-1-sold.png"))
    t0 = time.time()
    first = tap("Undo")
    pause(.6)
    tap("Tap again to confirm")
    until(lambda: not hs()["auction"]["sales"])
    pause(1)
    host.screenshot(path=str(OUT / "sale-2-undone.png"))
    check("after Undo the heading says which prize has no owner", "Prize 1 has no owner yet" in text(host, "#now"), text(host, "#now")[:200])
    second = tap("Start Prize 1 again")
    until(lambda: hs()["auction"]["phase"] == "open")
    bid(pids["Bo"], 1, 10).raise_for_status()
    ready(host, "Sell now")
    host.screenshot(path=str(OUT / "sale-3-again.png"))
    tap("Sell now")
    until(lambda: hs()["auction"]["sales"])
    took = time.time() - t0
    check("wrong person: undone, run again and sold to the right one", [(x["prize"], x["name"], x["amount"]) for x in hs()["auction"]["sales"]] == [(1, "Bo", 10)], str(hs()["auction"]["sales"]))
    check("wrong person: Undo and Start again are on the first screen", first and second, f"Undo {first}, Start again {second}")
    check("wrong person: 4 taps, under 20 s", took < 20, f"{took:.1f} s")
    note(f"4 taps (Undo, confirm, Start Prize 1 again, Sell now), {took:.1f} s at machine speed with the button rests; the bidding in between needs the room")
    # noticed late: the next prize is already being bid on
    until(lambda: hs()["auction"]["phase"] == "between", 10)
    tap("Start Prize 2")
    until(lambda: hs()["auction"]["phase"] == "open")
    bid(pids["Ann"], 2, 10).raise_for_status()
    pause(1.5)
    host.screenshot(path=str(OUT / "sale-4-next-open.png"))
    check("noticed during the next prize: Undo is on the first screen", on_first_screen("Undo"), "it takes a scroll")
    note("during the next prize the buttons are:", host.locator("button:visible").all_inner_texts())
    tap("Undo")
    pause(.6)
    tap("Tap again to confirm")
    check("noticed during the next prize: the old sale is undone, the open one carries on",
          until(lambda: not any(s["prize"] == 1 for s in hs()["auction"]["sales"]), 4) and hs()["auction"]["prize"] == 2,
          f"{saved()['auction']} page: {text(host, 'body')[:200]!r}")


def case_dispute():
    serve()
    ann, bo, cy = phone("Ann"), phone("Bo", cr), seat("Cy")
    host, desk = host_page(), host_page(path="/admin")
    question(ann, bo)
    right = hs()["question"]["answer"]
    wrong = (right + 1) % 4
    choices(ann).nth(wrong).click()
    choices(bo).nth(right).click()
    until(lambda: len(saved()["games"]["trivia"]["answers"].get("0", {})) == 2)
    act("reveal", force=True)
    pause(1.5)
    now = text(host, "#now")
    check("(control) the host page shows who was right, and how fast", "Bo" in now and re.search(r"\d\.\d\d s", now), now[:200])
    check("(control) and who sent nothing", "No answer: Cy" in now, now[:300])
    listed = lambda i, name: re.search(rf"{'ABCD'[i]}\. [^:]*: {name}\b", now)
    check("the host page shows the letter and choice each one sent", listed(wrong, "Ann") and listed(right, "Bo"), now[:400])
    check("guests' phones are not told who picked what", not any("Cy" in text(p) for p in (ann, bo)))
    desk.locator("#players .row[data-name=ann] button").click()
    desk.screenshot(path=str(OUT / "dispute-edit.png"))
    note("the edit form for Ann offers:", repr(text(desk, "#edit")))
    host.screenshot(path=str(OUT / "dispute-host.png"))
    act("next")
    pause(1)
    check("the list is gone once the next question is up", "No answer: " not in text(host, "#now"), text(host, "#now")[:200])
    act("reveal", force=True)
    api.post("/api/host/edit", json={"n": number("Ann"), "name": "Ann", "money": 20}).raise_for_status()
    note("the only fix is dollars by hand; it does not change 'most right', which decides the $150/$100/$50 round money")


# ---------------------------------------------------------------- late, and a break

def case_late():
    serve()
    bo = phone("Bo", cr)

    def walk_in(name, browser):
        pg = page(browser, "Pixel 5" if browser is cr else "iPhone 13", url=B)
        pg.fill("#app input", name)
        pg.click("#app button.go")
        pick_if_asked(pg)
        pg.pid = until(lambda: pg.evaluate("localStorage.getItem('party-pid')")) and pg.evaluate("localStorage.getItem('party-pid')")
        return pg

    question(bo)
    pause(4)
    late = walk_in("Late Lou", wk)
    check("mid-question: straight to the question", until(lambda: choices(late).count() == 4, 5), text(late)[:120])
    left = text(late, "#where")
    choices(late).first.click()
    check("mid-question: the answer counts, with the time left shown", until(lambda: late.pid in saved()["games"]["trivia"]["answers"]["0"]) and " s" in left, left)
    note(f"mid-question the late phone shows {left!r}")
    act("reveal", force=True)
    act("game", game="math")
    act("next")
    bo.wait_for_selector("text=1 of 15 ·", timeout=15000)
    jump(150, [bo])
    race = walk_in("Race Rae", cr)
    race.wait_for_selector("text=1 of 15 ·", timeout=10000)
    first = text(race)
    race.screenshot(path=str(OUT / "late-race.png"))
    note(f"joining the race about 150 s in, the phone shows: {first[:80]!r}")
    pause(3)
    check("mid-race: the late one's page says how long is left", re.search(r"1:[23]\d left", text(race)), repr(text(race)[:60]))
    check("and so does the page of one who was there from the start", re.search(r"1:[23]\d left", text(bo)), repr(text(bo)[:60]))
    jump(63, [race, bo])
    check("mid-race: in the last 30 seconds it says so", until(lambda: "s left" in text(race), 6), text(race)[:60])
    solve(bo, hs()["problems"], 0, 15)
    done = lambda: text(bo)
    check("finished: their own time, and the time left for the others", until(lambda: "Finished!" in done() and re.search(r"\d+\.\d\d", done()) and re.search(r"\d+ s left|\d:\d\d left", done()), 8), done()[:200])
    bo.screenshot(path=str(OUT / "late-finished.png"))


def case_hour():
    serve()
    ann, bo, cy = phone("Ann"), phone("Bo", cr), phone("Cy", cr)
    host, tv = host_page(), screen()
    pages = [ann, bo, cy, host, tv]
    tidy = lambda: [re.sub(r"\d+ s(ec)?\b", "", text(p, "#app" if p is not host else "#now")) for p in pages]

    def break_of_an_hour(label):
        pause(4)
        before, words = (balances(), saved()["game"], saved()["games"], saved()["auction"]), tidy()
        jump(3600, pages)
        pause(5)
        after = (balances(), saved()["game"], saved()["games"], saved()["auction"])
        check(f"an hour's break {label}: the game and the money are where they were", before == after, f"{before[1]} {before[3]['phase']} -> {after[1]} {after[3]['phase']}")
        check(f"an hour's break {label}: every screen reads the same", words == tidy(), str([(a[:60], b[:60]) for a, b in zip(words, tidy()) if a != b]))

    act("game", game="lobby")
    break_of_an_hour("in the lobby")
    question(ann, bo, cy)
    for pg in (ann, bo, cy):
        choices(pg).first.click()
    check("(control) everyone's answer is in", until(lambda: saved()["games"]["trivia"]["phase"] == "revealed"))
    break_of_an_hour("between questions")
    # back from the break: the host presses on while two phones are still asleep in pockets
    for pg in (bo, cy):
        pg.context.set_offline(True)
    pause(27)
    check("between questions the host page says who isn't here", until(lambda: "Not here: Bo, Cy." in text(host, "#now"), 5), text(host, "#now")[:300])
    host.screenshot(path=str(OUT / "hour-not-here.png"), full_page=True)
    question(ann)
    pause(max(0, hs()["opens_at"] - hs()["now"]) + .3)
    choices(ann).first.click()
    pause(1.5)
    note(f"with two of three asleep and one answer in, the question is {saved()['games']['trivia']['phase']} (phones silent 25 s are not waited for)")
    if saved()["games"]["trivia"]["phase"] == "open":
        act("reveal", force=True)
    for pg in (bo, cy):
        pg.context.set_offline(False)
    auction(2)
    break_of_an_hour("at the auction, between prizes")
    act("start", n=1)
    bid(ann.pid, 1, 10).raise_for_status()
    had = balances()["Ann"]
    jump(3600, pages)
    check("an hour's break with a prize open: it sold by its clock to the high bidder", until(lambda: saved()["auction"]["sales"]) and balances()["Ann"] == had - 10, str(saved()["auction"]))
    check("and every screen moves on", until(lambda: "Your prizes" in text(ann) and "Prize 2 is next" in text(bo), 8), text(bo)[:100])


# ---------------------------------------------------------------- the network

class Wifi:
    """A TCP proxy between the phones and the server. delay: each way. loss: share of pieces that stall a second, like a
    lost packet. down: nothing passes; what a phone gives up on meanwhile is never delivered. source: the address the server sees."""

    def __init__(self):
        self.delay, self.loss, self.down, self.source, self.live = 0.0, 0.0, False, "127.0.0.1", set()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(asyncio.start_server(self.serve, "127.0.0.1", PROXY), self.loop).result(5)

    async def serve(self, reader, writer):
        try:
            up = await asyncio.open_connection("127.0.0.1", PORT, local_addr=(self.source, 0))
        except OSError:
            return writer.close()
        gone = asyncio.Event()
        self.live.update((writer, up[1]))
        await asyncio.gather(self.pipe(reader, up[1], gone, True), self.pipe(up[0], writer, gone, False), return_exceptions=True)
        for w in (writer, up[1]):
            w.close()
            self.live.discard(w)

    async def pipe(self, reader, writer, gone, from_phone):
        queue, last = asyncio.Queue(), 0

        async def read():
            while data := await reader.read(65536):
                await queue.put((self.loop.time() + self.delay + (1.0 if random.random() < self.loss else 0), data))
            if from_phone:
                gone.set()  # the phone hung up: what it sent during a blackout is lost with it
            await queue.put((0, None))

        task = asyncio.ensure_future(read())
        while True:
            due, data = await queue.get()
            if data is None or gone.is_set() and self.down:
                break
            last = max(last, due)
            while self.loop.time() < last or self.down:
                if gone.is_set() and self.down:
                    break
                await asyncio.sleep(.02)
            if gone.is_set() and self.down:
                break
            writer.write(data)
            await writer.drain()
        task.cancel()
        writer.close()

    def cut(self):
        """Every open connection drops, as when a phone changes network."""
        for w in list(self.live):
            self.loop.call_soon_threadsafe(w.close)


wifi = None


def party(n=None):
    """n phones on the home Wi-Fi (through the proxy), half Safari's engine and half Chrome's."""
    global wifi
    wifi = wifi or Wifi()
    wifi.delay, wifi.loss, wifi.down = 0, 0, False
    return [phone(f"P{i}", wk if i % 2 else cr, VIA) for i in range(n or PHONES)]


def thirds(phones):
    k = max(1, len(phones) // 3)
    return phones[:k], phones[k:2 * k], phones[2 * k:]


OUTAGE = 120


def case_outage_question():
    serve()
    phones = party()
    early, during, never = thirds(phones)
    question(*phones)
    for pg in early:
        choices(pg).first.click()
    check("(control) the early answers reached the server, and their phones heard so", until(lambda: all(p.pid in saved()["games"]["trivia"]["answers"].get("0", {}) and "Locked in" in text(p) for p in early), 5))
    wifi.down = True
    for pg in during:
        choices(pg).first.click()
    pause(5)
    check("no internet: a phone says 'Locked in' only if the server has it",
          all("Locked in" in text(p) for p in early) and not any("Locked in" in text(p) for p in during + never), str([text(p)[:30] for p in phones]))
    check("no internet: the phones say they are reconnecting", until(lambda: all(p.locator("#offline").is_visible() for p in phones), 30))
    pause(OUTAGE - 35)
    wifi.down = False
    t0 = time.time()
    has = lambda p: p.pid in saved()["games"]["trivia"]["answers"].get("0", {})
    truth = lambda p: bool(re.search("Correct|Not this time", text(p))) if has(p) else ("didn't get through" in text(p)) if p in during else "No answer" in text(p)
    ok = until(lambda: all(truth(p) for p in phones), 25)
    check(f"{OUTAGE} s with nothing during a question: every phone tells the truth afterwards", ok, str([(p.who, has(p), text(p)[:40]) for p in phones if not truth(p)]))
    note(f"all right {time.time() - t0:.1f} s after the internet came back; answers tapped during the outage that counted: {sum(map(has, during))} of {len(during)}")
    phones[len(early)].screenshot(path=str(OUT / "outage-question.png"))


def solve(pg, problems, start, count):
    for p in problems[start:start + count]:
        for c in str(p["answer"]):
            pg.click(f".pad button:text-is('{c}')")
        pg.click(".pad .go")


def case_outage_math():
    serve()
    phones = party()
    act("game", game="math")
    act("next")
    for pg in phones:
        pg.wait_for_selector("text=1 of 15 ·", timeout=30000)
    problems = hs()["problems"]
    for pg in phones:
        solve(pg, problems, 0, 2)
    got = lambda p: len(saved()["games"]["math"]["answers"].get(p.pid, {"v": []})["v"])
    check("(control) two answers each are in", until(lambda: all(got(p) == 2 for p in phones), 10))
    wifi.down = True
    for pg in phones:
        solve(pg, problems, 2, 3)
    typed = hs()
    typed = typed["now"] - typed["opens_at"]
    pause(OUTAGE)
    wifi.down = False
    check(f"{OUTAGE} s with nothing in the race: what was typed offline arrives", until(lambda: all(got(p) == 5 for p in phones), 20), str([got(p) for p in phones]))
    ts = [saved()["games"]["math"]["answers"][p.pid]["t"] for p in phones]
    note(f"answers typed by {typed:.0f} s are recorded as {min(ts):.0f}-{max(ts):.0f} s (the server allows 5 s of lateness): a host corrects the time on the Players page")
    # part two: the race ends while they are cut off, with some answers in and some not
    wifi.down = True
    for pg in phones:
        solve(pg, problems, 5, 3)
    check("cut off with answers unsent: (control) the server has five", all(got(p) == 5 for p in phones))
    jump(250, phones)
    pause(12)
    wifi.down = False
    check("the race ends", until(lambda: hs()["phase"] == "done", 20))
    check("phones show the result", until(lambda: all("5 of 15 right" in text(p) for p in phones), 25), str([text(p)[:80] for p in phones]))
    phones[0].screenshot(path=str(OUT / "outage-math-partial.png"))
    check("a phone whose last answers never arrived says so", all("Only 5 of your 8 answers got through. Tell the host." in text(p) for p in phones),
          f"8 typed, 5 counted, and the phone says only: {text(phones[0])[:100]!r}")


def case_outage_bid():
    serve()
    phones = party()
    auction(3)
    act("start", n=1)
    a, b = phones[0], phones[1]
    a.locator("#foot .bid:not([disabled])").click()
    check("(control) the first bid is in", until(lambda: saved()["auction"]["bids"], 5))
    until(lambda: "$20" in text(b), 5)
    wifi.down = True
    b.locator("#foot .bid:not([disabled])").click()
    pause(6)
    said = text(b)
    check("bid tapped with no internet: the phone says it may not have counted", "may not have gone through" in said, said[:150])
    pause(OUTAGE - 6)
    wifi.down = False
    t0 = time.time()
    check("after two minutes: the prize went to the bid that arrived", until(lambda: saved()["auction"]["sales"] == [{"prize": 1, "pid": a.pid, "amount": 10}], 10), str(saved()["auction"]))
    check("after two minutes: the winner's phone shows the prize, nobody else's does",
          until(lambda: "Prize 1 for $10" in text(a) and all("Your prizes" not in text(p) and "winning" not in text(p) for p in phones[1:]), 25), str([text(p)[:50] for p in phones]))
    note(f"phones right {time.time() - t0:.1f} s after it came back. The bidder's phone now shows: {text(b)[:90]!r}")
    note("the prize closed while the room could not bid: the clock does not stop for an outage (hosts can Undo)")


def case_slow():
    serve()
    phones = party()
    wifi.delay, wifi.loss = .2, .02
    question(*phones)
    for i, pg in enumerate(phones):
        choices(pg).nth(i % 4).click()
    answers = lambda: saved()["games"]["trivia"]["answers"].get("0", {})
    check("400 ms and 2% loss: every answer counts", until(lambda: len(answers()) == len(phones), 12), f"{len(answers())} of {len(phones)}")
    check("and every phone ends on its own result", until(lambda: all(re.search("Correct|Not this time", text(p)) for p in phones), 20), str([text(p)[:30] for p in phones]))
    act("game", game="math")
    act("next")
    for pg in phones:
        pg.wait_for_selector("text=1 of 15 ·", timeout=30000)
    problems = hs()["problems"]
    for pg in phones:
        solve(pg, problems, 0, 3)
    check("400 ms and 2% loss: every math answer counts", until(lambda: all(len(saved()["games"]["math"]["answers"].get(p.pid, {"v": []})["v"]) == 3 for p in phones), 20))
    act("reveal", force=True)
    auction(3)
    act("start", n=1)
    truthful, counted = True, 0
    for pg in phones[:6]:
        b = pg.locator("#foot .bid:not([disabled])")
        if not until(lambda: b.count(), 6):
            continue
        b.click()
        until(lambda: re.search("winning|may not|is at", text(pg)), 6)
        high = (saved()["auction"]["bids"] or [{}])[-1].get("pid")
        claims = "You're winning" in text(pg)
        truthful = truthful and (not claims or high == pg.pid)
        counted += high == pg.pid
    check("400 ms and 2% loss: no phone says it is winning when it isn't", truthful)
    note(f"{counted} of 6 bids counted on the slow link")


def case_ip():
    """A phone that moves from Wi-Fi to cell: a new address, old connections dead."""
    serve()
    (pg,) = party(1)
    question(pg)
    wifi.source = "127.0.0.2"
    wifi.cut()
    choices(pg).first.click()
    check("new address mid-question: the answer lands", until(lambda: pg.pid in saved()["games"]["trivia"]["answers"].get("0", {}), 10))
    wifi.source = "127.0.0.3"
    wifi.cut()
    api.post("/api/host/act", json={"action": "reveal", "force": True})  # it may have gone up by itself already
    check("and again: same seat, same name, result shown", until(lambda: re.search("Correct|Not this time", text(pg)), 10) and text(pg, "#who") == "P0", text(pg)[:80])
    check("no second join", list(balances()) == ["P0"] and saved()["next_n"] == 2, str(balances()))
    wifi.source = "127.0.0.1"
    for addr in ("127.0.0.2", "127.0.0.3"):
        with httpx.Client(base_url=B, transport=httpx.HTTPTransport(local_address=addr)) as c:
            me = c.get("/api/state", params={"pid": pg.pid}, headers={"X-Forwarded-For": "10.1.2.3"}).json()["me"]
            check(f"the same seat asked for from {addr} with another forwarded address", me and me["name"] == "P0")


# ---------------------------------------------------------------- restarts

def case_restart():
    serve()
    ann, bo = phone("Ann"), phone("Bo", cr)
    host, tv = host_page(), screen()
    pages = {"Ann's phone": (ann, "#app"), "Bo's phone": (bo, "#app"), "host": (host, "#now"), "big screen": (tv, "#app")}
    look = lambda: {k: re.sub(r"\d+", "#", text(pg, sel)) for k, (pg, sel) in pages.items()}

    def state():
        s = hs()
        for k in ("now", "screen_on", "waiting", "waiting_names", "clip_ready", "throws"):
            s.pop(k, None)
        for p in s["players"]:
            p.pop("away")
        if "auction" in s:
            s["auction"].pop("closes_at")
        return s

    def bounce(label):
        pause(4)
        before, words, disk = state(), look(), saved()
        stop()
        pause(1)
        check(f"{label}: phones say they are reconnecting", until(lambda: ann.locator("#offline").is_visible(), 8))
        t0 = time.time()
        assert serve(keep=True)
        right = {}

        def all_right():
            now = look()
            for k, (pg, _) in pages.items():
                if k not in right and now[k] == words[k] and pg.locator("#offline").is_hidden():
                    right[k] = time.time() - t0
            return len(right) == len(pages)

        ok = until(all_right, 30)
        check(f"{label}: every screen is right again within 30 s", ok, str({k: (words[k][:70], look()[k][:70]) for k in pages if k not in right}))
        note(f"{label}: seconds from starting the server: " + ", ".join(f"{k} {v:.1f}" for k, v in right.items()))
        after = state()
        check(f"{label}: the full state is the same before and after", before == after and disk == saved(),
              str([k for k in before if before[k] != after.get(k)]))

    question(ann, bo)
    choices(ann).first.click()
    pause(1)
    before = saved()
    stop()
    assert serve(keep=True)
    check("mid-question: same question, Ann's answer kept, state the same", saved() == before and until(lambda: "Locked in" in text(ann) or saved()["games"]["trivia"]["phase"] == "revealed", 8))
    note("the question's clock keeps running while the server is down")
    act("reveal", force=True)
    act("game", game="math")
    act("next")
    ann.wait_for_selector("text=1 of 15 ·", timeout=15000)
    solve(ann, hs()["problems"], 0, 3)
    bounce("mid-race")
    act("reveal", force=True)
    auction(3)
    act("start", n=1)
    bid(ann.pid, 1, 10).raise_for_status()
    pause(1)
    before = saved()["auction"]
    stop()
    t0 = time.time()
    assert serve(keep=True)
    after = saved()["auction"]
    a = hs()["auction"]
    check("mid-bid: same prize, same high bid, and a full clock again", a["phase"] == "open" and a["high"]["name"] == "Ann" and a["closes_at"] - hs()["now"] > 6 and before["bids"] == after["bids"], str(a))
    check("mid-bid: the screens follow", until(lambda: "You're winning" in text(ann) and "$10" in text(tv) and "Ann" in text(host, "#now"), 8), f"{time.time() - t0:.1f} s")
    act("sell")
    act("finish")
    check("(control) the crown is showing", until(lambda: "Champion" in text(ann) and "Champion" in text(tv), 45), text(tv)[:100])
    bounce("final screen with the crown")


def case_damaged():
    """state.json is damaged when the server starts again."""
    for label, hurt in (("cut off halfway", lambda t: t[:len(t) // 2]), ("full of zeros", lambda t: "\0" * len(t)), ("empty", lambda t: "")):
        serve()
        seat("Ann")
        seat("Bo")
        stop()
        f = DATA / "state.json"
        f.write_text(hurt(f.read_text()))
        up = serve(keep=True)
        check(f"{label}: the server starts, with at most one change lost", up and len(hs()["players"]) >= 1, "it dies on start" if not up else str(balances()))
    serve()
    seat("Ann")
    seat("Bo")
    stop()
    for name in ("state.json", "state.bak"):
        (DATA / name).write_text("garbage")
    up = serve(keep=True)
    note("both copies damaged: the server", f"starts with {len(hs()['players'])} players, and nothing says why" if up else "does not start")


# ---------------------------------------------------------------- the countdown on a slow phone

def case_countdown():
    serve()
    pg = phone("Ann", cr)
    cdp = pg.context.new_cdp_session(pg)
    pg.evaluate("""() => { window.__log = []; var last = null;
        new MutationObserver(function () { var e = document.querySelector('#app.count .secs'), n = e ? e.textContent.trim() : '';
          if (n !== last) { last = n; var row = [n, 0]; window.__log.push(row); requestAnimationFrame(function () { setTimeout(function () { row[1] = Date.now() / 1000; }, 0); }); } })
        .observe(document.body, { subtree: true, childList: true, characterData: true }); }""")
    for rate in (1, 4, 6, 10):
        act("restart", game="trivia")
        act("game", game="trivia")
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
        held, late, missed = {"3": [], "2": [], "1": []}, {"3": [], "2": [], "1": [], "question": []}, 0
        for _ in range(8):
            pause(1)
            pg.evaluate("window.__log = []")
            act("next")
            opens = hs()["opens_at"]
            pause(opens - time.time() + 1.5)
            log = [r for r in pg.evaluate("window.__log") if r[1]]
            nums = [r[0] for r in log]
            for i, (n, at) in enumerate(log[:-1]):
                if n in held:
                    held[n].append(log[i + 1][1] - at)
                    late[n].append(at - (opens - int(n)))
                    if n == "1":
                        late["question"].append(log[i + 1][1] - opens)
            missed += sum(n not in nums for n in held)
            act("reveal", force=True)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
        for n in "321":
            h, o = held[n], late[n]
            note(f"{rate:>2}x '{n}' stays {min(h):.2f}-{max(h):.2f} s; appears {min(o):+.2f} to {max(o):+.2f} s from its true second" if h else f"{rate:>2}x '{n}' never seen")
        q = late["question"]
        note(f"{rate:>2}x question appears {min(q):+.2f} to {max(q):+.2f} s from the true opening; numbers skipped in 8 countdowns: {missed}")
        all_held = [x for v in held.values() for x in v]
        check(f"{rate}x slower phone: each number stays up 0.8 to 1.2 s, none skipped", not missed and all(.8 <= x <= 1.2 for x in all_held),
              f"{min(all_held):.2f}-{max(all_held):.2f}, {missed} skipped")


CASES = {n[5:]: f for n, f in list(globals().items()) if n.startswith("case_")}
with sync_playwright() as P:
    wk, cr = P.webkit.launch(), P.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    idle = cr.new_page()
    try:
        for name in sys.argv[1:] or list(CASES):
            print(f"-- {name}")
            if wifi:
                wifi.down, wifi.delay, wifi.loss, wifi.source = False, 0, 0, "127.0.0.1"
            try:
                CASES[name]()
            except Exception as e:  # one stuck case is a failure; the others still run
                check(f"{name}: ran to the end", False, repr(e).splitlines()[0][:300])
                print(str(e)[:2000])
            for ctx in contexts:
                ctx.close()
            contexts.clear()
        check("no script errors on any page", not errors, str(errors[:3]))
    finally:
        stop()
print("FAILED: " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
