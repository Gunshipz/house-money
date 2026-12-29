"""Things going wrong in the middle of the party, made to happen in real browsers against a throwaway local server.

    python e2e/trouble.py                 every case (about five minutes)
    python e2e/trouble.py lost join       only those cases

The rule behind most of it: a phone never says an answer is locked in when the server does not have it, and nobody is left
on a screen without a way forward. Restarts, phone and host deaths that run.py and tests/test_rules.py already make happen
are not repeated here.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import Error, sync_playwright

from bears import pick_if_asked
from words import WRITTEN

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "trouble"
OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")
PORT, KEY = 8847, "1225"
B, DATA = f"http://127.0.0.1:{PORT}", tempfile.mkdtemp()
api = httpx.Client(base_url=B, headers={"X-Key": KEY}, timeout=10)
bad, errors, bots = [], [], {}


def serve():
    proc = subprocess.Popen([sys.executable, "-c", "import app.main as m, uvicorn; m.auto_reveal = lambda: None; m.LEAD = 2; m.LIMIT.update(trivia=15, math=25);"
                             f" uvicorn.run(m.app, port={PORT}, log_level='critical')"],
                            cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": DATA}, creationflags=0x08000000 if os.name == "nt" else 0)
    for _ in range(50):
        try:
            api.get("/")
            return proc
        except httpx.TransportError:
            time.sleep(.2)
    raise SystemExit("server did not start")


def check(what, ok, detail=""):
    print("  ok  " if ok else "  FAIL", what, "" if ok else detail, flush=True)
    if not ok:
        bad.append(what)


def act(action, **kw):
    r = api.post("/api/host/act", json={"action": action, **kw})
    assert r.status_code == 200, r.text


def host_state():
    return api.get("/api/host").json()


def people():
    return {p["name"]: p for p in host_state()["players"]}


def server_has(name):
    """Only meaningful while a question is open and time is left."""
    return name not in host_state()["waiting_names"]


def server_time_left():
    s = host_state()
    return s["opens_at"] + s["limit"] - s["now"]


def pause(seconds):
    """Wait inside Playwright, so routes and page events keep being served."""
    idle.wait_for_timeout(seconds * 1000)


def until(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        pause(.2)
    return bool(cond())


def text(pg):
    return pg.locator("body").evaluate(WRITTEN)


def locked(pg):
    return pg.locator("#app h2:text-is('Locked in')").count() > 0


def choices(pg):
    return pg.locator("#app .choice:not([disabled])")


def question(game="trivia"):
    """A clean first question, open, with both phones showing it."""
    act("reset")
    act("game", game=game)
    act("next")
    for pg in (ann, bo):
        choices(pg).first.wait_for(timeout=15000)


def others_play():
    """The two simulated guests answer whatever is open."""
    s = host_state()
    pause(max(0, s["opens_at"] - s["now"]))
    for pid in bots.values():
        api.post("/api/answer", json={"pid": pid, "game": s["game"], "q": s["q"], "choice": 0, "t": 2})


def phone(browser, name=None, script=None, **kw):
    pg = browser.new_context(**kw).new_page()
    pg.on("pageerror", lambda e: "access control" in str(e) or errors.append(str(e)))
    if script:
        pg.add_init_script(script)
    pg.goto(B)
    if name:
        join(pg, name)
    return pg


def join(pg, name):
    pg.fill("#app input", name)
    pg.click("#app button.go")
    pick_if_asked(pg)


def host_page():
    pg = wk.new_context(**P.devices["iPhone 13"]).new_page()
    pg.on("pageerror", lambda e: "access control" in str(e) or errors.append(str(e)))
    pg.goto(B + "/host")
    pg.fill("#code", KEY)
    pg.click("#enter")
    pg.wait_for_selector("#main")
    return pg


# ---------------------------------------------------------------- answers that do not get through

def one_fault(label, handler):
    question()
    others_play()
    ann.route("**/api/answer", handler)
    choices(ann).nth(1).click()
    pause(2.5)
    check(f"{label}: (control) the server does not have the answer", not server_has("Ann"))
    check(f"{label}: the phone does not say 'Locked in' for an answer the server lacks", not locked(ann), "shows: " + text(ann)[-80:])
    check(f"{label}: the host sees the name as still answering", until(lambda: "Ann" in host.inner_text("#now"), 4))
    ann.unroute("**/api/answer")
    if not locked(ann) and choices(ann).count():
        choices(ann).nth(1).click()
    check(f"{label}: once the fault is gone the answer lands", until(lambda: server_has("Ann"), 12))
    check(f"{label}: and then the phone says 'Locked in'", until(lambda: locked(ann), 5))


def case_answers():
    one_fault("server error 500", lambda r: r.fulfill(status=500, content_type="text/plain", body="Internal Server Error"))
    one_fault("500 with a reason", lambda r: r.fulfill(status=500, content_type="application/json", body='{"detail": "Disk full"}'))
    one_fault("no reply at all", lambda r: None)
    one_fault("connection cut", lambda r: r.abort())


def case_lost():
    question()
    sent, losing = [], [True]

    def swallow(route):
        if not losing:  # unrouting while a request is in the handler raises, so it just stops losing them
            return route.continue_()
        sent.append(route.request.post_data_json)
        route.fetch()
        route.abort()

    ann.route("**/api/answer", swallow)
    right = host_state()["question"]["answer"]
    choices(ann).nth(right).click()
    check("lost reply: the server got it, the phone tries again", until(lambda: len(sent) >= 2, 8), str(len(sent)))
    losing.clear()
    pause(1.5)
    api.post("/api/answer", json={**sent[0], "choice": (right + 1) % 4})
    others_play()
    act("reveal", force=True)
    check("lost reply: counted once, first answer kept", [f["name"] for f in host_state()["fastest"]].count("Ann") == 1 and people()["Ann"]["score"] == 125, str(people()["Ann"]["score"]))
    check("lost reply: the phone says Correct", until(lambda: "Correct" in text(ann)))


def case_double():
    question()
    ann.evaluate("() => { var c = document.querySelectorAll('#app .choice'); c[2].click(); c[2].click(); c[3].click(); }")
    check("two fast taps: the phone locks in", until(lambda: locked(ann) and server_has("Ann")))
    mine = ann.locator("#app .choice.mine").inner_text()
    pid = ann.evaluate("localStorage.getItem('party-pid')")
    check("two fast taps: only the first counts, and it is the one shown", api.get(f"/api/state?pid={pid}").json()["mine"] == 2 and mine.strip().startswith("C"), mine)


def case_never_sent():
    question()
    others_play()
    ann.route("**/api/answer", lambda r: r.abort())
    choices(ann).nth(1).click()
    pause(19.5)
    check("never sent, time out: the phone does not still say 'Locked in'", not locked(ann), text(ann)[-80:])
    act("reveal", force=True)
    check("never sent: after the reveal the guest is told there is no answer", until(lambda: "No answer" in text(ann) or "didn't get through" in text(ann), 8), text(ann)[-80:])
    pause(1.5)
    check("never sent: the host can see that Ann had no answer", "Ann" in host.inner_text("#now"), host.inner_text("#now")[:200])
    ann.unroute("**/api/answer")
    p = people()["Ann"]
    api.post("/api/host/edit", json={"n": p["n"], "name": "Ann", "money": 700})
    check("never sent: the host's money reaches the phone", until(lambda: f"You have ${p['score'] + 700:,}" in text(ann)), text(ann)[-120:])


def case_away_and_back():
    """The host opens the join screen while an answer is still stuck on the phone, then goes back to the question."""
    question()
    others_play()
    ann.route("**/api/answer", lambda r: r.abort())
    choices(ann).nth(1).click()
    pause(1.5)
    act("game", game="lobby")
    pause(3)
    ann.unroute("**/api/answer")
    act("game", game="trivia")
    pause(4)
    ok = server_has("Ann") or (not locked(ann) and choices(ann).count() > 0)
    check("join screen opened while an answer is stuck: back on the question it is recorded, or can be tapped again", ok,
          f"server has it: {server_has('Ann')}, phone says Locked in: {locked(ann)}")


def case_midgame():
    question()
    asked = ann.locator("#app h2").text_content()
    choices(ann).nth(1).click()
    until(lambda: server_has("Ann"))
    act("game", game="warmup")
    pause(2)
    act("game", game="trivia")
    check("wrong game and back: same question, same locked answer", until(lambda: locked(ann), 6) and until(lambda: asked in text(bo), 6) and server_has("Ann"))
    api.post("/api/join", json={"name": "Zed"})
    before = ann.inner_text("#app")
    p = people()["Pat"]
    api.post("/api/host/edit", json={"n": p["n"], "name": "Pat renamed", "money": 300})
    act("kick", n=people()["Zed"]["n"])
    pause(2.5)
    check("edit and remove while open: the other phones' screens are untouched",
          ann.inner_text("#app") == before and choices(bo).count() == 4 and server_has("Ann"), ann.inner_text("#app")[:80])
    api.post("/api/host/edit", json={"n": p["n"], "name": "Pat", "money": -300})

    right = host_state()["question"]["answer"]
    choices(bo).nth(right).click()
    until(lambda: server_has("Bo"))
    act("reveal", force=True)
    bo.wait_for_selector("text=Correct!", timeout=9000)
    had = people()["Bo"]["score"]
    host.click("text=Don't count this question")
    check("throw out: phone and host follow", until(lambda: "Not counted" in text(bo)) and people()["Bo"]["score"] == 100)
    host.click("text=Count this question again")
    check("undo the throw out: score and phone come back", until(lambda: "Correct!" in text(bo)) and people()["Bo"]["score"] == had)


def case_hosts():
    two = host_page()

    def together(selector):
        at = int(time.time() * 1000) + 800
        for pg in (host, two):
            pg.eval_on_selector(selector, "(b, at) => setTimeout(() => b.click(), at - Date.now())", at)
        pause(3)

    act("reset")
    act("game", game="trivia")
    for pg in (host, two):
        pg.wait_for_selector("#main:has-text('Start question 1'):not([disabled])")
    together("#main")
    s = host_state()
    check("two hosts tap Start together: one question, not two", (s["q"], s["phase"]) == (0, "open"), f"q={s['q']} {s['phase']}")
    act("reveal", force=True)
    for pg in (host, two):
        pg.wait_for_selector("#main:has-text('Next question'):not([disabled])")
    together("#main")
    s = host_state()
    check("two hosts tap Next together: moves one question", (s["q"], s["phase"]) == (1, "open"), f"q={s['q']} {s['phase']}")
    act("reveal", force=True)
    for pg in (host, two):
        pg.wait_for_selector("text=Don't count this question")
    pause(1.5)
    at = int(time.time() * 1000) + 800
    for pg in (host, two):
        pg.evaluate("at => setTimeout(() => [].find.call(document.querySelectorAll('button'), b => b.textContent === \"Don't count this question\").click(), at - Date.now())", at)
    pause(3)
    check("two hosts throw out a bad question together: it stays thrown out", host_state()["void"] is True, "the second tap counted it again")

    act("next")
    two.context.close()
    spare = host_page()
    spare.wait_for_selector("#force:not([hidden])")
    spare.click("#force")
    pause(.7)  # the second tap only counts after half a second, so one double tap is not a yes
    spare.click("#force")
    check("one host's phone dies: the other takes over with nothing lost", until(lambda: host_state()["phase"] == "revealed") and host_state()["q"] == 2,
          f"q={host_state()['q']} {host_state()['phase']}")
    spare.context.close()


def case_waiting():
    """After a game every phone waits, with the rules, until a host releases the next one."""
    act("reset")
    two = host_page()
    act("game", game="lobby")
    check("before the first game: waiting, with how to win", until(lambda: "Waiting for the hosts" in text(ann) and "Get it right first." in text(ann) and "Spend it at the end." in text(ann)), text(ann)[:200])
    act("game", game="trivia")
    for i in range(host_state()["total"]):
        act("next")
        act("reveal", force=True)
    act("next")
    check("after a game: the score, then waiting, with how to win", until(lambda: all("Waiting for the next game" in text(pg) and "place" in text(pg) and "Get it right first." in text(pg) for pg in (ann, bo)), 9), text(ann)[:200])
    for pg in (host, two):
        pg.wait_for_selector("#main:has-text('Release Guess the Movie'):not([disabled])")
    check("the hosts see who is here", "guests are here" in host.inner_text("#now"), host.inner_text("#now")[:200])
    at = int(time.time() * 1000) + 800
    for pg in (host, two):
        pg.eval_on_selector("#main", "(b, at) => setTimeout(() => b.click(), at - Date.now())", at)
    check("two hosts tap Release together: Movies is on every phone, not started", until(lambda: all("Guess the Movie" in text(pg) for pg in (ann, bo))) and (host_state()["game"], host_state()["phase"]) == ("movies", "intro"), f"{host_state()['game']} {host_state()['phase']}")
    two.context.close()
    act("reset")


def case_join():
    pg = phone(cr, **P.devices["Pixel 5"])
    def swallow(route):
        route.fetch()
        route.abort()

    pg.route("**/api/join", swallow)
    join(pg, "Cara")
    pg.wait_for_selector("text=No connection")
    pg.unroute("**/api/join")
    join(pg, "Cara")
    pause(2)
    check("join reply lost: trying again gets the guest in", pg.locator("#app input").count() == 0, text(pg)[:120])
    check("join reply lost: still one Cara", list(people()).count("Cara") == 1)

    swap = phone(wk, **P.devices["iPhone SE"])
    until(lambda: not people()["Ann"]["away"])
    join(swap, "Ann")
    swap.wait_for_selector("#app .err:not(:empty)")
    said = swap.inner_text("#app .err")
    check("same name while the old phone is still on: the message says what to do about the old phone",
          any(w in said.lower() for w in ("close", "old phone", "wait", "seconds", "minute")), repr(said))
    pg.context.close()
    swap.context.close()


def case_twins():
    """Two guests with one name, a typo, and a host's finger on the wrong tab."""
    old = phone(cr, "Emma", **P.devices["Pixel 5"])
    until(lambda: "Emma" in people())
    first = people()["Emma"]["n"]
    old.context.set_offline(True)
    check("a sleeping phone goes away", until(lambda: people()["Emma"]["away"], 40))
    new = phone(wk, "emma", **P.devices["iPhone SE"])
    new.wait_for_selector("text=Is that you?")
    new.screenshot(path=str(OUT / "twins-asked.png"))
    new.click("text=No, I'm someone else")
    check("second Emma says no: back at the name with what to do", "last initial" in text(new) and new.input_value("#app input") == "emma")
    join(new, "Emma B")
    check("second Emma has her own seat", until(lambda: "Emma B" in people()) and people()["Emma"]["n"] == first != people()["Emma B"]["n"])
    old.context.set_offline(False)
    check("first Emma's phone wakes up in her own seat", until(lambda: not people()["Emma"]["away"]) and old.locator("#app input").count() == 0)
    old.context.close()
    until(lambda: people()["Emma"]["away"], 40)
    swap = phone(wk, "Emma", **P.devices["iPhone SE"])
    swap.click("text=Yes, that's me")
    check("the first Emma on another phone gets her seat back", until(lambda: not people()["Emma"]["away"]) and people()["Emma"]["n"] == first)

    act("reset")
    swap.click("text=Fix my name")
    swap.wait_for_selector("text=Never mind")
    swap.screenshot(path=str(OUT / "twins-fix.png"))
    swap.click("text=Never mind")
    check("never mind: back in the lobby", until(lambda: swap.locator("#app input").count() == 0))
    swap.click("text=Fix my name")
    swap.fill("#app input", "Emmy")
    swap.click("#app button.go")
    check("typo fixed on the guest's own phone, same seat", until(lambda: "Emmy" in people()) and people()["Emmy"]["n"] == first and until(lambda: "Emmy" in text(swap)))
    swap.click("text=Fix my name")
    act("game", game="trivia")
    act("next")
    check("a question comes first: the form gives way to it", until(lambda: choices(swap).count() > 0))
    host.is_visible("#games") or host.click("#other")
    host.click("text=Movies")
    pause(1.5)
    check("one tap on another game leaves the open question alone", host_state()["game"] == "trivia")
    act("reveal", force=True)
    host.wait_for_selector("text=Don't count this question")
    pause(3)
    host.is_visible("#games") or host.click("#other")
    host.click("#final")
    pause(.8)  # the button disarms after 4 s
    check("one tap on Final score shows nobody anything", host_state()["game"] == "trivia" and host.inner_text("#final") == "Tap again to confirm")
    host.click("#final")
    check("the second tap does", until(lambda: host_state()["game"] == "final"))
    for pg in (new, swap):
        pg.context.close()
    for n in (people()["Emmy"]["n"], people()["Emma B"]["n"]):
        act("kick", n=n)
    act("reset")


