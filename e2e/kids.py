"""Kids at the party: mashing, snowballs, fighting over bears, silly names, one seat on two
screens, and a phone pinched, turned, reloaded and frozen. Real browsers against a throwaway local server.

    python e2e/kids.py                  every case (about half an hour)
    python e2e/kids.py names bears      only those
    python e2e/kids.py --secs 20 ...    mash each screen this long instead of 60 s
    python e2e/kids.py --mins 2 mashbid mash the bidding screen this long instead of 10 minutes

"ok/FAIL" lines are rules that must hold. "  --  " lines are numbers to read. Pictures go to e2e/out/kids/.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import argparse
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import httpx
from playwright.sync_api import Error, sync_playwright

from bears import pick_if_asked

ap = argparse.ArgumentParser()
ap.add_argument("cases", nargs="*")
ap.add_argument("--port", type=int, default=8980)
ap.add_argument("--secs", type=float, default=60)
ap.add_argument("--mins", type=float, default=10)
A = ap.parse_args()
ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "kids"
OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
KEY, B, DATA = "1225", f"http://127.0.0.1:{A.port}", Path(tempfile.mkdtemp())
api = httpx.Client(base_url=B, headers={"X-Key": KEY}, timeout=10)
R = random.Random(1)
bad, errors = [], []


def serve():
    proc = subprocess.Popen([sys.executable, "-c", "import app.main as m, uvicorn; m.auto_reveal = lambda: None; m.LIMIT.update(warmup=90, trivia=90, math=600);"
                             f" uvicorn.run(m.app, port={A.port}, log_level='critical')"],
                            cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": str(DATA)}, creationflags=0x08000000 if os.name == "nt" else 0)
    for _ in range(60):
        try:
            api.get("/api/state")
            return proc
        except httpx.TransportError:
            time.sleep(.2)
    raise SystemExit("server did not start")


def check(what, ok, detail=""):
    print("  ok  " if ok else "  FAIL", what, "" if ok else detail, flush=True)
    if not ok:
        bad.append(what)


def say(*what):
    print("  --  ", *what, flush=True)


def act(action, **kw):
    r = api.post("/api/host/act", json={"action": action, **kw})
    assert r.status_code == 200, r.text


def host_state():
    return api.get("/api/host").json()


def saved():
    for _ in range(20):
        try:
            return json.loads((DATA / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(.01)
    raise SystemExit("no saved state")


def join(name, bear=True):
    r = api.post("/api/join", json={"name": name, "me": True})
    assert r.status_code == 200, r.text
    pid = r.json()["pid"]
    if bear:
        for head in HEADS:
            if api.post("/api/bear", json={"pid": pid, "bear": head}).status_code == 200:
                break
    return pid


def num(pid):
    return saved()["players"][pid]["n"]


def pause(secs):
    idle.wait_for_timeout(secs * 1000)


def until(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        try:
            if cond():
                return True
        except Error:
            pass
        pause(.1)
    return False


def phone(pid=None, device="Pixel 5", browser=None, ctx=None, url="/", **kw):
    ctx = ctx or (browser or cr).new_context(**{**P.devices[device], **kw})
    if pid:
        ctx.add_init_script(f"if (location.protocol === 'http:' && !sessionStorage.kid) {{ localStorage.setItem('party-pid', '{pid}'); sessionStorage.kid = 1; }}")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.on("pageerror", lambda e: "access control" in str(e) or errors.append(str(e)))
    pg.goto(B + url)
    return pg


def page(url, w=1920, h=1080):
    """The big screen or a host's page, signed in."""
    ctx = cr.new_context(viewport={"width": w, "height": h})
    ctx.add_init_script(f"localStorage.setItem('party-key', '{KEY}')")
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(B + url)
    if url == "/screen" and pg.is_visible("#begin"):
        pg.click("#begin")
    return pg


def shot(pg, name, full=False):
    pg.screenshot(path=str(OUT / f"{name}.png"), full_page=full)


def where(pg):
    return pg.evaluate("() => { try { return [s.game, s.q === undefined ? null : s.q, s.phase || (s.auction && s.auction.phase) || null]; } catch (e) { return location.pathname; } }")


def truth():
    h = host_state()
    return [h["game"], h.get("q"), h.get("phase") or (h.get("auction") or {}).get("phase")]


def reset(*names):
    act("empty")
    return [join(n) for n in names]


# ---------------------------------------------------------------- ten fingers

class Masher:
    """Ten fingers on the glass: single taps at 20 a second anywhere on the screen, and once a second all ten at once."""

    def __init__(self, pg):
        self.pg, self.cdp, self.posts, self.asked, self.left = pg, pg.context.new_cdp_session(pg), [], Counter(), []
        pg.on("request", self.request)
        pg.on("framenavigated", lambda f: f == pg.main_frame and self.left.append((time.time(), f.url[len(B):] or "/")))

    def request(self, r):
        if "/api/" in r.url:
            path = r.url.split("/api/")[1].split("?")[0]
            self.asked[r.method + " " + path] += 1
            if r.method == "POST":
                self.posts.append((time.time(), path, r.post_data or ""))

    def point(self):
        v = self.pg.viewport_size
        return {"x": R.uniform(2, v["width"] - 2), "y": R.uniform(2, v["height"] - 2)}

    def touch(self, points):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{**p, "id": i} for i, p in enumerate(points)]})
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    def tick(self, i):
        try:
            if i % 20 == 19:
                self.touch([self.point() for _ in range(10)])
            else:
                self.touch([self.point()])
            if i % 37 == 36:  # fingers drag the page about too
                self.pg.evaluate("y => scrollTo(0, y)", R.choice((0, 0, 200, 600, 2000)))
        except Error:  # the page is changing under the finger
            pass


