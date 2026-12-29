"""The hosts' pages (run, players, the auction) and the time limits, in real browsers against a throwaway local server (about a minute).

    python e2e/admin.py                     everything
    python e2e/admin.py house               only this part (the case_ functions); each sets up what it needs

Shortens the math race to 12 seconds; the auction clock is 60 s before a bid and 16 s after one. Screenshots land in e2e/out/admin/.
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

from bears import pick

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "admin"
sys.path.insert(0, str(ROOT))
from app.content import ADDRESS  # noqa: E402
OUT.mkdir(parents=True, exist_ok=True)
B, KEY = "http://127.0.0.1:8815", "1225"
SHORT = Path(tempfile.mkdtemp()) / "short"  # while this file is there, a prize with no bids closes after 4 s
srv = subprocess.Popen([sys.executable, "-c", "import os, app.main as m, uvicorn; m.auto_reveal = lambda: None; m.LIMIT['math'] = 12; m.au.clock = lambda bids: 16 if bids else 4 if os.path.exists(os.environ['SHORT']) else 60; uvicorn.run(m.app, port=8815, log_level='warning')"],
                       cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": tempfile.mkdtemp(), "SHORT": str(SHORT)}, creationflags=0x08000000 if os.name == "nt" else 0)
api = httpx.Client(base_url=B, headers={"X-Key": KEY})
bad, errors = [], []


def check(what, ok):
    print("  ok  " if ok else "FAIL  ", what, flush=True)
    if not ok:
        bad.append(what)


def act(action, **kw):
    r = api.post("/api/host/act", json={"action": action, **kw})
    assert r.status_code == 200, r.text


def people():
    return {p["name"]: p for p in api.get("/api/host").json()["players"]}


def wide(pg, what):
    """Nothing wider than the screen on the narrowest phones we expect."""
    was = pg.viewport_size
    for w in (320, 375, 390):
        pg.set_viewport_size({"width": w, "height": 700})
        pg.wait_for_timeout(150)
        over = pg.evaluate("[document.documentElement.scrollWidth - innerWidth, [].filter.call(document.querySelectorAll('button, input, .nav a'),"
                           " function (e) { var r = e.getBoundingClientRect(); return r.width && (r.height < 44 || r.right > innerWidth + 1); }).length]")
        check(f"{what} at {w}px: nothing off the side, tap targets 44px {over}", over[0] <= 0 and over[1] == 0)
    pg.set_viewport_size(was)


def above_bar(pg, selector):
    """Pixels to spare between the lowest of these and the bar at the bottom. Below zero means hidden."""
    return pg.evaluate("s => document.querySelector('.dock').getBoundingClientRect().top - Math.max.apply(null, [].map.call(document.querySelectorAll(s), function (e) { return e.getBoundingClientRect().bottom; }))", selector)


def beside(pg, button, words):
    """The refusal shows, on screen, within a thumb of the button."""
    pg.wait_for_selector(f"#err:has-text('{words}')")
    e, b = pg.locator("#err").bounding_box(), pg.locator(button).first.bounding_box()
    gap = max(e["y"] - (b["y"] + b["height"]), b["y"] - (e["y"] + e["height"]))
    check(f"'{words}' shows beside the button ({gap:.0f}px away)", -0.5 <= gap <= 90 and 0 <= e["y"] and e["y"] + e["height"] <= pg.viewport_size["height"])


def money(n):
    return f"${n:,}"


def bar(pg, to):
    pg.click(f".nav a:text-is('{to}')")
    pg.wait_for_load_state()
    pg.wait_for_selector(".nav a.here")
    check(f"bar: {to} opens without asking for the code", pg.locator(".nav a.here").inner_text().lower() == to.lower() and not pg.is_visible("#code"))


def page(browser, **kw):
    pg = browser.new_context(**kw).new_page()
    pg.on("pageerror", lambda e: "access control" in str(e) or errors.append(str(e)))  # WebKit's words for a request cut off by leaving the page
    return pg


def shot(pg, n, full=False):
    pg.screenshot(path=str(OUT / f"{n}.png"), full_page=full)


def sign_in(pg, path):
    pg.goto(B + path); pg.fill("#code", KEY); pg.click("#start button" if path == "/admin" else "#enter")
    pg.wait_for_selector(".nav a.here" if path == "/admin" else "#main")


def case_games():
    """Joining, the bar on the host pages, then a trivia question and the math race with two players."""
    global bo, host2
    ann.goto(B); ann.wait_for_selector("text=One phone per person"); shot(ann, "01-join")
    ann.fill("input", "Ann"); ann.click("button.go"); pick(ann); ann.wait_for_selector("text=/10 or older|How to win/"); ann.locator("text=10 or older").count() and ann.click("text=10 or older"); ann.wait_for_selector("text=How to win"); shot(ann, "02-lobby")
    bo = api.post("/api/join", json={"name": "Bo"}).json()["pid"]
    tv.goto(B + "/screen"); tv.fill("#code", KEY); tv.click("#begin"); tv.wait_for_selector("text=One phone per person"); shot(tv, "03-tv-lobby")
    for i, g in enumerate(("movies", "math", "trivia")):
        act("game", game=g)
        tv.wait_for_selector(".rules"); tv.wait_for_timeout(900); shot(tv, f"04-tv-rules-{g}")
        ann.wait_for_timeout(700); shot(ann, f"05-rules-{g}")

    admin.goto(B + "/admin"); admin.fill("#code", KEY); admin.click("#start button"); admin.wait_for_selector("text=Edit"); shot(admin, "06-admin", True)

    # ---- the same bar on all three host pages
    # its own page: WebKit reports a poll cut off by leaving a page as an error, which is not one (as in run.py)
    walker = wk.new_context(**devices["iPhone 13"]).new_page()
    walker.on("pageerror", lambda e: "access control" in str(e) or errors.append(str(e)))
    walker.goto(B + "/admin"); walker.fill("#code", KEY); walker.click("#start button"); walker.wait_for_selector("text=Edit")
    check("admin has the bar", walker.locator(".nav a").count() == 3)
    if walker.locator(".nav a").count() == 3:
        bar(walker, "Run"); walker.wait_for_selector("#main")
        walker.goto(B + "/key"); walker.wait_for_selector("#out li")
        sheets = walker.locator(".mathkey").evaluate_all("a => a.map(o => o.children.length)")
        check(f"/key still opens, with one math list {sheets}", sheets == [15])
        shot(walker, "20-key", True); wide(walker, "answers"); walker.emulate_media(media="print"); shot(walker, "20-key-print"); walker.emulate_media(media="screen")
        walker.goto(B + "/host"); walker.wait_for_selector("#main")
        bar(walker, "Players"); walker.wait_for_selector("text=Edit")
        bar(walker, "More")
        with walker.context.expect_page() as new:
            walker.click("text=Guest view")
        guest = new.value; guest.wait_for_load_state()
        check("Guest view opens the guest page in a new tab", guest.url == B + "/" and walker.url == B + "/admin#more")
        guest.close()
    walker.context.close()
    fresh = page(wk, **devices["iPhone 13"]); fresh.goto(B + "/key"); fresh.wait_for_timeout(1500)
    fresh.wait_for_selector("#code, #out li"); check("answers without a code shows the code form", fresh.is_visible("#code"))
    if fresh.is_visible("#code"):
        fresh.fill("#code", KEY); fresh.click("#start button"); fresh.wait_for_selector("#out li")
        check("the code opens the answers", True)
    fresh.context.close()
    counts = lambda: admin.locator("#counts b").all_inner_texts()
    admin.wait_for_timeout(1200)
    here = sum(not x["away"] for x in people().values())
    check(f"counts: players, playing now, question {counts()}", counts()[:2] == ["2", str(here)] and len(counts()) == 3)

    # nobody answers: the question closes by itself
    act("next"); ann.wait_for_selector(".choice", timeout=9000); ann.wait_for_timeout(1500); shot(ann, "07-ask"); shot(tv, "08-tv-ask")
    right = api.get("/api/host").json()["question"]["answer"]
    api.post("/api/answer", json={"pid": bo, "game": "trivia", "q": 0, "choice": right, "t": 3})

    # meanwhile the admin types slowly; a changing score must not wipe the form
    admin.click(".row[data-name='bo'] button"); admin.fill("label:has-text('Name') input", "Uncle Bo"); admin.fill("label:has-text('Dollars') input", "250")
    shot(admin, "09-edit", True)
    ann.wait_for_selector("text=Time's up!", timeout=35000); tv.wait_for_selector("text=Time's up!"); shot(ann, "10-timesup"); shot(tv, "11-tv-timesup")
    check("answers are gone from the phone once time is up", ann.locator(".choice:not([disabled])").count() == 0)
    # two people run the game: when one reveals, the other's button must not turn into a live "Next question"
    host2 = page(wk, **devices["iPhone 13"]); host2.goto(B + "/host")
    host2.click("text=Back to the game"); host2.wait_for_selector("text=Host sign-in")
    check("a guest who opened host sign-in can get back", host2.url == B + "/"); host2.goto(B + "/host"); host2.fill("#code", KEY); host2.click("#enter")
    host2.wait_for_selector("#main:has-text('Reveal the answer'):not([disabled])")
    act("reveal")
    seen = host2.wait_for_function("() => { var m = document.getElementById('main'); return m.textContent === 'Next question' && (m.disabled ? 'resting' : 'live'); }", polling=20).json_value()
    check("the other host's button rests after a reveal", seen == "resting")
    host2.click("text=Don't count this question"); host2.wait_for_timeout(1300)
    check("it keeps resting after another tap", host2.locator("#main[disabled]").count() == 1); act("count")
    host2.wait_for_selector("#main:not([disabled])", timeout=5000); admin.wait_for_timeout(1000)
    held = people()["Bo"]["score"]
    check("what the admin typed survives money changing", admin.input_value("label:has-text('Dollars') input") == "250")
    check("the open form shows the balance of now", admin.inner_text("#bal") == money(held))
    check("there is no age question and there are no point fields", not admin.locator("#edit >> text=/Age|points/").count())
    admin.click("text=Save"); admin.wait_for_selector("#edit", state="hidden")
    check("saving adds $250 to the money earned meanwhile, and renames", people()["Uncle Bo"]["score"] == held + 250)
    admin.wait_for_selector(f"#err:has-text('Saved. Uncle Bo now has {money(held + 250)}.')"); shot(admin, "09-saved")
    check("the page shows the new balance back", money(held + 250) in admin.inner_text(".row[data-name='uncle bo']"))
    tv.wait_for_timeout(800); shot(tv, "12-tv-revealed")

    admin.click(".row[data-name='ann'] button"); admin.fill("label:has-text('Name') input", "uncle bo"); admin.click("text=Save")
    admin.wait_for_selector("text=already playing"); check("a taken name is refused with a reason", "Ann" in people()); shot(admin, "13-taken")
    check("math is locked before the race", admin.locator("label:has-text('Math') input[disabled]").count() == 2)
    admin.fill("label:has-text('Name') input", "Ann"); admin.select_option("#edit select", label="Take money away")
    admin.fill("label:has-text('Dollars') input", "500"); admin.click("text=Save")
    beside(admin, "#edit button.go", "below zero"); shot(admin, "13-below-zero")
    check("taking too much is refused and nothing moves", people()["Ann"]["score"] == 100)
    admin.fill("label:has-text('Dollars') input", "40"); admin.click("text=Save"); admin.wait_for_selector("#edit", state="hidden")
    check("money can be taken away", people()["Ann"]["score"] == 60)
    had = len(errors)
    admin.route("**/api/host", lambda route: route.abort())
    admin.click(".row[data-name='ann'] button"); admin.click("#edit button.go")
    admin.wait_for_selector("#err:text-is('Saved.')")
    check("a save whose read back fails still says so", True)
    admin.unroute("**/api/host"); admin.wait_for_timeout(1300)
    errors[had:] = [e for e in errors[had:] if "api/host" not in e]  # the reads cut off on purpose

    act("game", game="math"); act("next"); ann.wait_for_selector(".pad", timeout=9000)
    h = api.get("/api/host").json()["problems"][0]
    for c in str(h["answer"]):
        ann.click(f".pad button:text-is('{c}')")
    ann.click(".pad .go"); ann.wait_for_selector("text=2 of 15"); shot(ann, "14-math")
    admin.wait_for_timeout(1300); admin.click(".row[data-name='ann'] button")
    check("math results stay hidden while the race is on", admin.input_value("label:has-text('Math right') input") == "")
    admin.click("text=Cancel")
    ann.wait_for_selector("text=1 of 15 done", timeout=15000); shot(ann, "15-math-over"); tv.wait_for_selector("text=Time's up!"); shot(tv, "16-tv-math-over")
    time.sleep(3.2); act("reveal")
    ann.wait_for_selector("text=1 of 15 right"); admin.wait_for_timeout(1200)
    admin.click(".row:has-text('Uncle Bo') button"); admin.fill("label:has-text('Math right') input", "14"); admin.fill("label:has-text('Math time') input", "61.5"); admin.click("text=Save")
    tv.wait_for_selector("text=14 right, 1:01.50"); shot(tv, "17-tv-math-fixed")
    check("a corrected math result wins the race on the big screen", tv.text_content(".champ") == "Uncle Bo")
    ann.wait_for_selector("text=2nd place"); check("the other phone moves to 2nd", True)

    admin.click(".nav a:text-is('More')"); admin.click("text=Restart Trivia"); check("one tap resets nothing", people()["Uncle Bo"]["scores"]["trivia"] > 0)
    admin.wait_for_selector("text=Restart Trivia", timeout=15000)  # the first tap has worn off
    # both taps inside the page, so they are quick however busy the computer is
    admin.locator("button:text-is('Restart Trivia')").evaluate("b => { b.click(); b.click(); }"); admin.wait_for_timeout(200)
    check("a quick double tap resets nothing", people()["Uncle Bo"]["scores"]["trivia"] > 0)
    admin.wait_for_timeout(500); admin.click("text=Tap again to confirm"); admin.wait_for_timeout(700)
    s = people()["Uncle Bo"]["scores"]; check("two taps restart trivia only", s["trivia"] == 0 and s["math"] == 290); admin.click(".nav a:text-is('Players')")
    # ---- a full house: 60 players, long names, the filter and the edit form while scores arrive
    host2.wait_for_timeout(1300); shot(host2, "28-host-math-done", True)
    full = host2.viewport_size
    for w in (320, full["width"]):
        host2.set_viewport_size({"width": w, "height": full["height"]})
        cut = host2.evaluate("""() => [].flatMap.call(document.querySelectorAll('#now .row .who'), e => { const t = e.firstChild, out = [];
            for (const m of t.data.matchAll(/\\S+/g)) { const r = document.createRange(); r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length); if (r.getClientRects().length > 1) out.push(m[0]); } return out; })""")
        check(f"math results: no name is broken mid-word at {w} wide {cut}", host2.locator("#now .row .who").count() == 2 and not cut)


def case_house():
    """The host's page during a movie question, then 60 players, then start over."""
    global bo, host2
    if not people():  # run without the games part: its two players, the big screen and both hosts
        ann.goto(B); ann.fill("input", "Ann"); ann.click("button.go"); pick(ann); ann.wait_for_selector("text=How to win")
        bo = api.post("/api/join", json={"name": "Uncle Bo"}).json()["pid"]
        tv.goto(B + "/screen"); tv.fill("#code", KEY); tv.click("#begin"); tv.wait_for_selector("text=One phone per person")
        sign_in(admin, "/admin")
        host2 = page(wk, **devices["iPhone 13"]); sign_in(host2, "/host")
    act("game", game="movies"); act("next"); host2.wait_for_selector("text=Play the clip again"); host2.wait_for_timeout(1300); shot(host2, "29-host-movie")
    s_ = api.get("/api/host").json()["question"]
    h_ = api.get("/api/host").json(); time.sleep(max(0, h_["opens_at"] - h_["now"]) + .5)
    api.post("/api/answer", json={"pid": bo, "game": "movies", "q": 0, "choice": s_["answer"], "t": .4}).raise_for_status()
    host2.wait_for_timeout(1300)
    text = host2.inner_text("#host")
    check("hosts are playing: no right answer before the reveal", s_["choices"][s_["answer"]] not in text and "right answer" not in text.lower())
    check("and no names of who has it", "Uncle Bo" not in text)
    was = host2.viewport_size
    for w, h in ((320, 568), (375, 548)):
        host2.set_viewport_size({"width": w, "height": h}); host2.evaluate("scrollTo(0, 0)"); host2.wait_for_timeout(300); shot(host2, f"29-host-movie-{w}")
        gap = above_bar(host2, "#now button.quiet")
        check(f"Play the clip again shows above the big button at {w}x{h} ({gap:.0f}px spare)", gap >= 0)
    host2.set_viewport_size(was)
    act("reveal", force=True); host2.wait_for_selector("text=Fastest three, $5 each")
    act("next"); host2.wait_for_selector("#waiting"); act("reveal", force=True); host2.wait_for_selector("text=Nobody got this one"); host2.wait_for_timeout(1300); shot(host2, "30-host-nobody")
    check("the host sees who gave no answer", "No answer: " in host2.inner_text("#now") and "Ann" in host2.inner_text("#now"))
    host2.click("#tools >> text=Don't count this question"); host2.wait_for_selector("#tools >> text=Count this question again")
    check("a question can be left out", api.get("/api/host").json()["void"] is True)
    host2.wait_for_timeout(1100); host2.click("#tools >> text=Count this question again"); host2.wait_for_selector("#tools >> text=Don't count this question")
    check("and counted again", api.get("/api/host").json()["void"] is False)
    longs = ["WWWWWWWWWWWWWWWWWWWW", "Grandma Dorothy Faye", "Uncle Christopher Jr"]
    names = longs + ("Grandpa Walt,Oscar,Nadia,Tessa,Lena,Remy,Winston,Aunt Henrietta,Emma,Noah,Olivia,Liam,Ava,Mason,Sophie,Lucas,Mia,Ethan,Lily,Jack,Hazel,"
                     "Owen,Ruby,Henry,Nora,Caleb,Claire,Wyatt,Ivy,Hudson,June,Parker,Tess,Miles,Paige,Reed,Quinn,Beckett,Zed,Amy,Ben,Cal,Dee,Eve,Fay,Gus,"
                     "Hal,Ike,Jan,Kit,Lou,Max,Ned,Oz,Pam").split(",")[:55]
    crowd = {n: api.post("/api/join", json={"name": n}).json()["pid"] for n in names}
    act("game", game="trivia"); act("next")
    q = api.get("/api/host").json()
    time.sleep(max(0, q["opens_at"] - q["now"]) + 1.5)
    for n, secs in zip(longs + ["Tessa", "Lena"], (1, 1.1, 1.2, 1.2, 1.4)):  # a tie for third
        api.post("/api/answer", json={"pid": crowd[n], "game": "trivia", "q": 0, "choice": q["question"]["answer"], "t": secs})
    host2.wait_for_selector("#waiting"); host2.wait_for_timeout(1300); shot(host2, "21-host-open"); wide(host2, "controls, question open")
    act("reveal", force=True)
    host2.wait_for_selector("text=Fastest three, $5 each"); host2.wait_for_timeout(1300); shot(host2, "22-host-pay"); shot(host2, "23-host-pay-full", True)
    wide(host2, "controls, fastest three")
    check("fastest three lists everyone tied for third, and nobody slower", host2.locator("#now .row").count() == 4 and "Lena" not in host2.inner_text("#now .pad"))

    admin.wait_for_selector(f"#players >> text={longs[0]}"); shot(admin, "24-admin-full"); wide(admin, "admin, 60 players")
    best = max(people().values(), key=lambda x: (x["score"], -x["n"]))
    check("60 players, best first", admin.locator("#players .row").count() == len(people()) == 60 and best["name"] in admin.locator("#players .row").first.inner_text())
    if admin.locator("#find").count():
        shown = lambda: admin.locator("#players .row:visible").count()
        admin.click("#find"); admin.keyboard.type("gran")
        check("typing part of a name filters", shown() == 2)
        dorothy = people()["Grandma Dorothy Faye"]
        api.post("/api/host/edit", json={"n": dorothy["n"], "name": dorothy["name"], "money": 7000})
        admin.wait_for_selector(f"#players >> text={money(dorothy['score'] + 7000)}")
        check("new money leaves the filter and the typed text", shown() == 2 and admin.input_value("#find") == "gran")
        shot(admin, "25-filter")
        admin.click(".row:has-text('Grandpa Walt') button")
        check("the edit form opens under that player", admin.evaluate("document.getElementById('edit').previousElementSibling.textContent.indexOf('Grandpa Walt') >= 0"))
        field = admin.locator("label:has-text('Dollars') input"); field.click(); field.fill("125")
        api.post("/api/host/edit", json={"n": dorothy["n"], "name": dorothy["name"], "money": 1000})
        admin.wait_for_timeout(2200)
        check("money arriving leaves the open form, its text and the cursor",
              field.input_value() == "125" and field.evaluate("e => e === document.activeElement"))
        shot(admin, "26-edit-open"); wide(admin, "admin, edit open")
        admin.click(".row:has-text('Grandma Dorothy Faye') button")
        check("Edit on another player starts from the latest balance", admin.inner_text("#bal") == money(people()["Grandma Dorothy Faye"]["score"]))
        admin.click("text=Cancel")
        admin.wait_for_selector(f"#players >> text={money(dorothy['score'] + 8000)}")
        check("Cancel closes the form and the list catches up", not admin.is_visible("#edit") and shown() == 2)
        admin.fill("#find", "")
        admin.click(".nav a:text-is('More')"); admin.locator("#resets").scroll_into_view_if_needed(); shot(admin, "27-resets")
    else:
        check("there is a Find a player box", False)

    tv.close(); host2.wait_for_selector("text=big screen isn't connected", timeout=15000)
    check("the big screen warning gives the party's address", ADDRESS.split("://")[1] + "/screen" in host2.inner_text("#now"))
    host2.wait_for_timeout(1300); shot(host2, "31-host-no-screen")
    admin.click("text=Start over with nobody joined"); admin.wait_for_timeout(600); admin.click("text=Tap again to confirm")
    admin.click(".nav a:text-is('Players')"); admin.wait_for_selector("text=Nobody has joined yet"); ann.wait_for_selector("text=Join the party"); check("start over sends the phones back to joining", people() == {})