def case_taps():
    """A double tap on Join, a tie for the cash, a screen that stays on after a reload."""
    lock = "navigator.wakeLock && (navigator.wakeLock.request = function () { window.__awake = 1; return Promise.resolve({}); });"
    pg = phone(cr, None, lock, **P.devices["Pixel 5"])
    pg.wait_for_selector("#app input")
    pg.fill("#app input", "Dee")
    box = pg.locator("#app button.go").bounding_box()  # the hosts' bar has one too, hidden
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.mouse.click(x, y)
    pause(0.15)
    pg.mouse.click(x, y)
    pause(1)
    seats = [p["name"] for p in host_state()["players"]]  # people() is keyed by name, so two Dees would look like one
    check("a double tap on Join makes one seat", seats.count("Dee") == 1 and pg.locator("#app input").count() == 0, f"{seats} {text(pg)[:120]}")
    pg.reload()
    until(lambda: "Dee" in text(pg))
    check("the screen stays on after a reload", pg.evaluate("window.__awake") == 1)
    pg.context.close()
    act("kick", n=people()["Dee"]["n"])
    question()
    pause(3)
    h = host_state()
    for n in ("Pat", "Sam"):
        api.post("/api/answer", json={"pid": bots[n], "game": h["game"], "q": h["q"], "choice": h["question"]["answer"], "t": h["now"] - h["opens_at"]})
    act("reveal", force=True)
    host.reload()
    host.wait_for_selector("text=Next question")
    check("the main button rests after a reload too", host.locator("#main").is_disabled())
    firsts = lambda: sorted(r.split("\n")[1] for r in host.locator("#now .row").all_inner_texts() if r.startswith("1st"))
    check("the pay card names both on an exact tie", until(lambda: firsts() == ["Pat", "Sam"]), text(host)[:300])
    host.click("text=Don't count this question")
    check("a question left out says nobody gets paid", until(lambda: "Not counted" in text(host) and "Nobody gets paid" in text(host)))