def mash(label, masher, other, secs, each=None):
    """Mashes one screen. `other` is a second phone: how long after a host renames its guest does it show the new name?"""
    me = other.evaluate("localStorage.getItem('party-pid')")
    masher.asked.clear()
    masher.posts.clear()
    del masher.left[:]
    n, lags, waiting, k = num(me), [], None, 0
    start = time.time()
    i, nxt = 0, start
    while time.time() - start < secs:
        now = time.time()
        if now < nxt:
            other.wait_for_timeout((nxt - now) * 1000)
        nxt = max(nxt + .05, time.time())
        masher.tick(i)
        i += 1
        if each:
            each(i)
        if waiting and i % 2 == 0:
            if other.evaluate("document.getElementById('who').textContent") == waiting[0]:
                lags.append(time.time() - waiting[1])
                waiting = None
            elif time.time() - waiting[1] > 8:
                lags.append(8.0)
                waiting = None
        if not waiting and i % 90 == 45:
            k += 1
            r = api.post("/api/host/edit", json={"n": n, "name": f"Other{k}"})
            if r.status_code == 200:
                waiting = (f"Other{k}", time.time())
    took = time.time() - start
    pause(2.5)
    off = [u for _, u in masher.left if u.split("?")[0] not in ("/", "")]
    say(f"{label}: {i} touches in {took:.0f} s ({i / took:.0f}/s); requests {sum(masher.asked.values()) / took:.1f}/s {dict(masher.asked)}")
    if lags:
        say(f"{label}: the other phone was {statistics.median(lags):.2f} s behind (median), {max(lags):.2f} s at worst, {len(lags)} probes")
    if off:
        say(f"{label}: the masher left the game page {len(off)} times: {dict(Counter(off))}")
    twice = Counter()
    last = {}
    for t, path, body in masher.posts:
        if path in ("answer", "bid", "join") and t - last.get((path, body), -9) < 1.0:
            twice[path] += 1
        last[(path, body)] = t
    check(f"{label}: nothing sent twice within a second", not twice, dict(twice))
    shot(masher.pg, f"mash-{label}")
    if "/api" not in masher.pg.url and masher.pg.url.rstrip("/") != B:
        say(f"{label}: ended on {masher.pg.url}")
        masher.pg.goto(B)
    check(f"{label}: the mashed phone is not stuck", until(lambda: where(masher.pg) == truth() and masher.pg.evaluate("document.getElementById('offline').hidden"), 8),
          f"{where(masher.pg)} vs {truth()}")


def two_phones():
    kid, other = reset("Kid", "Other")
    pg, obs = phone(kid), phone(other)
    obs.wait_for_selector("#who:has-text('Other')")
    return kid, pg, obs, Masher(pg)


def baseline(obs):
    n, lags = num(obs.evaluate("localStorage.getItem('party-pid')")), []
    for k in range(12):
        pause(R.random())
        t = time.time()
        api.post("/api/host/edit", json={"n": n, "name": f"Base{k}"})
        obs.wait_for_function("w => document.getElementById('who').textContent === w", arg=f"Base{k}", polling=50)
        lags.append(time.time() - t)
    say(f"baseline, nobody mashing: the other phone is {statistics.median(lags):.2f} s behind (median), {max(lags):.2f} s at worst")


def case_mashlobby():
    """Join, pick a bear, the lobby and a game's rules."""
    act("empty")
    other = join("Other")
    obs = phone(other)
    baseline(obs)
    pg = phone()
    m = Masher(pg)
    pg.fill("#app input", "Kid")
    mash("join", m, obs, A.secs)
    names = [p["name"] for p in saved()["players"].values()]
    check("join: mashing makes at most one seat", len(names) <= 2, names)
    say("join: seats afterwards", names)
    if len(names) < 2:
        kid = join("Kid", bear=False)
        pg.evaluate("p => localStorage.setItem('party-pid', p)", kid)
        pg.goto(B)
    kid = next(p for p, v in saved()["players"].items() if p != other)
    say("join/pick: the masher's bear", saved()["players"][kid]["bear"])
    mash("pick", m, obs, A.secs)
    mash("lobby", m, obs, A.secs)
    say("lobby: after mashing the guest is", {k: saved()["players"].get(kid, {}).get(k) for k in ("name", "title", "bear")})
    act("game", game="trivia")
    mash("intro", m, obs, A.secs)


def case_mashquiz():
    """Get ready, a question, the reveal and the end of a round."""
    kid, pg, obs, m = two_phones()
    act("game", game="trivia")
    pg.wait_for_selector("h1:text-is('Trivia')")
    act("next")
    mash("count-and-question", m, obs, A.secs)
    answers = [body for _, path, body in m.posts if path == "answer"]
    check("question: one answer sent however long the mashing", len(answers) == 1, len(answers))
    h = saved()["games"]["trivia"]["answers"]
    say("question: saved answer", h.get("0", {}).get(kid))
    act("reveal", force=True)
    mash("revealed", m, obs, A.secs)
    for _ in range(19):
        act("next")
        act("reveal", force=True)
    act("next")
    mash("done", m, obs, A.secs)


def case_mashmath():
    """The math race: ten fingers on the keypad."""
    kid, pg, obs, m = two_phones()
    act("game", game="math")
    pg.wait_for_selector("h1:text-is('Math Race')")
    act("next")
    pg.wait_for_selector(".pad", timeout=15000)
    mash("math", m, obs, A.secs)
    got = saved()["games"]["math"]["answers"].get(kid, {"v": [], "t": 0})
    right = sum(v == p["answer"] for v, p in zip(got["v"], host_state()["problems"]))
    say(f"math: masher finished {len(got['v'])} of 15 in {got['t']} s with {right} right: {got['v']}")
    act("reveal", force=True)
    mash("math-done", m, obs, A.secs)


def case_mashauction():
    """The auction's other screens: rules, sold, passed, between prizes, and the results."""
    kid, pg, obs, m = two_phones()
    act("game", game="auction")
    act("prizes", n=60)
    act("rules")
    mash("auction-rules", m, obs, A.secs)
    n = [0]

    def prizes(i):
        if i % 100 == 1:
            a = host_state()["auction"]
            if a["phase"] != "open" and a["next"]:
                n[0] += 1
                act("start", n=a["next"])
                if n[0] % 2:
                    api.post("/api/bid", json={"pid": obs.evaluate("localStorage.getItem('party-pid')"), "prize": a["next"], "amount": 10})
                    act("sell")

    mash("sold-passed-between", m, obs, A.secs, prizes)
    if host_state()["auction"]["phase"] == "open":
        act("cancel")
    act("finish")
    mash("final", m, obs, A.secs)