def case_auction():
    if ann.url == "about:blank":  # run on its own: the join page and the Players page, with nobody joined
        ann.goto(B)
        sign_in(admin, "/admin")
    # ---- the auction, from the host's phone (390x664)
    names = ["Grandma Dorothy Faye", "Uncle Christopher Jr", "Oscar", "Nadia", "Tessa", "Lena", "Remy", "Winston", "Walt", "Emma", "Noah"]
    ids = {n: api.post("/api/join", json={"name": n}).json()["pid"] for n in names}
    for i, p_ in enumerate(people().values()):
        api.post("/api/host/edit", json={"n": p_["n"], "name": p_["name"], "money": 700 - 25 * i + (16 if not i else 0)})
    auction = lambda: api.get("/api/host").json()["auction"]
    bid = lambda who, prize, amount: api.post("/api/bid", json={"pid": ids[who], "prize": prize, "amount": amount}).raise_for_status()
    phone = page(wk, **devices["iPhone 13"]); phone.goto(B + "/host"); phone.fill("#code", KEY); phone.click("#enter"); phone.wait_for_selector("#main")
    check(f"the phone under test is {phone.viewport_size}", phone.viewport_size == {"width": 390, "height": 664})
    tap = lambda text: phone.click(f"#host button:text-is('{text}')")
    def main(text):
        try:
            phone.wait_for_selector(f"#main:text-is('{text}'):not([disabled])")
        except Exception:
            print("WANTED", text, "| SHOWN", phone.locator("#main").text_content(), phone.locator("#main").is_disabled(), "| ERR", phone.locator("#err").text_content(), "| SERVER", auction(), flush=True)
            shot(phone, "99-stuck"); raise
    settled = lambda name: (phone.wait_for_timeout(400), shot(phone, name), check(f"{name}: no 'undefined' on the page", "undefined" not in phone.inner_text("body")))

    def thumbs(what):
        small = phone.evaluate("[].filter.call(document.querySelectorAll('#host button, #host input'), function (e) { var r = e.getBoundingClientRect(); return r.width && (r.height < 44 || r.width < 44); }).length")
        over = phone.evaluate("document.documentElement.scrollWidth - innerWidth")
        check(f"{what}: tap targets 44px, nothing off the side {small, over}", not small and over <= 0)

    tap("Play a different game"); tap("Auction"); phone.wait_for_selector("text=Set up the auction")
    check("no rules before there is a prize count", phone.locator("#main:text-is('Show the auction rules')[disabled]").count() == 1)
    room = auction()["room"]
    check(f"the room is {money(room)}", phone.inner_text("#each") == f"{money(room)} in the room")
    phone.fill("#prizes", "22"); phone.wait_for_timeout(1300)
    check("a typed count says it isn't saved", phone.inner_text("#kept") == "Not saved yet")
    check("money per prize shows as the count is typed, and stays through updates", phone.inner_text("#each") == f"{money(room)} in the room, about {money(int(room / 22 + .5))} a prize")
    check("with what worked in testing", "22 to 26 prizes worked best in testing for 11 players" in phone.inner_text("#count"))
    settled("40-setup")
    for wrong in ("", "0", "61"):
        phone.fill("#prizes", wrong); tap("Save the prize count"); beside(phone, "#count button", "Pick 1 to 60")
    shot(phone, "41-count-refused")
    phone.fill("#prizes", "3"); tap("Save the prize count"); main("Show the auction rules"); thumbs("setup"); settled("42-count-saved")
    check("a saved count says so and the headline changes", phone.inner_text("#kept") == "Saved: 3 prizes" and "3 prizes are set" in phone.inner_text("#now").lower())
    phone.fill("#prizes", "7"); act("prizes", n=5); phone.wait_for_timeout(1500)
    check("the other host's save leaves a number being typed", phone.input_value("#prizes") == "7" and phone.inner_text("#kept") == "Not saved yet")
    act("prizes", n=3); phone.fill("#prizes", "3"); phone.wait_for_timeout(1300)
    tap("Show the auction rules"); main("Start Prize 1"); settled("43-rules")
    check("the count can still be changed", phone.is_visible("#prizes") and phone.input_value("#prizes") == "3")

    act("game", game="trivia"); act("next"); act("game", game="auction")
    phone.wait_for_timeout(1300); main("Start Prize 1"); tap("Start Prize 1"); beside(phone, "#main", "Reveal the last trivia question first"); shot(phone, "43-round-open")
    act("game", game="trivia"); act("reveal", force=True); phone.wait_for_timeout(1500)
    check("a refusal goes when the party moves on", phone.locator("#err").text_content() == "")
    act("game", game="auction"); phone.wait_for_timeout(1300); main("Start Prize 1")

    tap("Start Prize 1"); phone.wait_for_selector(".bids")
    check("Sell now is off until there is a bid", phone.locator("#main:text-is('Sell now')[disabled]").count() == 1)
    check("the count form is out of the way during bidding", not phone.is_visible("#count"))
    phone.wait_for_timeout(1300); settled("44-no-bids")
    bid("Oscar", 1, 10); bid("Grandma Dorothy Faye", 1, 135); main("Sell now")
    phone.wait_for_selector(".bids >> text=$135")
    check("high bid and who has it", "Grandma Dorothy Faye" in phone.inner_text(".bids") and "prize 1 of 3" in phone.inner_text(".bids").lower())
    check("a clock", phone.inner_text("#secs").lower().endswith("sec"))
    gap = above_bar(phone, ".bids, #tools button")
    check(f"bid, clock and Cancel all show above Sell now without scrolling ({gap:.0f}px spare)", gap >= 0 and phone.evaluate("scrollY") == 0)
    thumbs("bidding"); settled("45-bidding")
    phone.wait_for_selector("#going:text-is('Going once')", timeout=12000); settled("46-going-once")
    phone.wait_for_selector("#going:text-is('Going twice')", timeout=12000)
    check("Going twice shows", True); shot(phone, "46-going-twice")
    tap("Sell now"); phone.wait_for_selector("text=Prize 1 sold")
    check("Sell now sells at the high bid", [(x["prize"], x["amount"]) for x in auction()["sales"]] == [(1, 135)])
    phone.wait_for_selector("#sales .row"); settled("47-sold")
    gap = above_bar(phone, "#sales .row")
    check(f"the newest sale and its Undo show without scrolling ({gap:.0f}px spare)", gap >= 0 and phone.evaluate("scrollY") == 0)

    main("Start Prize 2"); tap("Start Prize 2"); phone.wait_for_selector(".bids >> text=No bids"); bid("Tessa", 2, 25); main("Sell now")
    phone.wait_for_timeout(1100); tap("Cancel this one"); phone.wait_for_selector("text=Tap again to confirm")
    check("one tap cancels nothing", auction()["phase"] == "open")
    bid("Lena", 2, 50); phone.wait_for_selector(".bids >> text=$50")
    check("a new bid leaves the armed button alone", phone.locator("#tools >> text=Tap again to confirm").count() == 1)
    settled("48-cancel-armed")
    phone.click("#tools >> text=Tap again to confirm"); phone.wait_for_selector("text=Prize 3 is next")
    check("the second tap cancels, nobody pays", auction()["again"] == [2] and len(auction()["sales"]) == 1)
    tap("Play a different game"); tap("Warm-up"); beside(phone, "#games [data-game=warmup]", "Clear the auction first"); shot(phone, "49-refused-game")
    tap("Play a different game")

    paid_back = people()["Grandma Dorothy Faye"]["score"] + 135
    tap("Undo"); phone.wait_for_timeout(700)
    check("one tap undoes nothing", len(auction()["sales"]) == 1)
    phone.click("#sales >> text=Tap again to confirm"); phone.wait_for_selector("#sales .row", state="detached")
    check("Undo takes two taps and gives the money back", people()["Grandma Dorothy Faye"]["score"] == paid_back and auction()["again"] == [1, 2])
    check("prizes to run again are offered", phone.locator("#tools button:has-text('again')").count() == 2)
    main("Start Prize 3"); tap("Start Prize 3"); phone.wait_for_selector("text=Prize 3 of 3"); bid("Remy", 3, 10); main("Sell now")
    phone.wait_for_timeout(1100); box = phone.locator("#tools button").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    act("sell"); phone.wait_for_selector("text=Prize 3 sold")
    under = phone.evaluate("p => document.elementFromPoint(p[0], p[1]).textContent.slice(0, 40)", [x, y])
    print("  where Cancel was:", under, flush=True)
    start = phone.locator("#tools button").first
    look = start.evaluate("b => [b.textContent, b.disabled, +getComputedStyle(b).opacity]")
    check(f"the start button that slid in looks resting {look}", "again" in look[0] and look[1] and look[2] < 1)
    at = start.bounding_box()
    phone.mouse.click(x, y); phone.mouse.click(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2); phone.wait_for_timeout(700)
    check("taps there and on the start button within the rest do nothing", auction()["phase"] == "sold" and auction()["prize"] == 3)
    check("after the last prize the winner and the leftovers both show", "Remy pays $10" in phone.inner_text("#now") and "Prizes 1 and 2 have no owner yet" in phone.inner_text("#now"))
    phone.wait_for_selector("#now h2:text-is('Prizes 1 and 2 have no owner yet')", timeout=12000); main("Finish the auction")
    gap = above_bar(phone, "#tools button")
    check(f"their start buttons show above Finish ({gap:.0f}px spare)", gap >= 0); thumbs("leftovers"); settled("50-no-owner")
    gap = above_bar(phone, "#sales .row")
    top, down = phone.locator("#now h2").bounding_box()["y"], phone.evaluate("scrollY")
    check(f"and so does the newest sale ({gap:.0f}px spare), under the whole headline (scrolled {down:.0f}px)", gap >= 0 and top >= 0)
    phone.fill("#prizes", "2"); tap("Save the prize count"); beside(phone, "#count button", "Pick 3 or more")
    phone.click("#err"); check("a tap on a refusal clears it", phone.locator("#err").text_content() == "")

    tap("Finish the auction"); main_ = phone.wait_for_selector("#main:text-is('Results are showing')"); phone.wait_for_selector("text=Back to the auction"); phone.wait_for_timeout(1300); settled("51-final")
    text = phone.inner_text("#host").lower()
    check("no ranking by leftover money, only who won what", "top 3" not in text and "who won what" in text and "remy" in text and "results are showing" in phone.inner_text("#now").lower())
    check("Undo is still there on the final screen", phone.locator("#sales button:text-is('Undo')").count() == 1)
    tap("Back to the auction"); phone.wait_for_selector("text=Prizes 1 and 2 have no owner yet")
    check("a finish by mistake can be taken back", api.get("/api/host").json()["game"] == "auction")
    phone.wait_for_timeout(3100); tap("Start Prize 2 again"); phone.wait_for_selector("text=Prize 2 of 3"); bid("Walt", 2, 20); main("Sell now"); phone.wait_for_timeout(1100); tap("Sell now"); phone.wait_for_selector("text=Prize 2 sold")
    gap = above_bar(phone, "#sales .row")
    check(f"with two sales the newest is on top and in view ({gap:.0f}px spare)", gap >= 0 and "Prize 2" in phone.inner_text("#sales") and "Prize 3" in phone.inner_text("#older"))

    # ---- undoing an older sale once every prize has had its turn
    # armed just before "sold" turns into "between" by itself, confirmed just after
    older = phone.locator("#older button")
    phone.wait_for_timeout(4000); older.evaluate("b => b.scrollIntoView({block: 'center'})"); older.click()
    check("the sale is still announced when Undo is armed", "prize 2 sold" in phone.inner_text("#now").lower())
    where = lambda: (phone.evaluate("scrollY"), older.bounding_box()["y"])
    was = where()
    phone.wait_for_selector("#now h2:text-is('Prize 1 has no owner yet')", timeout=12000)
    check(f"the change leaves the page and the armed Undo where they were {was} {where()}", was[0] > 0 and abs(where()[0] - was[0]) < 1 and abs(where()[1] - was[1]) < 1)
    check("and nothing rests", older.is_enabled() and phone.locator("#main").is_enabled() and older.inner_text() == "Tap again to confirm")
    box = older.bounding_box(); phone.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    phone.wait_for_selector("#now h2:text-is('Prizes 1 and 3 have no owner yet')", timeout=8000)
    check("the headline counts a sale undone after the last prize", True)

    # ---- nobody bids
    SHORT.touch(); phone.wait_for_timeout(1300); tap("Start Prize 1 again")
    phone.wait_for_selector("#secs:text-is('1 sec')", timeout=8000)
    called = phone.locator("#going").text_content()
    check(f"no bids, so nothing is going once or twice {called!r}", called == "")
    phone.wait_for_selector("#now >> text=No bids on Prize 1", timeout=12000)
    SHORT.unlink()
    check("the no-bids screen says what is left", "Prizes 1 and 3 have no owner yet" in phone.inner_text("#now")); shot(phone, "50-no-bids")
    check("and nothing was sold", [x["prize"] for x in auction()["sales"]] == [2] and auction()["again"] == [1, 3])

    # ---- players page during the auction
    admin.wait_for_selector("#players >> text=Walt"); admin.click(".nav a:text-is('Players')"); admin.wait_for_timeout(1300)
    was = people()["Walt"]["score"]
    admin.click(".row[data-name='walt'] button"); admin.fill("label:has-text('Dollars') input", "30")
    had = len(errors)
    admin.route("**/api/host/edit", lambda route: route.abort()); admin.click("text=Save")
    admin.wait_for_selector("#err:not(:empty)")
    said = admin.inner_text("#err")
    check(f"a save cut off says to look at the balance first {said!r}", said == "No connection. Check the balance above before you save again.")
    check("and the balance is above Save", admin.locator("#bal").bounding_box()["y"] < admin.locator("#edit button.go").bounding_box()["y"])
    walt = people()["Walt"]
    api.post("/api/host/edit", json={"n": walt["n"], "name": "Walt", "money": 5}).raise_for_status()  # money moves while the form is open
    admin.wait_for_selector(f"#bal:text-is('{money(was + 5)}')", timeout=5000)
    check("the balance still refreshes under the open form", True)
    was += 5
    admin.unroute("**/api/host/edit"); errors[had:] = [e for e in errors[had:] if "api/host/edit" not in e]
    admin.click("text=Save")
    admin.wait_for_selector(f"#err:has-text('Saved. Walt now has {money(was + 30)}.')")
    check("a correction moves the balance during the auction", people()["Walt"]["score"] == was + 30)
    admin.click(".nav a:text-is('More')"); admin.click("text=Restart Trivia"); admin.wait_for_timeout(600); admin.click("text=Tap again to confirm")
    beside(admin, "#resets .reset button", "Clear the auction first"); shot(admin, "52-restart-refused")
    admin.click("#resets >> text=Clear the auction"); admin.wait_for_timeout(700)
    check("one tap clears no auction", len(auction()["sales"]) == 1)
    shot(admin, "53-clear-armed")
    admin.click("text=Tap again to confirm"); admin.wait_for_timeout(1000)
    a_ = auction()
    check("two taps clear the auction and the money comes back", a_["sales"] == [] and a_["prizes"] == 0 and people()["Walt"]["score"] == was + 30 + 20)

    for n, pg in (("admin", admin), ("phone", ann)):
        check(f"{n}: nothing wider than the screen", pg.evaluate("document.documentElement.scrollWidth <= innerWidth"))


CASES = {name[5:]: f for name, f in list(globals().items()) if name.startswith("case_")}

try:
    for _ in range(50):
        try:
            api.get("/"); break
        except httpx.TransportError:
            time.sleep(.2)
    with sync_playwright() as p:
        wk, cr, devices = p.webkit.launch(), p.chromium.launch(), p.devices
        ann, admin, tv = page(wk, **devices["iPhone SE"]), page(wk, **devices["iPhone 13"]), page(cr, viewport={"width": 1366, "height": 768})
        for name in sys.argv[1:] or list(CASES):
            print(f"-- {name}", flush=True)
            CASES[name]()
        check(f"no script errors {errors}", not errors)
finally:
    srv.kill()
print("FAILED: " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