def case_upgrade():
    """The site is upgraded during the party: open phones fetch the new page, but not during a question."""
    question()
    ann.evaluate("window.__old = 1")
    ann.route("**/api/state*", lambda r: (lambda a: r.fulfill(response=a, json={**a.json(), "pages": "new"}))(r.fetch()))
    pause(2.5)
    check("an upgrade during a question: the phone stays put", ann.evaluate("window.__old") == 1)
    act("reveal", force=True)
    def reloaded():
        try:
            return ann.evaluate("window.__old") is None
        except Error:  # asked while the page was loading
            return False

    check("after the reveal the phone loads the new page, once", until(reloaded) and until(lambda: "Ann" in text(ann)))
    ann.evaluate("window.__old = 1")
    pause(2.5)
    check("and only once", ann.evaluate("window.__old") == 1)
    ann.unroute_all(behavior="ignoreErrors")
    pg = phone(cr, "Private", "Storage.prototype.setItem = function () { throw 1; };", **P.devices["Pixel 5"])
    until(lambda: "Private" in people())
    pg.evaluate("window.__old = 1")
    pg.route("**/api/state*", lambda r: (lambda a: r.fulfill(response=a, json={**a.json(), "pages": "new"}))(r.fetch()))
    pause(2.5)
    check("a phone that can't save its seat is left alone", pg.evaluate("window.__old") == 1)
    pg.context.close()
    act("kick", n=people()["Private"]["n"])