def case_mashbid():
    """Ten minutes (--mins) on the bidding screen: what does a masher buy by accident?"""
    kid, rival = reset("Kid", "Rival")
    other = join("Other")
    pg, obs = phone(kid), phone(other)
    m = Masher(pg)
    for pid in (kid, rival):
        api.post("/api/host/edit", json={"n": num(pid), "name": saved()["players"][pid]["name"], "money": 700})
    act("game", game="auction")
    act("prizes", n=60)
    act("rules")
    st = {"prize": 0, "start": 0, "rival": False, "cap": 0, "since": time.time(), "broke": [], "rounds": [], "top": 0, "next_rival": 0}

    def bank(pid):
        return api.get(f"/api/state?pid={pid}").json()["bank"]

    def hosts(i):
        if i % 6:
            return
        a, now = host_state()["auction"], time.time()
        if a["phase"] == "open":
            high = a["high"]
            if st["rival"] and high and high["name"] != "Rival" and now >= st["next_rival"]:
                if a["lowest"] <= st["cap"]:
                    api.post("/api/bid", json={"pid": rival, "prize": a["prize"], "amount": a["lowest"]})
                st["next_rival"] = now + R.uniform(2, 4)
            return
        if a["sales"] and a["sales"][-1]["prize"] == st["prize"] and len(st["rounds"]) < st["prize"]:
            s = a["sales"][-1]
            st["rounds"].append((st["rival"], s["name"], s["amount"]))
            if bank(kid) < 10:
                st["broke"].append((round(now - st["since"]), sum(1 for r in st["rounds"] if r[1] == "Kid")))
                api.post("/api/host/edit", json={"n": num(kid), "name": "Kid", "money": 800 - bank(kid)})
                st["since"] = time.time()
            if bank(rival) < 500:
                api.post("/api/host/edit", json={"n": num(rival), "name": "Rival", "money": 800 - bank(rival)})
        if a["next"]:
            st.update(prize=a["next"], rival=a["next"] % 2 == 0, cap=R.choice((40, 100, 200, 400)), next_rival=now + 3)
            act("start", n=a["next"])

    pg.wait_for_function("s && s.game === 'auction'")
    mash("bidding", m, obs, A.mins * 60, hosts)
    bids = [json.loads(b) for _, p, b in m.posts if p == "bid"]
    sales = saved()["auction"]["sales"]
    mine = [s["amount"] for s in sales if s["pid"] == kid]
    for with_rival, label in ((False, "nobody else bidding"), (True, "one rival bidding")):
        paid = [a for r, who, a in st["rounds"] if r == with_rival and who == "Kid"]
        total = sum(1 for r in st["rounds"] if r[0] == with_rival)
        say(f"{label}: the masher bought {len(paid)} of {total} prizes, paying {paid}")
    say(f"the masher spent ${sum(mine):,} on {len(mine)} prizes in {A.mins:.0f} minutes, starting with $800")
    say(f"each time $800 ran out: (seconds, prizes bought) {st['broke']}")
    say(f"bids sent {len(bids)}; largest ${max((b['amount'] for b in bids), default=0):,}; amounts {sorted(Counter(b['amount'] for b in bids).items())}")
    check("mashed bids never leave the balance below zero", bank(kid) >= 0)


# ---------------------------------------------------------------- snowballs

class Barrage:
    """Ten guests throwing as fast as the server allows, from a thread, at whoever `aim(i)` says."""

    def __init__(self, throwers, aim):
        self.stop, self.sent = threading.Event(), Counter()

        def run():
            with httpx.Client(base_url=B, timeout=10) as c:
                while not self.stop.is_set():
                    for i, pid in enumerate(throwers):
                        self.sent[c.post("/api/throw", json={"pid": pid, "n": aim(i)}).status_code] += 1
                    self.stop.wait(.82)

        self.t = threading.Thread(target=run, daemon=True)
        self.t.start()

    def end(self):
        self.stop.set()
        self.t.join()


# every 40 ms: does a splat's picture or words lie over a button, a heading or a line of text?
PHONE_WATCH = """() => { window.__w = {ticks: 0, splat: 0, over: {}, q: 0, qsplat: 0, blocked: 0, names: ''};
  setInterval(function () {
    var w = __w, box = document.querySelector('#splat'), asking = /^(count|ask)/.test(document.body.className);
    w.ticks++; if (asking) w.q++;
    if (!box.textContent) return;
    w.splat++; if (asking) w.qsplat++; w.names = box.textContent;
    var bits = [].map.call(box.children, function (e) { return e.getBoundingClientRect(); });
    [].forEach.call(document.querySelectorAll('#app button, #app h1, #app h2, #app p, #app input'), function (e) {
      var r = e.getBoundingClientRect();
      if (!r.width || r.bottom < 0 || r.top > innerHeight) return;
      if (bits.some(function (b) { return Math.min(r.right, b.right) - Math.max(r.left, b.left) > 4 && Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top) > 4; }))
        w.over[e.tagName + ' ' + e.textContent.trim().slice(0, 30)] = 1;
      if (e.tagName === 'BUTTON') { var t = document.elementFromPoint(r.left + r.width / 2, Math.min(r.top + r.height / 2, innerHeight - 1));
        if (t && t.closest('#splat')) w.blocked++; }
    });
  }, 40); }"""