def case_removed():
    question()
    others_play()
    choices(bo).nth(host_state()["question"]["answer"]).click()
    until(lambda: server_has("Bo"))
    act("reveal", force=True)
    had = people()["Bo"]["score"]
    act("kick", n=people()["Bo"]["n"])
    check("removed by mistake: a join screen with the name filled in", until(lambda: bo.locator("#app input").count() == 1) and bo.input_value("#app input") == "Bo")
    bo.click("#app button.go")
    check("removed by mistake: back in", until(lambda: "Bo" in people() and bo.locator("#app input").count() == 0))
    p = people()["Bo"]
    api.post("/api/host/edit", json={"n": p["n"], "name": "Bo", "money": had - p["score"]})
    check("removed by mistake: the host can give the money back by hand", people()["Bo"]["score"] == had and until(lambda: str(had) in text(bo)))


def case_renaming():
    act("game", game="lobby")
    bo.click("text=Fix my name")
    until(lambda: "Never mind" in text(bo))
    act("kick", n=people()["Bo"]["n"])
    check("removed with the name form open: an ordinary join screen", until(lambda: "Join the party" in text(bo) and "Never mind" not in text(bo)), text(bo))
    bo.click("#app button.go")
    check("removed with the name form open: back in", until(lambda: "Bo" in people()))


def case_reload():
    question()
    choices(ann).nth(1).click()
    until(lambda: server_has("Ann"))
    ctx = ann.context
    ann.goto(B + "/key")
    ann.go_back()
    check("back button: the locked answer is still there", until(lambda: locked(ann)))
    fresh = phone(cr, "Backy", **P.devices["Pixel 5"])
    until(lambda: "Backy" in people())
    fresh.go_back()
    pause(1)
    check("one accidental Back stays in the game", fresh.url.startswith(B) and "Backy" in text(fresh), fresh.url)
    fresh.context.close()
    act("kick", n=people()["Backy"]["n"])
    pg = ctx.new_page()
    pg.goto(B)
    check("page closed and opened again: the locked answer is still there", until(lambda: locked(pg)))
    pg.close()
    private = phone(wk, **P.devices["iPhone SE"])
    check("private window closed and reopened: a join screen, not a dead page", private.locator("#app input").count() == 1)
    private.context.close()


def case_clock():
    for name, off in (("Fast", 3600), ("Slow", -3600)):
        pg = phone(cr, name, f"(() => {{ var real = Date.now.bind(Date); Date.now = () => real() + {off * 1000}; }})()", **P.devices["Pixel 5"])
        question()
        choices(pg).first.wait_for(timeout=10000)
        pause(3)
        mine, theirs = pg.inner_text("#where"), ann.inner_text("#where")
        secs = [int(w.split(" · ")[1].split()[0]) if " · " in w else -999 for w in (mine, theirs)]
        check(f"clock {off / 3600:+.0f} h: same countdown as a right clock ({mine!r} / {theirs!r})", abs(secs[0] - secs[1]) <= 1)
        right = host_state()["question"]["answer"]
        choices(pg).nth(right).click()
        until(lambda: server_has(name))
        act("reveal", force=True)
        t = next((f["t"] for f in host_state()["fastest"] if f["name"] == name), -1)
        check(f"clock {off / 3600:+.0f} h: the answer is timed fairly ({t} s)", 1.5 <= t <= 7)
        act("kick", n=people()[name]["n"])
        pg.context.close()


def case_sleep():
    question()
    first = ann.locator("#app h2").text_content()
    ann.context.set_offline(True)
    for _ in range(3):
        others_play()
        act("reveal", force=True)
        act("next")
    s = host_state()
    pause(max(0, s["opens_at"] - s["now"]) + .5)
    ann.context.set_offline(False)
    now = s["question"]["text"]
    check("asleep through three questions: the right one on waking", until(lambda: now in text(ann), 8) and ann.text_content("#where").startswith("4 of"), text(ann)[:120])
    check("asleep through three questions: not the old one", first not in text(ann))
    choices(ann).nth(0).click()
    check("asleep through three questions: can answer it", until(lambda: locked(ann) and server_has("Ann")))


def case_slow():
    for lag in (4, 8):
        script = f"(() => {{ var real = window.fetch.bind(window); window.fetch = (a, b) => new Promise(ok => setTimeout(ok, {lag * 1000})).then(() => real(a, b)); }})()"
        act("reset")
        act("game", game="warmup")
        pg = phone(cr, script=script, **P.devices["Pixel 5"])
        name = f"Lag{lag}"
        if until(lambda: pg.locator("#app input").count() == 1, 25):
            join(pg, name)
        got_in = until(lambda: name in people() and pg.locator("#app h1:has-text('in')").count() + pg.locator("#app .rules, #app .head").count() > 0, 30)  # choosing a bear is in, too
        check(f"{lag} s per request: can join", got_in, text(pg)[:120])
        act("next")
        if lag == 8:  # a 10-second question is over before this phone can hear of it and answer
            pause(12)
            act("reveal", force=True)
            check("8 s per request: too slow to answer, but it catches up and says so", until(lambda: "No answer" in text(pg), 25), text(pg)[:120])
            pg.context.close()
            act("kick", n=people()[name]["n"])
            continue
        shown = until(lambda: choices(pg).count() == 4, 20)
        check(f"{lag} s per request: sees the question", shown, text(pg)[:120])
        if shown:
            choices(pg).first.click()
            check(f"{lag} s per request: the answer lands", until(lambda: server_has(name), 20))
        pg.context.close()
        if name in people():
            act("kick", n=people()[name]["n"])


def race():
    act("reset")
    act("game", game="math")
    act("next")
    ann.wait_for_selector("text=/^1 of 15 ·/", timeout=15000)  # not the pad left over from the last race
    return host_state()["problems"]


def solve(pg, problems, start, count):
    for p in problems[start:start + count]:
        for c in str(p["answer"]):
            pg.click(f".pad button:text-is('{c}')")
        pg.click(".pad .go")


def math_done(name):
    m = people()[name]["math"]
    return m["done"] if m else 0