# the same on the big screen: anything flying or stuck (#air) over words
TV_WATCH = """() => { window.__w = {ticks: 0, air: 0, over: 0, most: 0, q: 0, qair: 0, words: {}};
  setInterval(function () {
    var w = __w, live = [].filter.call(document.querySelectorAll('#air *'), function (e) { return !e.children.length && +getComputedStyle(e).opacity > .2 && e.offsetParent !== null; });
    var asking = false; try { asking = s.phase === 'open'; } catch (e) {}
    w.ticks++; if (asking) w.q++;
    if (!live.length) return;
    w.air++; if (asking) w.qair++;
    var hit = 0, bits = live.map(function (e) { return e.getBoundingClientRect(); });
    [].forEach.call(document.querySelectorAll('#app *'), function (e) {
      var own = [].some.call(e.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); });
      if (!own) return;
      var g = document.createRange(); g.selectNodeContents(e); var r = g.getBoundingClientRect(), a = r.width * r.height, c = 0;
      if (!a) return;
      bits.forEach(function (b) { c += Math.max(0, Math.min(r.right, b.right) - Math.max(r.left, b.left)) * Math.max(0, Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top)); });
      if (c / a > .02) { hit = 1; w.most = Math.max(w.most, Math.min(1, c / a)); w.words[e.textContent.trim().slice(0, 40)] = 1; }
    });
    w.over += hit;
  }, 40); }"""


def crowd():
    ids = reset("Reader", *[f"Thrower{i}" for i in range(1, 11)])
    return ids[0], ids[1:]


def case_snow():
    """Ten at one phone and at the TV, in the lobby and while a game's rules are up."""
    reader, throwers = crowd()
    pg, tv = phone(reader, "iPhone SE"), page("/screen")
    nums = [num(p) for p in (reader, *throwers)]
    for screen in ("lobby", "intro"):
        if screen == "intro":
            act("game", game="trivia")
        pg.wait_for_function("g => s && s.game === g", arg="lobby" if screen == "lobby" else "trivia")
        pause(2)
        for aimed, aim in (("one person", lambda i: nums[0]), ("everyone", lambda i: nums[(i + 2) % 11])):
            pg.evaluate("scrollTo(0, 0)")
            pg.evaluate(PHONE_WATCH)
            tv.evaluate(TV_WATCH)
            barrage = Barrage(throwers, aim)
            pause(6)
            shot(pg, f"snow-{screen}-phone-{aimed.split()[0]}")
            shot(tv, f"snow-{screen}-tv-{aimed.split()[0]}")
            for k in range(5):  # read down the page while the balls fly
                pg.evaluate("y => scrollTo(0, y)", k * 350)
                pause(2.2)
            tapped = True
            if screen == "lobby":
                try:
                    pg.locator("#app button:text-is('Change my bear')").tap(timeout=3000)
                    pg.locator("#mybear .go").tap(timeout=5000)
                except Error as e:
                    tapped = str(e)[:100]
            barrage.end()
            w, t = pg.evaluate("__w"), tv.evaluate("__w")
            label = f"{screen}, ten throwing at {aimed}"
            say(f"{label}: throws {dict(barrage.sent)}; phone splat up {w['splat'] / w['ticks']:.0%} of the time, says {w['names']!r}; over {sorted(w['over'])[:8]}")
            say(f"{label}: TV has something in the air {t['air'] / t['ticks']:.0%} of the time, over words {t['over'] / t['ticks']:.0%} of the time, most {t['most']:.0%} of one line: {sorted(t['words'])[:8]}")
            check(f"{label}: a splat never takes the tap on a button", not w["blocked"], w["blocked"])
            if screen == "lobby":
                check(f"{label}: the reader can still use the buttons", tapped is True, tapped)
            pause(6)


def case_snowopen():
    """Snowballs thrown right as a question opens, six times."""
    reader, throwers = crowd()
    pg, tv = phone(reader, "iPhone SE"), page("/screen")
    n = num(reader)
    total = Counter()
    for turn in range(6):
        act("reset")
        act("game", game="trivia")
        pg.wait_for_function("s && s.game === 'trivia' && s.phase === 'intro'")
        tv.wait_for_function("s && s.game === 'trivia' && s.phase === 'intro'")
        pg.evaluate(PHONE_WATCH)
        tv.evaluate(TV_WATCH)
        barrage = Barrage(throwers, lambda i: n)
        pause(2.5 + turn * .21)  # a different moment in the ball's flight each time
        act("next")
        pause(9)
        barrage.end()
        w, t = pg.evaluate("__w"), tv.evaluate("__w")
        total.update(before=w["splat"] - w["qsplat"], phone=w["qsplat"], tv=t["qair"], asked=w["q"], tvasked=t["q"], tvbefore=t["air"] - t["qair"])
        if turn == 0:
            shot(pg, "snow-at-open-phone")
            shot(tv, "snow-at-open-tv")
        box = pg.evaluate("() => [].map.call(document.querySelectorAll('#app .choice, #app .q h2'), e => { const r = e.getBoundingClientRect(); const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!t && (t === e || e.contains(t)); })")
        check(f"open {turn + 1}: every answer and the question are on top", len(box) == 5 and all(box), box)
    say("samples", dict(total))
    check("control: splats were seen on the phone and the TV before the question", total["before"] and total["tvbefore"], dict(total))
    check("control: the question was watched", total["asked"] and total["tvasked"], dict(total))
    check("no splat on a phone's countdown or question", not total["phone"], dict(total))
    check("nothing flying on the TV once the question is open (samples of 40 ms)", total["tv"] <= 6 * 15, f"{total['tv']} samples, {total['tv'] * .04 / 6:.2f} s an opening")


# ---------------------------------------------------------------- bears

def holds(players):
    worn = [p["bear"] for p in players.values() if p["bear"]]
    return len(worn) == len(set(worn)) and len(worn) == len(players)