def case_math():
    problems = race()
    solve(ann, problems, 0, 2)
    until(lambda: math_done("Ann") == 2)
    ann.route("**/api/math", lambda r: r.abort())
    solve(ann, problems, 2, 3)
    pause(3)
    check("math cut halfway: (control) the server has only the first two", math_done("Ann") == 2)
    ann.unroute("**/api/math")
    check("math cut halfway: every answer typed arrives once the signal is back", until(lambda: math_done("Ann") == 5, 8), str(math_done("Ann")))

    problems = race()
    ann.route("**/api/math", lambda r: r.abort())
    solve(ann, problems, 0, 15)
    pause(2)
    check("math never sent, all 15 typed: the phone says they are not in yet", any(w in text(ann).lower() for w in ("sending", "not in", "no connection", "reconnect", "signal")),
          "shows: " + " ".join(text(ann).split())[:120])
    ann.unroute("**/api/math")
    check("math 15 typed offline: all arrive when the signal is back", until(lambda: math_done("Ann") == 15, 8))

    problems = race()
    ann.route("**/api/math", lambda r: r.abort())
    solve(ann, problems, 0, 3)
    ann.wait_for_selector("text=3 of 15 done", timeout=40000)
    pause(4)
    act("reveal", force=True)
    ann.unroute("**/api/math")
    ann.wait_for_selector("text=Math Race", timeout=10000)
    pause(5)
    check("math never sent before time ran out: the guest is told plainly it did not arrive",
          any(w in text(ann).lower() for w in ("did not", "didn't", "not get", "show the host", "tell the host")), " ".join(text(ann).split())[:120])
    p = people()["Ann"]
    api.post("/api/host/edit", json={"n": p["n"], "name": "Ann", "right": 3, "t": 30})
    check("math never sent: the host can put the result in", until(lambda: "3 of 15 right" in text(ann)))


def case_restart():
    global srv

    def down():
        srv.kill()
        srv.wait()

    question()
    asked = ann.locator("#app h2").text_content()
    choices(ann).nth(1).click()
    until(lambda: server_has("Ann"))
    down()
    choices(bo).nth(2).click()  # tapped while the server is down
    pause(2)
    check("restart mid-question: an answer tapped while it is down does not say 'Locked in'", not locked(bo))
    srv = serve()
    check("restart mid-question: same question, locked answer kept", until(lambda: locked(ann) and server_has("Ann")) and host_state()["question"]["text"] == asked)
    check("restart mid-question: the answer tapped while down lands", until(lambda: server_has("Bo"), 12))

    act("reveal", force=True)
    ann.wait_for_selector("#app .choice.right", timeout=10000)
    before, score = ann.inner_text("#app"), people()["Ann"]["score"]
    down()
    pause(3)
    srv = serve()
    pause(3)
    check("restart on a result: same screen, same score", ann.inner_text("#app") == before and people()["Ann"]["score"] == score)
    check("restart on a result: the host's page carries on", until(lambda: host.locator("#main:has-text('Next question'):not([disabled])").count() == 1))

    problems = race()
    solve(ann, problems, 0, 2)
    until(lambda: math_done("Ann") == 2)
    down()
    solve(ann, problems, 2, 2)
    srv = serve()
    check("restart mid-math: all four answers are there", until(lambda: math_done("Ann") == 4, 10), str(math_done("Ann")))
    check("restart mid-math: the phone is on problem 5", until(lambda: "5 of 15" in text(ann)))


def case_screen():
    tv = cr.new_context(viewport={"width": 1366, "height": 768}).new_page()
    tv.on("pageerror", lambda e: errors.append(str(e)))
    tv.route("**/*youtube*/**", lambda r: r.abort())  # the clip can never load
    tv.goto(B + "/screen")
    tv.fill("#code", KEY)
    tv.click("#begin")
    question("movies")
    pause(12)
    check("clip will not play: the host can still reveal", host.locator("#force:not([hidden])").count() == 1)
    act("reveal", force=True)
    check("clip will not play: and go to the next one", until(lambda: host.locator("#main:has-text('Next question'):not([disabled])").count() == 1))

    question()
    shown = host_state()["question"]["text"]
    check("big screen shows the question", until(lambda: shown in text(tv), 8))
    tv.reload()
    tv.click("#begin")
    check("laptop reloaded mid-question: right screen after one click, no code asked", until(lambda: shown in text(tv), 8))
    tv.context.set_offline(True)
    pause(2)
    act("reveal", force=True)
    act("next")
    nxt = host_state()["question"]["text"]
    pause(3)
    tv.context.set_offline(False)
    check("laptop sleeps or loses signal: right screen again", until(lambda: nxt in text(tv), 10))
    tv.context.close()


# a stand-in for YouTube whose clips start `stall` seconds late, or stick at the second `stick`
SLOW_YT = """window.stall = 0; window.YT = {Player: function (id, o) { var at = 0, since = 0, on = false, p = this;
  function late() { return Date.now() / 1000 - since; }
  function now() { return Math.min(on && late() > 0 ? at + late() : at, window.stick || 1e9); }
  function go() { since = Date.now() / 1000 + window.stall; on = true; }
  p.loadVideoById = function (v) { at = v.startSeconds; go(); };
  p.getCurrentTime = now; p.getPlayerState = function () { return !on ? 2 : late() > 0 && !(window.stick && now() >= window.stick) ? 1 : 3; };
  p.pauseVideo = function () { at = now(); on = false; }; p.playVideo = function () { if (!on) go(); };
  p.seekTo = function (t) { at = t; since = Date.now() / 1000; };
  p.mute = p.unMute = p.setVolume = p.unloadModule = function () {};
  setTimeout(o.events.onReady, 50); }}; window.onYouTubeIframeAPIReady();"""


def case_clip():
    tv = cr.new_context(viewport={"width": 1366, "height": 768}).new_page()
    tv.on("pageerror", lambda e: errors.append(str(e)))
    tv.route("https://www.youtube.com/iframe_api", lambda r: r.fulfill(content_type="text/javascript", body=SLOW_YT))
    showing = lambda: tv.evaluate("document.getElementById('stage').className === ''")
    act("reset")
    act("game", game="movies")
    tv.goto(B + "/screen")
    tv.fill("#code", KEY)
    tv.click("#begin")
    check("clip loads before the first question", until(lambda: host_state()["clip_ready"], 8))
    tv.evaluate("stall = 6")
    act("next")
    check("a clip six seconds late still plays", until(showing, 20))
    tv.evaluate("stall = 0; stick = clip.start + 2")
    pause(3)
    check("a frozen clip is still on the big screen", showing())
    tv.evaluate("stick = 0")
    act("replay")
    check("play the clip again: a frozen clip goes away", until(lambda: not showing(), 3))
    check("play the clip again: and plays from its start", until(showing, 10) and tv.evaluate("player.getCurrentTime() - clip.start < 1.5"))
    check("and ends by itself", until(lambda: not showing(), 13))
    tv.evaluate("stall = 99")
    act("reveal", force=True)
    act("next")
    check("a clip that never comes: the room is told, with time left to answer", until(lambda: "Clip didn't load" in text(tv), 22) and server_time_left() > 5, str(server_time_left()))
    tv.context.close()


def case_bears():
    """Everyone picks a different bear, and a taken one goes gray on the other phones by itself."""
    act("reset")
    def head(pg, name):
        return pg.locator(f"#app .head[aria-label^='{name}']")

    def taken():
        return {p["name"]: p["bear"] for p in api.get("/api/tv").json()["board"]}

    for pg in (ann, bo):
        pg.click("text=Change my bear")
        pg.wait_for_selector(".head")
    was = taken()
    check("two guests never start with the same bear", was["Ann"] and was["Bo"] and was["Ann"] != was["Bo"], str(was))
    head(ann, "Not a Bear").click()
    t = time.time()
    gone = until(lambda: head(bo, "Not a Bear").is_disabled(), 5)
    check("a bear Ann takes goes gray on Bo's phone, with her name", gone and "Ann" in head(bo, "Not a Bear").inner_text(), head(bo, "Not a Bear").inner_text())
    print(f"  gray on the other phone after {time.time() - t:.1f} s")
    check("in 2.5 seconds or less", time.time() - t <= 2.5, f"{time.time() - t:.1f}")
    head(ann, "Frank").click()
    check("changing her mind frees the first one", until(lambda: head(bo, "Not a Bear").is_enabled() and head(bo, "Frank").is_disabled(), 5))

    for pg in (ann, bo):  # the tap itself, so both leave at the same moment
        pg.evaluate("setTimeout(function () { document.querySelector(\".head[aria-label^='Betty Yeti']\").click(); }, 400)")
    check("two taps at once: one gets it", until(lambda: list(taken().values()).count("yeti") == 1, 5), str(taken()))
    winner, loser = (ann, bo) if taken()["Ann"] == "yeti" else (bo, ann)
    check("the other is told, and keeps the bear they had", until(lambda: loser.locator("#mybear .msg").count() == 1, 5) and taken()["Bo" if loser is bo else "Ann"] not in (None, "yeti"),
          loser.inner_text("#mybear"))
    check("and can go on", until(lambda: loser.locator("#mybear .go").is_enabled() and head(loser, "Betty Yeti").is_disabled(), 5))
    loser.screenshot(path=str(OUT / "bears-beaten.png"))

    bo.context.set_offline(True)
    head(bo, "Razz").click()
    check("no signal: the phone says so", until(lambda: "No connection" in bo.inner_text("#mybear"), 15), bo.inner_text("#mybear"))
    bo.context.set_offline(False)

    act("game", game="trivia")
    act("next")
    check("a question comes first: the bears give way to it", until(lambda: choices(ann).count() > 0 and choices(bo).count() > 0))
    act("reveal", force=True)
    act("reset")
    zoe = phone(cr, "Zoe", **P.devices["Pixel 5"])
    zoes = until(lambda: taken().get("Zoe")) and taken()["Zoe"]
    act("kick", n=people()["Zoe"]["n"])
    zoe.context.close()
    check("someone removed gives their bear back", zoes and zoes not in taken().values(), str(zoes))


def tile(pg, name):
    return pg.locator(f"#app .target[aria-label='Throw at {name}']")


def splat(pg):
    return pg.locator("#splat").inner_text().lower()