def case_bears():
    """Six kids swapping as fast as they can over seven heads, then two phones grabbing the same head."""
    ids = reset(*[f"Sib{i}" for i in range(1, 7)])
    heads = HEADS[:7]
    wrong, seen, lock = [], Counter(), threading.Lock()

    def swap(pid, seed):
        r = random.Random(seed)
        with httpx.Client(base_url=B, timeout=10) as c:
            for _ in range(250):
                code = c.post("/api/bear", json={"pid": pid, "bear": r.choice(heads)}).status_code
                players = saved()["players"]
                with lock:
                    seen[code] += 1
                    if not holds(players):
                        wrong.append({p["name"]: p["bear"] for p in players.values()})

    threads = [threading.Thread(target=swap, args=(p, i)) for i, p in enumerate(ids)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    say(f"1500 swaps at once: {dict(seen)}")
    check("one bear each after every swap, nobody left without", not wrong and seen[200] and seen[409], wrong[:2])
    a, b = phone(ids[0]), phone(ids[1])
    for pg in (a, b):
        pg.click("text=Change my bear")
        pg.wait_for_selector(".head")
    fails, shown = [], []
    for turn in range(25):
        worn = {p["bear"] for p in saved()["players"].values()}
        free = R.choice([h for h in HEADS if h not in worn])
        at = int(time.time() * 1000) + 900
        for pg in (a, b):
            pg.evaluate("([at, id]) => setTimeout(function () { var t = tiles[id]; if (t) t.b.click(); }, at - Date.now())", [at, free])
        pause(1.7)
        players = saved()["players"]
        if not holds(players):
            fails.append(turn)
        for pid, pg in zip(ids, (a, b)):
            if not until(lambda: pg.evaluate("plain(s.me.bear)") == saved()["players"][pid]["bear"] and pg.locator(".head.me").count() == 1, 4):
                shown.append((turn, pg.evaluate("s.me.bear"), players[pid]["bear"]))
    check("25 races for one bear between two phones: one bear each every time", not fails, fails)
    check("and each phone shows the bear it really has", not shown, shown[:3])
    for _ in range(30):  # one child tapping without stopping
        a.locator(".head:not([disabled])").nth(R.randrange(20)).tap()
        pause(R.uniform(.02, .12))
    check("after tapping without stopping the phone and the server agree", until(lambda: a.evaluate("plain(s.me.bear)") == saved()["players"][ids[0]]["bear"] and a.locator(".head.me").count() == 1, 6))
    check("one bear each at the end", holds(saved()["players"]))


# ---------------------------------------------------------------- names

ZALGO = "".join(c + "\u030d\u0316\u0353\u033f" for c in "Zalg")
NAMES = {"rude": "Dumbass Butthead", "emoji": "\U0001F4A9\U0001F4A9\U0001F384\U0001F385\U0001F92E", "wide": "W" * 20,
         "rtl": "\u05d3\u05e0\u05d9\u05d0\u05dc \u05db\u05d4\u05df", "override": "\u202eammE", "zalgo": ZALGO, "zerowidth": "\u200b\u200b\u200b",
         "html": "<img src=x onerror=1>", "host": "Host", "everyone": "Everyone", "sold": "Sold", "newline": "New\nLine\tTab"}
# anything sticking out sideways, and markup that a name turned into
LAYOUT = """() => ({wide: document.documentElement.scrollWidth - innerWidth, made: document.querySelectorAll('img[src=x]').length,
  out: [].filter.call(document.querySelectorAll('body *'), e => { if (!e.offsetParent || e.closest('#air,canvas,#stage')) return false; const r = e.getBoundingClientRect();
    return r.width && (r.right > innerWidth + 2 || r.left < -2); }).map(e => e.tagName + '.' + e.className).slice(0, 5)})"""


def look(pg, name, full=False):
    pause(1.3)
    shot(pg, name, full)
    v = pg.evaluate(LAYOUT)
    check(f"{name}: plain text, nothing off the side", not v["made"] and v["wide"] <= 1 and not v["out"], v)


def case_names():
    """Every kind of silly name on the phone, the host page, the players page and the big screen."""
    act("empty")
    ids, refused = {}, {}
    for kind, name in NAMES.items():
        r = api.post("/api/join", json={"name": name})
        if r.status_code == 200 and "pid" in r.json():
            ids[kind] = r.json()["pid"]
        else:
            refused[kind] = r.json()
    say("refused:", refused)
    say("saved as:", {k: ascii(saved()["players"][p]["name"]) for k, p in ids.items()})
    for i, p in enumerate(ids.values()):
        api.post("/api/bear", json={"pid": p, "bear": HEADS[i]})
    say("no word filter: a rude name joins" if "rude" in ids else "a rude name was refused")
    check("only newlines and tabs: told to type a name", api.post("/api/join", json={"name": "\n\t "}).status_code == 422)
    check("a zero-width name is not an invisible player", "zerowidth" not in ids, "joined with a name nobody can see")
    taken = phone(device="iPhone SE")  # the message that quotes a taken name back
    taken.fill("#app input", NAMES["wide"])
    taken.locator("#app button.go").click()
    pause(1.5)
    look(taken, "names-wide-taken")
    taken.context.close()
    tv, run, players = page("/screen"), page("/host", 390, 844), page("/admin", 390, 844)
    viewer = join("Viewer")
    me = phone(viewer, "iPhone SE")
    look(tv, "names-all-tv-lobby")
    look(run, "names-all-host-lobby", True)
    look(players, "names-all-players", True)
    look(me, "names-all-phone-lobby", True)
    act("game", game="auction")
    act("prizes", n=20)
    act("rules")
    prize = 0
    for kind, pid in ids.items():
        prize += 1
        api.post("/api/host/edit", json={"n": num(pid), "name": saved()["players"][pid]["name"], "money": 500})
        act("start", n=prize)
        assert api.post("/api/bid", json={"pid": pid, "prize": prize, "amount": 10 + 0}).status_code == 200
        if kind == "override":
            look(tv, f"names-{kind}-tv-bidding")
            look(me, f"names-{kind}-phone-bidding")
            own = phone(pid, "iPhone SE")
            look(own, f"names-{kind}-phone-own")
            own.context.close()
            act("sell")
        else:
            look(tv, f"names-{kind}-tv-bidding")
            look(me, f"names-{kind}-phone-bidding")
            act("sell")
        look(tv, f"names-{kind}-tv-sold")
        look(run, f"names-{kind}-host-sold")
    act("finish")
    look(tv, "names-all-tv-final")
    look(run, "names-all-host-final", True)
    for kind, pid in ids.items():
        own = phone(pid, "iPhone SE")
        look(own, f"names-{kind}-phone-final")
        own.context.close()
    # rename and remove from the Run page, counting taps
    act("reset")
    for kind in ("zerowidth", "zalgo", "wide"):
        if kind not in ids:
            continue
        n = num(ids[kind])
        players.goto(B + "/admin")
        rows = players.locator("#players .row")
        rows.first.wait_for()
        name = saved()["players"][ids[kind]]["name"]
        row = next(rows.nth(i) for i in range(rows.count()) if rows.nth(i).locator(".who").evaluate("(e, n) => e.firstChild.textContent === n", name))
        row.locator("button:text-is('Edit')").tap() if players.evaluate("'ontouchstart' in window") else row.locator("button:text-is('Edit')").click()  # 1
        players.locator("#edit input").first.fill("Renamed " + kind)
        players.locator("#edit button:text-is('Save')").click()  # 2
        check(f"{kind}: a host renames it with two taps on the Players page", until(lambda: saved()["players"][ids[kind]]["name"] == "Renamed " + kind, 6))
        pause(1.5)
        row = next(rows.nth(i) for i in range(rows.count()) if "Renamed " + kind in rows.nth(i).inner_text())
        row.locator("button:text-is('Edit')").click()  # 1
        kick = players.locator("#edit button").last
        kick.click()  # 2
        pause(.7)
        kick.click()  # 3
        check(f"{kind}: a host removes it with three taps on the Players page (Edit, Remove, confirm)", until(lambda: ids[kind] not in saved()["players"], 6))


def case_twins():
    """Names that look the same."""
    act("empty")
    first = join("Emma")
    for label, name in (("trailing space", "Emma "), ("capitals", "EMMA"), ("two spaces", " Emma")):
        r = api.post("/api/join", json={"name": name}).json()
        check(f"{label}: no second Emma", "pid" not in r, r)
    ids = {"real": first}
    for label, name in (("r and n", "Ernma"), ("Cyrillic E", "\u0415mma"), ("zero-width inside", "Em\u200bma"), ("full-width space", "Emma\u3164")):
        r = api.post("/api/join", json={"name": name}).json()
        if "pid" in r:
            ids[label] = r["pid"]
            api.post("/api/bear", json={"pid": r["pid"], "bear": HEADS[len(ids)]})
        say(f"{label}: {ascii(name)} ->", "a second seat" if "pid" in r else r)
    if "Cyrillic E" in ids:
        say("a Cyrillic E still makes a second Emma that looks the same (left alone on purpose)")
    same_to_the_eye = [k for k in ids if k in ("zero-width inside", "full-width space")]
    check("a name with something invisible in it makes no second Emma", not same_to_the_eye, same_to_the_eye)
    tv, run, players = page("/screen"), page("/host", 390, 844), page("/admin", 390, 844)
    look(players, "twins-players", True)
    look(tv, "twins-tv-lobby")
    act("game", game="auction")
    act("prizes", n=5)
    act("rules")
    act("start", n=1)
    fake = ids.get("zero-width inside", first)
    api.post("/api/bid", json={"pid": fake, "prize": 1, "amount": 10})
    look(tv, "twins-tv-bidding")
    look(run, "twins-host-bidding")
    act("sell")
    look(run, "twins-host-sold", True)


# ---------------------------------------------------------------- join, leave, join again

def case_rejoin():
    """Fifty times: a host removes the guest and they join again, or they just join again on a forgetful phone."""
    act("empty")
    tv = page("/screen")
    pid = join("Yoyo")
    for i in range(50):
        if i % 2:
            act("kick", n=next(p["n"] for p in saved()["players"].values()))
        r = api.post("/api/join", json={"name": "Yoyo", "me": True})
        if r.status_code == 200:
            pid = r.json()["pid"]
        else:  # their old page still counts as there
            assert r.status_code == 409, r.text
    st = saved()
    check("after 50 rounds: one seat, nothing left in the removed pile", len(st["players"]) == 1 and not st["removed"], (len(st["players"]), len(st["removed"])))
    check("and $100", api.get(f"/api/state?pid={pid}").json()["bank"] == 100)
    pause(2)
    seen = tv.inner_text("#app")
    shot(tv, "rejoin-tv")
    check("the TV shows the name once", seen.count("Yoyo") <= 2 and tv.locator("#app [data-n]").count() == 1, (seen.count("Yoyo"), tv.locator("#app [data-n]").count()))


# ---------------------------------------------------------------- one seat, two screens

def together(pages, code, args):
    at = int(time.time() * 1000) + 700
    for pg, arg in zip(pages, args):
        pg.evaluate("([at, a]) => setTimeout(function () { " + code + " }, at - Date.now())", [at, arg])
    pause(1.0)


def locked_choice(pg):
    return pg.evaluate("() => { const c = [...document.querySelectorAll('#app .choice')], i = c.findIndex(e => e.classList.contains('mine')); return document.querySelector('#app h2') && document.querySelector('#app h2').textContent === 'Locked in' ? i : null; }")


def case_seat():
    """One seat in two tabs, and on two phones."""
    act("empty")  # the link opened twice (the code scanned again) before joining
    one = phone()
    two = phone(ctx=one.context)
    for pg in (two, one):
        pg.wait_for_selector("#app input")
    one.fill("#app input", "Kid")
    one.click("#app button.go")
    pick_if_asked(one)
    pause(3)
    check("tab opened before joining: it catches on that the phone has a seat", two.locator("#app input").count() == 0, "still asks to join")
    shot(two, "seat-tabs-second-still-join")
    if two.locator("#app input").count():
        two.fill("#app input", "Kid")
        two.click("#app button.go")
        pause(1.5)
        say("the same name typed in that tab says:", repr(two.inner_text("#app .err") if two.locator("#app .err").count() else two.inner_text("#app")[:120]))
        two.fill("#app input", "Kiddo") if two.locator("#app input").count() else None
        two.click("#app button.go") if two.locator("#app input").count() else None
        pause(2)
        names = [p["name"] for p in saved()["players"].values()]
        check("a different name typed there makes no second seat for one phone", len(names) == 1, names)
        one.reload()
        pause(2)
        say("then the first tab, reloaded, is:", one.inner_text("#who"))
    one.context.close()
    for kind in ("two tabs", "two phones"):
        (kid,) = reset("Kid")
        rival = join("Rival")
        a = phone(kid)
        if kind == "two tabs":
            b = phone(ctx=a.context)
        else:  # the first phone is asleep long enough to count as gone, and the guest types their name on another one
            a.wait_for_selector("#who:has-text('Kid')")
            a.context.set_offline(True)
            time.sleep(26)
            b = phone(device="iPhone 13")
            b.fill("#app input", "Kid")
            b.click("#app button.go")
            b.click("text=Yes, that's me")
            b.wait_for_selector("#who:has-text('Kid')")
            a.context.set_offline(False)
            spare = b.evaluate("localStorage.getItem('party-pid')")
            check("two phones: the second one has its own ID for the same seat", spare != kid and saved()["spare"].get(spare) == kid, (spare == kid, saved()["spare"]))
            check("two phones: one seat, and both say another phone is playing", len(saved()["players"]) == 2 and until(lambda: a.is_visible("#shared") and b.is_visible("#shared"), 6))
        act("game", game="trivia")
        act("next")
        for pg in (a, b):
            pg.wait_for_selector("#app .choice", timeout=20000)
        together((a, b), "document.querySelectorAll('#app .choice')[a].click();", (1, 2))
        pause(3)
        got = saved()["games"]["trivia"]["answers"]["0"]
        has, shows = got[kid]["c"], [locked_choice(a), locked_choice(b)]
        say(f"{kind}, different answers tapped at the same moment: server has {has}, screens say Locked in on {shows}")
        shot(a, f"seat-{kind.split()[1]}-answer-first")
        shot(b, f"seat-{kind.split()[1]}-answer-second")
        check(f"{kind}: one answer saved", list(got) == [kid])
        check(f"{kind}: both screens show the saved answer as locked", shows == [has, has], f"server {has}, screens {shows}")
        b.reload()
        check(f"{kind}: after a reload the second one shows the saved answer", until(lambda: locked_choice(b) == has, 6))
        act("reveal", force=True)

        act("game", game="math")
        for pg in (a, b):
            pg.wait_for_selector("h1:text-is('Math Race')")
        act("next")
        for pg in (a, b):
            pg.wait_for_selector(".pad", timeout=20000)
        probs = [p["answer"] for p in host_state()["problems"]]

        def enter(pg, value):
            for c in str(value):
                pg.keyboard.press(c)
            pg.keyboard.press("Enter")

        enter(a, probs[0])
        enter(a, probs[1])
        check(f"{kind}: the other screen moves on to problem 3", until(lambda: b.evaluate("sheet.v.length") == 2 and "3 of 15" in b.inner_text("#app"), 6))
        for c in str(probs[2]):  # typed on the second, not yet sent
            b.keyboard.press(c)
        enter(a, probs[2])
        pause(2)
        left = b.evaluate("document.getElementById('typed').textContent")
        which = b.inner_text("#app").split("\n")[0]
        check(f"{kind}: digits typed for one problem don't stay on the next one", not left, f"'{left}' (typed for problem 3) is still in the box on {which}")
        if left:
            b.keyboard.press("Enter")
            pause(1.5)
        got = saved()["games"]["math"]["answers"][kid]["v"]
        say(f"{kind}: math saved {got}, right answers are {probs[:len(got)]}")
        check(f"{kind}: first answers kept in order", got[:3] == probs[:3], got)
        act("reveal", force=True)

        act("game", game="auction")
        act("prizes", n=5)
        act("rules")
        act("start", n=1)
        for pg in (a, b):
            pg.wait_for_selector("#foot button.bid:not([disabled])")
        pause(.6)
        together((a, b), "bid(1, a);", (10, 50))
        pause(2)
        bids = saved()["auction"]["bids"]
        say(f"{kind}: $10 and $50 tapped at the same moment: saved {[x['amount'] for x in bids]}")
        check(f"{kind}: one bid from one seat", len(bids) == 1, bids)
        check(f"{kind}: both screens say You're winning at that price", until(lambda: all(pg.inner_text("#hi .amt") == f"${bids[0]['amount']}" and "winning" in pg.inner_text("#hi h1").lower() for pg in (a, b)), 5))
        act("sell")
        check(f"{kind}: paid once", len(saved()["auction"]["sales"]) == 1)
        for pg in {a.context, b.context}:
            pg.close()


# ---------------------------------------------------------------- the phone itself

def fits(pg):
    return pg.evaluate("() => [...document.querySelectorAll('#app .choice, #foot button, .pad button')].filter(e => { const r = e.getBoundingClientRect(); return r.bottom > innerHeight + 1 || r.right > innerWidth + 1; }).length")


def case_handling():
    """Pinch, turn, reload, Back and freeze."""
    (kid,) = reset("Kid")
    pg = phone(kid)
    cdp = pg.context.new_cdp_session(pg)

    def pinch(factor):
        cdp.send("Input.synthesizePinchGesture", {"x": 190, "y": 400, "scaleFactor": factor, "gestureSourceType": "touch"})
        return pg.evaluate("visualViewport.scale")

    def turn(wide):
        pg.set_viewport_size({"width": 727, "height": 393} if wide else {"width": 393, "height": 727})
        pause(.6)

    def question(q=True):
        act("reset")
        act("game", game="trivia")
        pg.wait_for_function("s && s.phase === 'intro'")
        act("next")
        pg.wait_for_selector("#app .choice", timeout=20000)

    plain = cr.new_context(**P.devices["Pixel 5"]).new_page()
    plain.set_content("<meta name=viewport content='width=device-width, initial-scale=1'><p>control</p>")
    plain.context.new_cdp_session(plain).send("Input.synthesizePinchGesture", {"x": 190, "y": 400, "scaleFactor": 3, "gestureSourceType": "touch"})
    say(f"control, a plain page: pinch zooms to {plain.evaluate('visualViewport.scale'):.1f}x (1.0 means this browser cannot show pinch at all)")
    plain.context.close()
    question()
    big = pinch(3)
    shot(pg, "handling-pinched")
    say(f"pinch out on a question: the page zooms to {big:.1f}x")
    small = pinch(.2)
    check("pinching back returns to normal size", small <= 1.05, small)
    say("zoomed in, a second pinch needed to see all answers" if big > 1.2 else "the page does not zoom")
    for wide in (True, False, True):
        turn(wide)
        shot(pg, f"handling-turn-question-{'side' if wide else 'up'}")
        check(f"turned {'on its side' if wide else 'upright'} mid-question: the question stays", pg.locator("#app .choice").count() == 4)
        say(f"{'side' if wide else 'up'}: {fits(pg)} answers below or beside the screen")
    pg.locator("#app .choice").nth(3).scroll_into_view_if_needed()
    pg.locator("#app .choice").nth(1).tap()
    check("an answer tapped on its side lands", until(lambda: kid in saved()["games"]["trivia"]["answers"].get("0", {})))
    turn(False)

    question()
    pg.route("**/api/answer", lambda r: r.abort())
    pg.locator("#app .choice").nth(2).tap()
    pause(.3)
    pg.unroute_all(behavior="ignoreErrors")
    pg.reload()
    check("reload before the answer got out: the question is back, not 'Locked in'", until(lambda: pg.locator("#app .choice:not([disabled])").count() == 4, 8) and kid not in saved()["games"]["trivia"]["answers"].get("0", {}))
    pg.locator("#app .choice").nth(2).tap()
    check("and it can be answered again", until(lambda: saved()["games"]["trivia"]["answers"].get("0", {}).get(kid, {}).get("c") == 2))
    pg.reload()
    check("reload after: still locked in on the same one", until(lambda: locked_choice(pg) == 2, 8))

    question()
    pg.mouse.click(5, 100)  # any tap arms the guard against one Back
    pg.go_back()
    pause(1)
    check("one Back mid-question stays in the game", pg.url.rstrip("/") == B and pg.locator("#app .choice").count() == 4, pg.url)
    pg.go_back()
    pause(.5)
    say("a second Back right after, without a tap: the phone is on", pg.url)
    pg.goto(B)
    check("opening the page again: same seat, same question", until(lambda: pg.locator("#app .choice").count() == 4 and pg.inner_text("#who") == "Kid", 8))

    cdp = pg.context.new_cdp_session(pg)
    cdp.send("Page.enable")
    cdp.send("Page.setWebLifecycleState", {"state": "frozen"})
    act("reveal", force=True)
    act("next")
    act("reveal", force=True)
    act("next")
    time.sleep(6)
    cdp.send("Page.setWebLifecycleState", {"state": "active"})
    t = time.time()
    check("frozen through two questions, then woken: the right one shows", until(lambda: where(pg) == truth() and pg.locator("#app .choice").count() == 4, 15), f"{where(pg)} vs {truth()}")
    say(f"caught up {time.time() - t:.1f} s after waking")
    act("reveal", force=True)

    act("game", game="math")
    pg.wait_for_selector("h1:text-is('Math Race')")
    act("next")
    pg.wait_for_selector(".pad", timeout=20000)
    pg.keyboard.press("4")
    pg.keyboard.press("2")
    turn(True)
    shot(pg, "handling-turn-math-side")
    check("turned mid-problem: what was typed is still there", pg.inner_text("#typed") == "42")
    say(f"math on its side: {fits(pg)} keys off the screen")
    pg.reload()
    pg.wait_for_selector(".pad")
    say("math reload with 42 typed and not sent: the box shows", repr(pg.inner_text("#typed")))
    turn(False)
    act("reveal", force=True)

    act("game", game="auction")
    act("prizes", n=3)
    act("rules")
    act("start", n=1)
    pg.wait_for_selector("#foot button.other:not([disabled])")
    pause(.6)
    pg.locator("#foot button.other").tap()
    pg.locator("#foot .pad button:text-is('2')").tap()
    pg.locator("#foot .pad button:text-is('5')").tap()
    pause(.7)
    turn(True)
    shot(pg, "handling-turn-bid-side")
    check("turned while typing a bid: the amount and the Bid button stay", pg.inner_text("#foot .box") == "$25" and pg.locator("#foot button.bid").is_visible(), pg.inner_text("#foot"))
    check("and the Bid button is on the screen", pg.evaluate("document.querySelector('#foot button.bid').getBoundingClientRect().bottom <= innerHeight + 1"))
    say(f"bid pad on its side: {fits(pg)} buttons off the screen")
    pg.reload()
    check("pull to refresh mid-bid: back on the bidding, nothing bid", until(lambda: pg.locator("#foot button.bid").count() == 1, 8) and not saved()["auction"]["bids"])


CASES = {n[5:]: f for n, f in list(globals().items()) if n.startswith("case_")}
srv = serve()
try:
    HEADS = [h[0] for g in api.get("/api/bears").json() for h in g[1]]
    with sync_playwright() as P:
        cr = P.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        idle = cr.new_page()
        for name in A.cases or list(CASES):
            print(f"-- {name}", flush=True)
            try:
                CASES[name]()
            except Exception as e:  # one stuck case is a failure; the others still run
                check(f"{name}: ran to the end", False, repr(e).splitlines()[0][:300])
                print(str(e)[:2000])
            for c in cr.contexts[:]:
                if idle.context != c:
                    c.close()
        check("no script errors on any page", not errors, str(errors[:3]))
finally:
    srv.kill()
print("FAILED: " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