def case_snow():
    """Snowballs thrown at the same moment both land, once, and a question sweeps them away."""
    act("reset")
    for pg, other in ((ann, "Bo"), (bo, "Ann")):
        tile(pg, other).wait_for(timeout=10000)
    for pg, other in ((ann, "Bo"), (bo, "Ann")):
        pg.evaluate("n => setTimeout(function () { document.querySelector(\"#app .target[aria-label='Throw at \" + n + \"']\").click(); }, 400)", other)
    check("thrown at once: each phone sees who hit it", until(lambda: "bo got you" in splat(ann) and "ann got you" in splat(bo), 6), f"{splat(ann)!r} {splat(bo)!r}")
    check("the splat never takes a tap", ann.evaluate("!document.elementFromPoint(innerWidth / 2, innerHeight / 2).closest('#splat')"))
    ann.screenshot(path=str(OUT / "snow-hit.png"))
    check("the splat goes by itself", until(lambda: not splat(ann), 4))
    pause(1.5)
    check("and the same hit never shows twice", not splat(ann) and not splat(bo))

    act("game", game="trivia")
    tile(bo, "Ann").click()
    check("a hit on a game's intro shows too", until(lambda: "bo got you" in splat(ann), 6))
    ann.evaluate("clearTimeout(wiping)")  # or it would be gone by itself before the question
    act("next")
    check("the splat goes when a question opens", until(lambda: not splat(ann), 3))
    choices(ann).first.wait_for(timeout=10000)
    act("reveal", force=True)
    act("game", game="lobby")
    tile(ann, "Bo").wait_for(timeout=10000)
    spam = ann.evaluate("""() => new Promise(function (done) {  // ten people throwing as fast as they can, for 11 seconds
        var real = refresh, shown = 0, ticks = 0, area = 0, names = [], me = s.me.n; live = false; rested = 0;
        for (var i = 0; i < 10; i++) names.push({ n: 100 + i, name: "Guest " + i, bear: "wizard" });
        var end = Date.now() + 11000, timer = setInterval(function () {
          var at = serverNow() - 1.4;
          s = Object.assign({}, s, { crowd: names, throws: names.map(function (p) { return { id: "x" + at + p.n, from: p.n, to: me, at: at }; }) });
          hits(true); ticks++;
          if ($("splat").textContent) {
            shown++;
            var i = document.querySelector("#splat img").getBoundingClientRect(), p = document.querySelector("#splat p").getBoundingClientRect();
            area = Math.max(area, (i.width * i.height + p.width * p.height) / (innerWidth * innerHeight));
          }
          if (Date.now() > end) { clearInterval(timer); live = true; done([shown / ticks, area]); }
        }, 50); })""")
    check("ten people throwing without a break: the splat shows under a third of the time, over under a fifth of the screen", 0 < spam[0] < .33 and spam[1] < .2, str(spam))
    act("game", game="trivia"); act("next")
    choices(ann).first.wait_for(timeout=10000)
    check("no snowball fight during a question", ann.locator("#fight").count() == 0 and bo.locator("#fight").count() == 0)
    act("reset")


def case_gold():
    """The first round's winner turns gold without a tap, keeps it with another bear, and loses it at a reset."""
    act("reset")
    act("game", game="trivia")
    check("before the first round: what there is to win", until(lambda: all(pg.locator("#app .dream").count() == 1 for pg in (ann, bo)), 6))
    act("next")
    choices(ann).first.wait_for(timeout=15000)
    choices(ann).nth(host_state()["question"]["answer"]).click()
    until(lambda: server_has("Ann"))
    act("reveal", force=True)
    for _ in range(19):
        act("next")
        act("reveal", force=True)
    act("next")
    face = lambda: ann.locator("#face img").get_attribute("src")
    seen_by_bo = lambda: tile(bo, "Ann").locator("img").get_attribute("src")
    check("the winner's phone says so, in gold", until(lambda: ann.locator("#app .gilded img[src*='/gold/']").count() == 1 and "/gold/" in face(), 9), text(ann)[:200])
    check("and no other phone does", bo.locator("#app .gilded").count() == 0)

    act("game", game="movies")
    check("after it is won: no more what-you-could-win", until(lambda: "Guess the Movie" in text(bo), 6) and bo.locator("#app .dream").count() == 0)
    check("still gold in the next game, and on the other phone's grid", "/gold/" in face() and until(lambda: "/gold/" in seen_by_bo()), seen_by_bo())
    ann.click("text=Change my bear")
    was = face()
    ann.locator("#app .head:not([disabled]):not(.me)").first.click()
    check("another bear is gold too", until(lambda: face() != was and "/gold/" in face() and "/gold/" in seen_by_bo()), face())

    act("reset")
    check("reset takes it away", until(lambda: "/gold/" not in face() and "/gold/" not in seen_by_bo()))
    ann.click("#mybear .go")
    check("and the winner's card with it", ann.locator("#app .gilded").count() == 0)


CASES = {n[5:]: f for n, f in list(globals().items()) if n.startswith("case_")}
wanted = sys.argv[1:] or list(CASES)
srv = serve()
try:
    with sync_playwright() as P:
        wk, cr = P.webkit.launch(), P.chromium.launch()
        idle = cr.new_page()
        for n in ("Pat", "Sam"):
            bots[n] = api.post("/api/join", json={"name": n}).json()["pid"]
        ann = phone(wk, "Ann", **P.devices["iPhone 13"])
        bo = phone(cr, "Bo", **P.devices["Pixel 5"])
        host = host_page()
        for name in wanted:
            print(f"-- {name}", flush=True)
            try:
                CASES[name]()
            except Exception as e:  # one stuck case is a failure; the others still run
                check(f"{name}: ran to the end", False, repr(e).splitlines()[0][:300])
                print(str(e)[:3000])  # whole: Playwright's call log says why a tap never landed
                try:
                    ann.screenshot(path=str(OUT / f"{name}-phone.png"))
                    host.screenshot(path=str(OUT / f"{name}-host.png"))
                except Exception:
                    pass
            for pg in (ann, bo):  # a case that broke off must not leave a phone somewhere else for the next one
                pg.unroute_all(behavior="ignoreErrors")
                pg.context.set_offline(False)
                pg.goto(B)
        check("no script errors on any page", not errors, str(errors[:3]))
finally:
    srv.kill()
print("FAILED: " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
