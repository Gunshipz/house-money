"""The big screen in every state, at three sizes, against a throwaway local server (about 5 minutes):
the games with 40 guests, then snowballs, the golden bear and the champion with 11, then the auction with 11.

    python e2e/screens.py                  everything
    python e2e/screens.py math movies      only these parts (the case_ functions); each sets up what it needs

Movie clips are faked (YouTube is never loaded). Pictures land in e2e/out/screens/; look at them.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "screens"
sys.path.insert(0, str(ROOT))
from app.content import ADDRESS  # noqa: E402
OUT.mkdir(parents=True, exist_ok=True)
PORT, KEY = 8831, "1225"
B = f"http://127.0.0.1:{PORT}"
SITE = ADDRESS.split("://")[1]
LENGTH = "Plan on about 85 minutes: three rounds of games, then the auction."
SIZES = [(1366, 768), (1024, 768), (1920, 1080)]
LONG = ["Aunt Bernadette-Rose", "Christopher Reginald", "Maximiliankowalczyks"]
NAMES = LONG + ("Grandma Dorothy,Grandpa Walt,Oscar,Nadia,Tessa,Lena,Remy,Winston,Uncle Christopher,Aunt Henrietta,Emma,Noah,Olivia,Liam,Ava,"
                "Mason,Sophie,Lucas,Mia,Ethan,Lily,Jack,Hazel,Owen,Ruby,Henry,Nora,Caleb,Claire,Wyatt,Ivy,Hudson,June,Parker,Tess,Miles,Paige").split(",")[:37]

# a stand-in for YouTube: "plays" from the asked second, shows nothing
YT = """window.YT = {Player: function (id, o) { var at = 0, since = 0, on = false, p = this;
  function now() { return on ? at + (Date.now() - since) / 1000 : at; }
  p.loadVideoById = function (v) { at = v.startSeconds; since = Date.now(); on = !window.noplay; };
  p.getCurrentTime = now; p.getPlayerState = function () { return on ? 1 : 2; };
  p.pauseVideo = function () { at = now(); on = false; }; p.playVideo = function () { since = Date.now(); on = true; };
  p.seekTo = function (t) { at = t; since = Date.now(); };
  p.mute = p.unMute = p.setVolume = p.unloadModule = function () {};
  setTimeout(o.events.onReady, 50); }}; window.onYouTubeIframeAPIReady();"""

# notes every sound asked for, and whether a clip was showing at the time
SPY = """Element.prototype.requestFullscreen = null; window.__played = []; addEventListener("load", function () { if (!window.sound) return; var real = sound.play;
  sound.play = function (n) { __played.push([n, !document.getElementById("stage").className]); return real(n); }; });"""

CHECK = """() => { var bad = [], app = document.getElementById("app"), bar = document.querySelector(".bar"), W = innerWidth, H = innerHeight;
  function seen(e) { for (; e && e.nodeType === 1; e = e.parentNode) { var c = getComputedStyle(e); if (c.display === "none" || c.visibility === "hidden" || +c.opacity < 0.05) return false; } return true; }
  var br = seen(bar) ? bar.getBoundingClientRect() : null, texts = [];
  function cut(a, b) { return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2; }
  app.querySelectorAll(".card, .house, .choice, .mini, canvas, .row").forEach(function (e) {
    var r = e.getBoundingClientRect(); if (!r.width || !seen(e)) return;
    var who = e.className + " '" + e.textContent.slice(0, 20) + "'";
    if (r.left < -1 || r.top < -1 || r.right > W + 1 || r.bottom > H + 1) bad.push("off screen " + who);
    if (br && cut(r, br)) bad.push("over the bar " + who); });
  [app, bar].forEach(function (root) { var w = document.createTreeWalker(root, 4), n;
    while ((n = w.nextNode())) { var p = n.parentNode; if (!n.textContent.trim() || !seen(p)) continue;
      var g = document.createRange(); g.selectNodeContents(n);
      [].forEach.call(g.getClientRects(), function (r) {
        // the line box is taller than the letters; trim it so tight two-line names don't count as touching
        var t = { left: r.left, right: r.right, top: r.top + r.height * 0.18, bottom: r.bottom - r.height * 0.18, el: p, s: n.textContent.slice(0, 24) };
        if (t.left < -1 || t.right > W + 1 || r.top < -2 || r.bottom > H + 2) bad.push("text off screen '" + t.s + "'");
        if (root === app && br && cut(t, br)) bad.push("text over the bar '" + t.s + "'");
        // a roof or card drawn over a word: whatever is on top at its middle must belong to the same house or card
        var top = document.elementFromPoint((t.left + t.right) / 2, (t.top + t.bottom) / 2), own = p.closest(".house, .mini, .card, .choice, .row") || p;
        if (top && !own.contains(top) && !top.contains(p)) bad.push("covered '" + t.s + "' by " + (top.getAttribute("class") || top.tagName));
        texts.push(t); }); } });
  texts.forEach(function (a, i) { texts.slice(i + 1).forEach(function (b) { if (a.el !== b.el && cut(a, b)) bad.push("text overlap '" + a.s + "' / '" + b.s + "'"); }); });
  document.querySelectorAll("#app .fit").forEach(function (e) { if (!seen(e)) return; var r = e.getBoundingClientRect(), q = e.parentNode.getBoundingClientRect();
    if (r.width > q.width + 1 || r.left < q.left - 1 || r.right > q.right + 1) bad.push("wider than its box '" + e.textContent + "'"); });
  var h = app.querySelector(".q h2");
  if (h) { var px = parseFloat(getComputedStyle(h).fontSize) * h.getBoundingClientRect().width / h.offsetWidth;
    if (px < 0.05 * H) bad.push("question text " + px.toFixed(1) + " px of " + H);
    if (h.parentNode.scrollHeight > h.parentNode.clientHeight + 1) bad.push("question does not fit"); }
  return bad.slice(0, 8); }"""

# how long after the reveal is drawn each part has finished arriving, from the animations themselves
TIME = """function () { window.__t = null; var i = setInterval(function () { var r = document.querySelector("#app .choice.right"), p = document.querySelector("#app .pod.first");
  if (!r || !p) return; clearInterval(i);
  function end(e) { return Math.max.apply(null, e.getAnimations().map(function (a) { return a.effect.getComputedTiming().endTime; })); }
  window.__t = { lit: end(r), up: end(p) }; }, 20); }"""

code = f"import app.main as m, uvicorn; m.auto_reveal = lambda: None; m.LEAD = 4; m.AWAY = 900; m.LIMIT['trivia'] = 20; m.LIMIT['math'] = 40; c = m.CONTENT['movies'][10]; c['choices'] = c['choices'][:4] + ['Barnaby, the Extraordinarily Long-Eared Donkey', 'Another rather long made-up answer']; uvicorn.run(m.app, port={PORT}, log_level='warning', timeout_keep_alive=60)"
srv = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": tempfile.mkdtemp()},
                       creationflags=0x08000000 if os.name == "nt" else 0)
api = httpx.Client(base_url=B, headers={"X-Key": KEY})
bad, errors, pids = [], [], {}


def check(what, ok, detail=""):
    print("  ok  " if ok else "FAIL  ", what, "" if ok else detail, flush=True)
    if not ok:
        bad.append(what)


def post(path, **body):
    r = api.post(path, json=body)
    assert r.status_code == 200, f"{path} {r.text}"
    return r.json()


def act(action, **kw):
    post("/api/host/act", action=action, **kw)


def host():
    return api.get("/api/host").json()


def join(name):
    pids[name] = post("/api/join", name=name, me=True)["pid"]
    if len(pids) % 5 and len(pids) <= 40:  # every fifth guest never chooses a bear
        heads = [b for _, group in api.get("/api/bears").json() for b, _ in group]
        for head in heads[len(pids):] + heads[:len(pids)]:  # a head is one person's: two joining at once may want the same
            if api.post("/api/bear", json={"pid": pids[name], "bear": head}).status_code == 200:
                break


def answer(name, q, choice, t):
    post("/api/answer", pid=pids[name], game="trivia", q=q, choice=choice, t=t)


def look(name, sizes=SIZES):
    """Check the layout and take a picture at each size."""
    for w, h in sizes:
        if tv.viewport_size != {"width": w, "height": h}:
            tv.set_viewport_size({"width": w, "height": h})
            tv.wait_for_timeout(250)
        found = tv.evaluate(CHECK) + tv.evaluate("(document.body.innerText.match(/\\b(false|undefined|null|NaN)\\b/g) || [])")  # code showing through
        check(f"{name} {w}x{h}", not found, found)
        tv.screenshot(path=str(OUT / f"{name}-{w}.png"))
    tv.set_viewport_size({"width": 1366, "height": 768})
    tv.wait_for_timeout(300)


def played(name):
    return tv.evaluate("n => __played.filter(function (p) { return p[0] === n; }).length", name)


# every seat marks itself, so a later look can tell a moved node from a rebuilt one
MARK = """() => document.querySelectorAll('#app .house').forEach(function (e) { e.__old = e.style.transform; })"""
MOVED = """() => { var old = [].filter.call(document.querySelectorAll('#app .house'), function (e) { return e.__old; }),
  changed = old.filter(function (e) { return e.__old !== e.style.transform; });
  return [old.length, changed.length, changed.filter(function (e) {
    return e.getAnimations().some(function (a) { return a.transitionProperty === 'transform'; }); }).length]; }"""
# the smallest name on a seat, in real pixels: font size times the scale the seat is drawn at
SMALLEST = """() => Math.min.apply(null, [].map.call(document.querySelectorAll('#app .house .fit'), function (e) {
  return parseFloat(getComputedStyle(e).fontSize) * e.getBoundingClientRect().width / e.offsetWidth; }))"""


def seats():
    return tv.locator("#app .house.on").count()


def join_and_watch(name, before):
    """One more guest: every seat already there must glide, not jump or be rebuilt."""
    tv.wait_for_timeout(900)
    tv.evaluate(MARK)
    join(name)
    tv.wait_for_function("n => document.querySelectorAll('#app .house.on').length === n", arg=before + 1)
    kept, changed, gliding = tv.evaluate(MOVED)
    check(f"{before} to {before + 1}: the same seats, and those that move glide", kept == before and changed > 0 and gliding == changed, (kept, changed, gliding))
    tv.wait_for_timeout(2000)


def start():
    if tv.locator("#code").is_visible():
        tv.fill("#code", KEY)
    tv.click("#begin")
    tv.wait_for_selector("#start", state="hidden")
    tv.wait_for_timeout(1500)


def ask_next():
    act("next")
    tv.wait_for_selector("#app .choice:not(.right):not(.dim)", timeout=12000)
    tv.wait_for_timeout(600)
    h = host()
    return h["q"], h["question"]["answer"]


def reveal_wait(ms=3600):
    act("reveal", force=True)
    tv.wait_for_selector("#app .choice.right")
    tv.wait_for_timeout(ms)


# the smallest writing on the screen, in real pixels
TINY = """([only, skip]) => { var w = document.createTreeWalker(document.getElementById("app"), 4), n, least = 999;
  while ((n = w.nextNode())) { var p = n.parentNode; if (!n.textContent.trim() || !p.getClientRects().length) continue;
    if ((only && !p.closest(only)) || (skip && p.closest(skip))) continue;
    var box = p.closest(".view") || p, k = document.getElementById("world").getBoundingClientRect().width / document.getElementById("world").offsetWidth;
    least = Math.min(least, parseFloat(getComputedStyle(p).fontSize) * k); }
  return least; }"""
FITS = """() => { var c = document.querySelector("#app .arules, #app .card.big"); var v = c.getBoundingClientRect();
  return [].every.call(c.querySelectorAll("p, h1"), function (p) { var r = p.getBoundingClientRect(); return r.top >= v.top - 1 && r.bottom <= v.bottom + 1 && r.left >= v.left - 1 && r.right <= v.right + 1; }); }"""
ELEVEN = LONG + "Grandma Dorothy,Grandpa Walt,Oscar,Nadia,Tessa,Lena,Remy,Winston".split(",")


def readable(name, px=26, only=None, skip=None):
    """Across a room: nothing under px on the smallest screen."""
    tv.set_viewport_size({"width": 1024, "height": 768})
    tv.wait_for_timeout(300)
    least = tv.evaluate(TINY, [only, skip])   # 999: nothing matched, which is a fault too
    check(f"{name}: nothing under {px} px at 1024x768", px - .1 <= least < 999, least)
    tv.set_viewport_size({"width": 1366, "height": 768})


def says(text):
    return text.lower() in " ".join(tv.inner_text("body").lower().split())   # fitted words may be on two lines


def bid(name, prize, amount):
    post("/api/bid", pid=pids[name], prize=prize, amount=amount)


def crowd():
    """The 40 guests, for a part run without the lobby one before it."""
    if not pids:
        for n in NAMES:
            join(n)


def eleven():
    act("empty"); pids.clear()
    for n in ELEVEN:
        join(n)
    tv.wait_for_selector("#app .sign >> text=11 seated")


def bidders():
    eleven()
    for i, h in enumerate(host()["players"]):
        post("/api/host/edit", n=h["n"], name=h["name"], money=1150 - i * 97)


def sold_one():
    """The auction with prize 1 sold, for a part run without the ones before it."""
    if host()["game"] != "auction":
        bidders()
        act("game", game="auction"); act("prizes", n=22); act("rules"); act("start", n=1)
        bid("Maximiliankowalczyks", 1, 180); act("sell")
        tv.wait_for_selector("#app .bal >> nth=10", timeout=12000)


# the real reply with parts of it made up
fake, hung, base = {}, [], {}


def fake_base():
    if not base:
        base.update(api.get("/api/tv").json())


def faked(route):
    mode = fake.get("mode")
    if mode == "fail":
        return route.abort()
    if mode == "hang":
        return hung.append(route)   # no answer until the test lets go
    reply(route)


def reply(route):
    now = time.time()
    a = {**base["auction"], **fake}
    a["closes_at"] = now + a.pop("left", 0)
    end = {"ranking": fake.get("ranking", []), "champion": fake.get("champion")}
    route.fulfill(json={**base, **end, "now": now, "game": fake.get("game", "auction"), "board": fake.get("board", base["board"]), "auction": a})


def case_auction():
    bidders()
    act("game", game="auction")
    tv.wait_for_selector("#app .bal >> nth=10")
    check("setup shows every balance", tv.locator("#app .bal").count() == 11 and says("$1,250") and says("Auction rules next"))
    look("40-auction-setup"); readable("setup")
    act("prizes", n=1)
    tv.wait_for_selector("#app .onarch >> text=1 prize")
    check("one prize, in the singular, on the setup panel", not says("1 prizes"))

    act("prizes", n=22); act("rules")
    tv.wait_for_selector("#app .arules")
    lines = tv.evaluate("auctionRules(22)")
    check("all nine rules, word for word", sorted(tv.locator("#app .arules p").all_inner_texts()) == sorted(lines) and len(lines) == 9)
    check("the count is huge and no take backs stands out", says("22 prizes tonight") and tv.inner_text("#app .arules .no").startswith("No take backs"))
    for w, h in SIZES:
        tv.set_viewport_size({"width": w, "height": h}); tv.wait_for_timeout(300)
        check(f"the auction rules fit {w}x{h}", tv.evaluate(FITS))
    look("41-auction-rules"); readable("auction rules")

    act("finish"); tv.wait_for_selector("#app .runner >> nth=0")   # and back, to start the prizes
    act("game", game="auction"); act("rules")
    tv.wait_for_selector("#app .arules")
    tv.evaluate("__played.length = 0")
    act("start", n=1)
    tv.wait_for_selector("#app .tclock")
    check("before a bid: the opening price", says("Prize 1 of 22") and says("$10") and says("No take backs") and not says("Last prize"))
    look("42-open-no-bids"); readable("no bids")
    bid("Tessa", 1, 10)
    tv.wait_for_selector("text=High bid")
    bid("Maximiliankowalczyks", 1, 50); bid("Christopher Reginald", 1, 75); bid("Aunt Bernadette-Rose", 1, 100)
    bid("Nadia", 1, 125); bid("Maximiliankowalczyks", 1, 180)
    tv.wait_for_selector("#app .price >> text=$180")
    check("a bid sounds", played("bid") >= 1, played("bid"))
    check("four earlier bids, newest first", tv.locator("#app .last").count() == 4 and tv.locator("#app .last b").all_inner_texts() == ["$125", "$100", "$75", "$50"],
          tv.locator("#app .last b").all_inner_texts())
    check("the clock agrees with the server's closing time", tv.evaluate("() => Math.abs(document.querySelector('#app .tclock strong').textContent - Math.max(0, Math.ceil(s.auction.closes_at - serverNow()))) <= 1"))
    tv.screenshot(path=str(OUT / "43-open-real.png"))
    tv.wait_for_selector("text=Going once", timeout=8000)
    tv.wait_for_selector("text=Going twice", timeout=8000)
    tv.wait_for_selector("#app .sold", timeout=8000)
    check("once, twice, sold, one sound each", [played("once"), played("twice"), played("sold")] == [1, 1, 1], [played("once"), played("twice"), played("sold")])
    check("sold: prize, winner and price", says("Prize 1") and says("Maximiliankowalczyks") and says("$180") and says("Come and get it"))
    look("46-sold", SIZES[:1])
    tv.wait_for_selector("#app .bal >> nth=10", timeout=9000)
    left = next(x["score"] for x in host()["players"] if x["name"] == "Maximiliankowalczyks")
    check("between: the next prize and the money that is left", says("Next: Prize 2") and left == 876 and says("$876"), left)
    look("48-between"); readable("between")
    tv.evaluate("__played.length = 0")
    tv.reload(); start()
    check("opening the page makes no sound", tv.evaluate("__played.length") == 0)


def case_faked():
    sold_one()
    fake_base()
    high = {"n": 3, "name": "Maximiliankowalczyks", "amount": 1100}
    last = [{"name": n, "amount": v} for n, v in (("Aunt Bernadette-Rose", 1000), ("Christopher Reginald", 900), ("Maximiliankowalczyks", 800), ("Tessa", 700))]
    open_ = dict(phase="open", prize=3, next=4, again=[], high=high, last=last, lowest=1200, clock=10)

    def show(name, sizes=SIZES, wait=900, **kw):
        fake.clear(); fake.update(kw)
        tv.wait_for_timeout(wait)
        look(name, sizes); readable(name)

    tv.route("**/api/tv", faked)
    show("43-open", left=6.9, **open_)
    check("seven seconds, high bid", tv.inner_text("#app .tclock strong") == "7" and says("High bid") and says("$1,100"))
    show("44-going-once", left=3.9, **open_)
    check("going once", says("Going once") and not tv.locator("#app .twice").count())
    show("45-going-twice", left=1.9, **open_)
    check("going twice turns gold", says("Going twice") and tv.locator("#app .twice").count() == 1)
    show("45b-last-prize-open", left=8.9, **{**open_, "prize": 22, "next": None})
    check("the last prize says so while bidding", says("Last prize"))
    show("47-passed", phase="passed", prize=4, next=5, again=[4], high=None, last=[])
    check("passed over", says("No bids") and says("come back later"))
    show("49-between-last", phase="between", prize=21, next=22, again=[])
    check("the last prize says so between", says("Last prize") and says("of 22"))
    show("49b-between-again", SIZES[:2], phase="between", prize=22, next=None, again=[2, 7])
    check("no new prize left: the ones without an owner take the big spot", says("2 and 7") and says("Prizes") and not says("Next: Prize") and not says("Still to go"))
    show("49c-between-still", phase="between", prize=9, next=10, again=[4, 9])
    check("under the next number, what is still to go", says("Still to go: Prizes 4 and 9") and says("10"))
    for count in (12, 14):
        board = [{"n": i + 1, "name": (ELEVEN + ["Aunt Henrietta", "Uncle Christopher", "Sophie"])[i], "title": "", "score": 1250 - i * 70, "place": i + 1} for i in range(count)]
        show(f"49d-board-{count}", phase="between", prize=2, next=3, again=[], board=board)
        check(f"{count} players in one column", tv.evaluate("new Set([].map.call(document.querySelectorAll('#app .bal'), function (e) { return e.style.left; })).size") == 1
              and tv.locator("#app .bal").count() == count)
        readable(f"{count} players on the board")

    # a slow connection, every reply two seconds late, is not a lost one
    fake.clear(); fake.update(left=60, **open_)
    tv.wait_for_selector("#app .tclock")
    tv.evaluate("window.__stale = 0; window.__watch = setInterval(function () { if (document.querySelector('#app .tclock.stale')) __stale++; }, 50)")
    fake["mode"] = "hang"
    for _ in range(4):
        while not hung:
            tv.wait_for_timeout(50)
        tv.wait_for_timeout(2000)
        reply(hung.pop(0))
    check("replies two seconds late never show Reconnecting", tv.evaluate("__stale") == 0, tv.evaluate("__stale"))
    fake.pop("mode")
    tv.evaluate("clearInterval(__watch)")

    # the connection goes while bidding is open: nothing is called from old news
    for mode in ("fail", "hang"):
        fake.clear(); fake.update(left=8.9, **open_)
        tv.wait_for_selector("#app .tclock strong >> text=9")
        tv.evaluate("__played.length = 0")
        fake["mode"] = mode
        tv.wait_for_timeout(10000)   # long past "going once", "going twice" and zero on the old clock
        check(f"replies {mode}: no calls and no sounds", not says("Going") and tv.evaluate("__played.length") == 0 and tv.inner_text("#app .tclock strong").lower() == "reconnecting",
              (tv.inner_text("#app .tclock"), tv.evaluate("__played")))
        if mode == "fail":
            check("the strip leaves the prize number showing", tv.evaluate("() => { var a = document.getElementById('offline'), b = document.querySelector('#app .top span').getBoundingClientRect();"
                  " return !a.hidden && a.getBoundingClientRect().top > b.bottom; }"))
            tv.screenshot(path=str(OUT / "45c-reconnecting.png"))
        fake.pop("mode")
        while hung:
            hung.pop().abort()
        tv.wait_for_selector("#app .tclock strong >> text=9", timeout=15000)

    # opening the page in the middle of things makes no sound
    for name, kw in (("an open prize about to sell", dict(left=1.9, **open_)), ("the final screen", dict(game="final", phase="between", sales=[{"prize": 1, "n": 1, "name": "Lena", "title": "", "amount": 40}]))):
        fake.clear(); fake.update(kw)
        tv.reload(); start()
        check(f"opening on {name} makes no sound", tv.evaluate("__played.length") == 0, tv.evaluate("__played"))
    # away to the lobby and back: the end shows again
    fake.update(game="lobby")
    route_lobby = {**base, "game": "lobby", "board": base["board"]}
    route_lobby.pop("auction")
    tv.unroute("**/api/tv")
    tv.route("**/api/tv", lambda r: r.fulfill(json={**route_lobby, "now": time.time()}))
    tv.wait_for_selector("#app .sign")
    tv.unroute("**/api/tv")
    tv.route("**/api/tv", faked)
    fake.update(game="final")
    tv.wait_for_selector("#app .champhead")
    check("the final screen", says("That's a wrap") or says("of the night"))

    # thirty prizes on one player, and a crowd that takes turns beside the champion
    crowd = [{"n": 100 + i, "name": NAMES[i], "title": "", "bear": None, "won": 900 - 10 * i, "place": i + 1, "prizes": list(range(1, 31)) if i == 1 else []} for i in range(40)]
    fake.clear(); fake.update(game="final", ranking=crowd, champion={"won": 900, "who": crowd[:1]})
    tv.reload(); start()
    tv.wait_for_selector("#app .runner >> nth=0")
    many = tv.locator("#app .runner", has_text=NAMES[1]).inner_text()
    check("thirty prizes are cut short, not shrunk", "more" in many or "30 prizes" in many, many)
    shown = []
    for turn in range(3):
        tv.wait_for_selector(f"#app .runner i:text-is('{['2nd', '16th', '30th'][turn]}')", timeout=16000)
        tv.wait_for_timeout(700)
        shown += tv.locator("#app .runner .who").all_inner_texts()
        check(f"turn {turn + 1}: the champion stays up", tv.locator("#app .champhead").count() == 1 and tv.locator("#app .crown").count() == 1)
        look(f"51b-turn-{turn + 1}", SIZES[:1])
    check("everyone else is shown once, best first", [" ".join(x.lower().split()) for x in shown] == [n.lower() for n in NAMES[1:40]], shown)
    tv.unroute("**/api/tv")

    # the TV's own clock is seven minutes wrong
    other = tv.context.browser.new_context(viewport={"width": 1366, "height": 768})
    off = other.new_page()
    off.on("pageerror", lambda e: errors.append(str(e)))
    off.add_init_script("var real = Date.now; Date.now = function () { return real() + 420000; }; localStorage.setItem('party-key', '%s');" % KEY)
    act("game", game="auction"); act("rules"); act("start", n=2); bid("Lena", 2, 100)
    off.goto(B + "/screen"); off.click("#begin")
    off.wait_for_selector("#app .tclock strong")
    off.wait_for_timeout(1200)
    shown, true = int(off.inner_text("#app .tclock strong")), host()["auction"]["closes_at"] - time.time()
    check("a wrong TV clock still counts the server's seconds", abs(shown - true) <= 1.5 and shown > 0, (shown, true))
    act("cancel")
    other.close()


def case_ending():
    sold_one()
    fake_base()
    # the real server again: sell now, then the end
    act("start", n=2); bid("Lena", 2, 200)
    tv.wait_for_selector("#app .price >> text=$200")
    act("sell")
    tv.wait_for_selector("#app .sold >> text=Lena")
    act("finish")
    tv.wait_for_selector("#app .runner >> nth=0"); tv.wait_for_timeout(1500)
    names, won = [x.lower() for x in tv.locator("#app .runner .who").all_inner_texts()], [r["won"] for r in api.get("/api/tv").json()["ranking"]]
    check("everyone, by what they won in the games", len(names) + tv.locator("#app .crown").count() in (len(ELEVEN), len(ELEVEN) + 1) and won == sorted(won, reverse=True), (names, won))
    lena = " ".join(tv.inner_text("#app").lower().split())
    check("with their prizes, and no leftover money", "prizes 1, 2" in lena or "prize 2" in lena, lena)
    check("money left over is not shown", " left" not in lena, lena)
    look("50-final-real"); readable("the final screen", 17, skip=".runner .who"); readable("the names on it", 13, only=".runner .who")
    tv.route("**/api/tv", faked)
    fake.clear()
    fake.update(game="auction", phase="rules", prizes=1, sales=[])
    tv.wait_for_selector("#app .arules")
    check("one prize, in the singular", says("1 prize tonight") and says("There is 1 prize tonight"))
    look("41b-rules-one-prize", SIZES[:2])
    tv.unroute("**/api/tv")


def throw(a, b):
    nums = {p["name"]: p["n"] for p in host()["players"]}
    post("/api/throw", pid=pids[a], n=nums[b])


def balls(n):
    """At least n snowballs in the air in the same instant."""
    try:
        tv.wait_for_function("n => document.querySelectorAll('#air .ball').length >= n", arg=n, timeout=4000)
        return True
    except Exception:
        return False


def case_extras():
    """Snowballs and the golden bear, with a crowd small enough to stand along the bottom."""
    eleven()
    tv.wait_for_timeout(2500)

    # thrown before the page opened: stays thrown
    throw("Oscar", "Tessa")
    tv.reload(); start()
    check("opening the page replays no snowball", played("splat") == 0 and not tv.locator("#air > *").count(), played("splat"))

    for a, b in (("Nadia", "Tessa"), ("Lena", "Oscar"), ("Remy", "Winston")):
        throw(a, b)
    check("three snowballs in the air at once", balls(3))
    tv.screenshot(path=str(OUT / "60-snowballs-air.png"))
    tv.wait_for_selector("#air .splat >> nth=2")
    check("each lands with a sound, and the bar says who got whom", played("splat") == 3 and "got" in tv.inner_text("#where"), (played("splat"), tv.inner_text("#where")))
    tv.screenshot(path=str(OUT / "61-snowballs-hit.png"))
    tv.wait_for_function("!document.querySelector('#air > *') && !document.getElementById('where').textContent", timeout=8000)
    check("then they are gone, and so is the line", True)

    # everybody at one person, as fast as they can, for four seconds
    worst = tv.evaluate("""() => new Promise(function (done) {
        var ns = s.board.map(function (p) { return p.n; }), to = ns[0], seat = app.querySelector('[data-n="' + to + '"]'), out = { splats: 0, cover: 0, name: 0, balls: 0 };
        var words = document.createRange(), i = 0, end = performance.now() + 4000; words.selectNodeContents(seat.querySelector('.pane'));
        var bear = seat.querySelector('.bear').getBoundingClientRect(), text = words.getBoundingClientRect();
        function shut() { return [].filter.call(air.querySelectorAll('.splat'), function (e) { return e.offsetWidth; }); }
        var t = setInterval(function () {
          toss(ns[1 + i++ % (ns.length - 1)], to);
          var on = shut();
          out.splats = Math.max(out.splats, on.length); out.balls = Math.max(out.balls, air.querySelectorAll('.ball').length);
          out.cover = Math.max(out.cover, on.reduce(function (a, e) { return a + e.offsetWidth * e.offsetHeight * zoom * zoom; }, 0) / (bear.width * bear.height));
          on.forEach(function (e) { var r = e.getBoundingClientRect(); if (Math.min(r.bottom, text.bottom) - Math.max(r.top, text.top) > 6) out.name++; });
          if (performance.now() > end) { clearInterval(t); done(out); }
        }, 70); })""")
    tv.screenshot(path=str(OUT / "61b-barrage.png"))
    check("a barrage: two splats at most, over 60% of the bear at most, and never over the name", worst["splats"] == 2 and worst["cover"] <= .6 and not worst["name"] and worst["balls"] > 4, worst)
    tv.wait_for_function("!document.querySelector('#air > *')", timeout=8000)
    check("a barrage leaves nothing behind", True)

    act("game", game="trivia")
    tv.wait_for_selector("#app .goldline"); tv.wait_for_timeout(900)
    check("the golden bear is announced, everyone in gold", " ".join(tv.inner_text("#app .goldline").lower().split()) == tv.evaluate("GOLDEN").lower()
          and tv.evaluate("[].filter.call(document.querySelectorAll('#app .guest img'), function (i) { return i.src.indexOf('/big/gold/') > 0 && i.naturalWidth > 0; }).length === document.querySelectorAll('#app .guest img').length")
          and tv.locator("#app .guest").count() == 11)
    look("62-rules-gold"); readable("rules with the golden bear", 28)
    for w, h in SIZES:
        tv.set_viewport_size({"width": w, "height": h}); tv.wait_for_timeout(300)
        check(f"the rules still fit over the crowd {w}x{h}", tv.evaluate(FITS))
    tv.set_viewport_size({"width": 1366, "height": 768}); tv.wait_for_timeout(300)
    throw("Nadia", "Tessa"); throw("Lena", "Oscar")
    check("the crowd can be hit", balls(2) and not tv.locator("#air .popup").count())
    act("next")
    tv.wait_for_selector("#app .count, #app .choice", timeout=12000)
    check("a question opens: every snowball is gone at once", tv.locator("#air > *").count() == 0 and "got" not in tv.inner_text("#where"), tv.locator("#air > *").count())

    # the first round, won by one
    tv.wait_for_selector("#app .choice", timeout=12000)
    h = host()
    for i, n in enumerate(("Oscar", "Nadia", "Tessa", "Lena")):
        answer(n, h["q"], h["question"]["answer"], 1 + i)
        tv.wait_for_timeout(300)   # the server caps a time at what has really passed, so answers together would tie
    while h["phase"] != "done":
        act("reveal", force=True) if h["phase"] == "open" else act("next")
        h = host()
    tv.wait_for_selector("#app .wins")
    tv.wait_for_selector("#app .faces img[src*='/gold/']", timeout=8000)
    tv.wait_for_timeout(200)
    check("the winner's bear turns gold by itself, with a sound", played("win") >= 1 and tv.evaluate("document.querySelector('#app .faces img').getAnimations().length > 0"), played("win"))
    tv.wait_for_timeout(4300)
    check("the winner's card says so", tv.inner_text("#app .wins").lower() == "wins the golden bear", tv.inner_text("#app .wins"))
    look("63-winner-golden"); readable("the golden winner's card", only=".champcard")
    throw("Remy", "Winston")   # nobody who won nothing is on this screen
    tv.wait_for_selector("#air .popup")
    check("someone off the screen comes up to take it", tv.locator("#air .popup").count() == 1)
    tv.wait_for_selector("#air .splat")
    tv.screenshot(path=str(OUT / "64-popup.png"))
    tv.wait_for_function("!document.querySelector('#air > *')", timeout=8000)
    check("and drops away", True)
    tv.reload(); start()
    tv.wait_for_selector("#app .faces img[src*='/gold/']")
    check("opening the page on it: gold already, and silent", played("win") == 0, played("win"))
    tv.reload(); start()
    tv.wait_for_selector("#app .faces img[src*='/gold/']")
    check("not again on opening the page", played("win") == 0 and tv.evaluate("document.querySelector('#app .faces img').getAnimations().length") == 0)

    act("game", game="movies")
    tv.wait_for_selector("#app .guest >> nth=10"); tv.wait_for_timeout(900)
    check("once it is won the line is gone, and only the winner is gold", not tv.locator("#app .goldline").count()
          and tv.locator("#app .guest img[src*='/gold/']").count() == 1)
    look("66-rules-after-gold", SIZES[:2])


def case_champion():
    """The champion, from made up replies: names, bears and ties that a real night would rarely give."""
    eleven()
    base = api.get("/api/tv").json()
    base.pop("throws", None)
    fake = {}
    tv.route("**/api/tv", lambda r: r.fulfill(json={**base, "now": time.time(), **fake}))
    sold = {"prizes": 1, "phase": "between", "prize": 0, "next": 1, "again": [], "high": None, "last": [], "lowest": 10,
            "jumps": [], "closes_at": 0, "clock": 20, "room": 0, "sales": []}
    champs = lambda people: {"won": 1480, "who": [{"n": i + 1, "name": n, "title": "", "bear": b} for i, (n, b) in enumerate(people)]}
    ranks = [{"n": 50 + i, "name": n, "title": "", "bear": None, "won": 300 - i, "place": i + 2, "prizes": []} for i, n in enumerate(ELEVEN)]

    def final(champion):
        fake.clear(); fake.update(game="final", auction=sold, champion=champion, ranking=ranks)
        tv.reload(); start()
        tv.wait_for_selector("#app .champhead"); tv.wait_for_timeout(1500)

    # arriving at the end from the auction: the fanfare waits for the crown
    fake.update(game="auction", auction=sold)
    tv.wait_for_selector("#app .bal >> nth=0")
    tv.evaluate("__played.length = 0")
    fake.update(game="final", champion=champs([("Oscar", "wizard")]), ranking=ranks)
    tv.wait_for_selector("#app .champhead"); tv.wait_for_timeout(1500)
    check("the crown lands with the fanfare", played("win") == 1 and tv.locator("#app .crown").count() == 1, played("win"))
    fake.update(ranking=ranks[:-1]); tv.wait_for_function("document.querySelectorAll('#app .runner').length === 10"); tv.wait_for_timeout(500)
    check("a change beside the champion doesn't ring again", played("win") == 1, played("win"))

    final(champs([("Oscar", "wizard")]))
    check("opening the page on the end is silent", tv.evaluate("__played.length") == 0, tv.evaluate("__played"))

    for name, people, bears in (("one", [("Oscar", "unicorn")], 1), ("long", [("Maximiliankowalczyks", "viking")], 1),
                                ("no-bear", [("Aunt Bernadette-Rose", None)], 0),
                                ("two", [("Oscar", "crown"), ("Christopher Reginald", "gold/party")], 2),
                                ("four", [(n, "wizard") for n in ELEVEN[:4]], 0)):
        final(champs(people))
        many = len(people) > 1
        check(f"champion {name}: headline, names and money", says("Champions of the night" if many else "Champion of the night") and all(says(n) for n, _ in people) and tv.locator("#app .runner").count() == 11
              and says("$1,480 each in the games" if many else "$1,480 in the games"), tv.inner_text("#app"))
        check(f"champion {name}: bears and crowns", tv.locator("#app img.bear").count() == bears and tv.locator("#app .champq").count() == (name == "no-bear")
              and tv.locator("#app .crown").count() == (len(people) if len(people) <= 3 else 1))
        for w, h in SIZES:
            tv.set_viewport_size({"width": w, "height": h}); tv.wait_for_timeout(1600)   # a resize drops the crown again
            look(f"67-champion-{name}", [(w, h)])
        readable(f"champion {name}", 17, skip=".runner .who")

    tv.evaluate("__played.length = 0")
    fake.clear(); fake.update(game="auction", auction=sold)
    tv.wait_for_selector("#app .bal >> nth=0")
    fake.update(game="final", champion=None, ranking=ranks)
    tv.wait_for_selector("#app .champhead"); tv.wait_for_timeout(800)
    check("nobody won money: the fanfare on entering, everyone listed, no crown", played("win") == 1 and says("That's a wrap") and not tv.locator("#app .crown").count() and tv.locator("#app .runner").count() == 11, played("win"))
    tv.unroute("**/api/tv")
    act("empty"); pids.clear()   # as the night began, for whatever runs next
    tv.wait_for_selector("#app .sign >> text=0 seated")


def case_lobby():
    look("00-lobby-empty")
    check("how long the night takes, by the address", tv.inner_text("#app .sign .long") == LENGTH)
    join(NAMES[0])
    tv.wait_for_timeout(2200)
    look("00b-lobby-1")
    check("one guest, one large seat in the middle", tv.evaluate("() => { var r = document.querySelector('#app .house').getBoundingClientRect();"
          " return r.width > 280 && Math.abs(r.left + r.width / 2 - innerWidth / 2) < 3; }"))
    for n in NAMES[1:3]:
        join(n)
    tv.wait_for_timeout(1500)
    look("01-lobby-3", SIZES[:1])
    check("a bell for guests who arrive", played("join") >= 1, played("join"))
    for n in NAMES[3:8]:
        join(n)
    tv.wait_for_timeout(2500)
    look("01b-lobby-8")
    for n in NAMES[8:19]:
        join(n)
    tv.wait_for_function("document.querySelectorAll('#app .house.on').length === 19")
    join_and_watch(NAMES[19], 19)
    look("01c-lobby-20")
    many = [threading.Thread(target=join, args=(n,)) for n in NAMES[20:28]]
    for x in many:
        x.start()
    for x in many:
        x.join()
    tv.wait_for_timeout(2500)
    check("eight in the same second all get seats", seats() == 28 and tv.evaluate(
          "new Set([].map.call(document.querySelectorAll('#app .house'), function (e) { return e.style.transform; })).size") == 28, seats())
    look("01d-lobby-8-at-once", SIZES[:2])
    for n in NAMES[28:]:
        join(n)
    tv.wait_for_timeout(2500)
    check("population climbs", "40 seated" in tv.inner_text("#app"), tv.inner_text("#app")[:200])
    check("the new address", SITE in tv.inner_text("#app") and SITE in tv.text_content("#join"))
    look("02-lobby-40")
    for w, h in SIZES:
        tv.set_viewport_size({"width": w, "height": h}); tv.wait_for_timeout(300)
        check(f"everything on the sign stays on it {w}x{h}", tv.evaluate("() => { var s = document.querySelector('#app .sign'), p = s.querySelector('.pop');"
              " return p.offsetTop + p.offsetHeight <= s.clientHeight; }"))
    tv.set_viewport_size({"width": 1366, "height": 768}); tv.wait_for_timeout(300)
    tv.reload(); start()
    check("guests already here light silently", played("join") == 0 and tv.locator("#app .house.on").count() == 40)
    post("/api/host/edit", n=4, name="Grandma Dot")
    tv.wait_for_selector("#app >> text=Dot")
    check("a rename does not ring again", played("join") == 0)
    post("/api/host/edit", n=4, name="Grandma Dorothy")
    for i in range(19):
        join(f"Cousin Number {i + 1}")
    tv.wait_for_function("document.querySelectorAll('#app .house.on').length === 59")
    join_and_watch("Cousin Number 20", 59)
    look("03-lobby-60")
    check("60 names at 18 px or more", tv.evaluate(SMALLEST) >= 18, tv.evaluate(SMALLEST))
    check("the code keeps its size with 60", tv.evaluate("document.querySelector('#app .qr').getBoundingClientRect().width") >= 250)
    tv.evaluate(MARK)
    gone = next(x for x in host()["players"] if x["name"] == "Oscar")
    act("kick", n=gone["n"]); del pids["Oscar"]
    other = next(x for x in host()["players"] if x["name"] == "Nadia")
    post("/api/host/edit", n=other["n"], name="Nadia Winterbottom")
    tv.wait_for_selector("#app >> text=Nadia")
    tv.wait_for_timeout(1500)
    check("someone removed leaves no gap", seats() == 59 and "Oscar" not in tv.inner_text("#app .seats"), seats())
    look("03a-lobby-removed-renamed", SIZES[:2])
    post("/api/host/edit", n=other["n"], name="Nadia")
    join("Oscar")
    for h in host()["players"]:
        if h["name"].startswith("Cousin"):
            act("kick", n=h["n"]); del pids[h["name"]]


def case_trivia():
    crowd()
    act("game", game="warmup")
    tv.wait_for_selector(".rules")
    q, right = ask_next()
    post("/api/answer", pid=pids["Oscar"], game="warmup", q=q, choice=right, t=1)
    reveal_wait()
    look("03b-warmup-reveal", SIZES[:1])
    act("next")
    tv.wait_for_selector("text=Now it counts")
    look("03c-warmup-done", SIZES[:2])

    act("game", game="trivia")
    tv.wait_for_selector(".rules"); tv.wait_for_timeout(900)
    look("04-rules")
    check("the trivia rules fit and read across a room", tv.evaluate(FITS))
    readable("trivia rules")
    act("next")
    tv.wait_for_selector(".count"); tv.wait_for_timeout(300)
    look("05-count")
    tv.wait_for_selector("#app .choice", timeout=12000)
    h = host(); q, right = h["q"], h["question"]["answer"]
    for i, n in enumerate(NAMES[:27]):
        answer(n, q, right if i % 3 else (right + 1) % 4, 1 + i * .01)
    tv.wait_for_selector("#app >> .mini.on >> nth=26"); tv.wait_for_timeout(900)
    check("27 of 40 in", "27 of 40 in" in tv.inner_text(".bar"), tv.inner_text(".bar"))
    check("answers lock in audibly", played("lock") > 0)
    look("06-question")
    tv.evaluate("window.__h = document.querySelector('#app h2')")
    join("Late Larry")
    tv.wait_for_selector("#app >> text=Larry")
    check("a late joiner leaves the question alone", tv.evaluate("__h === document.querySelector('#app h2')"))
    look("07-late-joiner", SIZES[:2])
    act("kick", n=next(x["n"] for x in host()["players"] if x["name"] == "Late Larry")); del pids["Late Larry"]
    tv.wait_for_selector("#app >> text=Larry", state="detached", timeout=4000)
    for n in NAMES[27:36]:
        answer(n, q, right, 2.5)
    tv.wait_for_selector("text=Waiting for", timeout=4000)
    look("08-waiting", SIZES[:2])
    tv.wait_for_selector("text=Time's up!", timeout=30000); tv.wait_for_timeout(300)
    check("ticks in the last five seconds", played("tick") >= 5, played("tick"))
    look("09-times-up", SIZES[:1])

    # the reveal, watched happening
    lit = tv.locator("#app .mini.on").count()
    check("time up does not light everyone", lit == 36, lit)
    tv.evaluate("__played.length = 0")   # the warm-up had its own chord
    tv.evaluate(TIME)
    act("reveal", force=True)
    tv.wait_for_selector("#app .choice.right")
    for k, ms in enumerate((150, 500, 500, 600)):
        tv.wait_for_timeout(ms)
        tv.screenshot(path=str(OUT / f"10-reveal-moment-{k}.png"))
    tv.wait_for_timeout(1000)
    check("the reveal chord once", played("reveal") == 1, played("reveal"))
    late = tv.evaluate("__t")
    check("the answer is lit by 1.2 s and the fastest is up by 2.7 s", late["lit"] <= 1200 and late["up"] <= 2700, late)
    look("11-reveal")
    check("a resize does not replay the reveal", played("reveal") == 1)
    tv.evaluate("window.__c = document.querySelector('#app .choice.right'); window.__p = document.querySelector('#app .pod')")
    join("Late Lucy"); tv.wait_for_timeout(1200)
    check("a join after the reveal leaves the podium alone", tv.evaluate("__p === document.querySelector('#app .pod')"))
    act("void")
    tv.wait_for_selector("text=Not counted"); tv.wait_for_timeout(500)
    check("void does not replay the reveal", played("reveal") == 1 and tv.evaluate("__c === document.querySelector('#app .choice.right')"))
    look("12-void", SIZES[:2])
    act("count")
    tv.reload(); start()
    check("a reload mid-reveal shows it settled", played("reveal") == 0 and tv.locator("#app .settled").count() == 1
          and tv.evaluate("getComputedStyle(document.querySelector('#app .pod')).opacity") == "1")
    look("13-reveal-reload", SIZES[:1])

    q, right = ask_next()
    for n in NAMES[:12]:
        answer(n, q, (right + 1) % 4, 1)
    reveal_wait()
    tv.wait_for_selector("text=Nobody got it")
    look("14-nobody", SIZES[:2])
    q, right = ask_next()
    answer("Maximiliankowalczyks", q, right, 1.5)
    reveal_wait()
    look("15-only-one", SIZES[:2])
    q, right = ask_next()
    answer("Christopher Reginald", q, right, 1.84)
    answer("Aunt Bernadette-Rose", q, right, 1.84)
    answer("Uncle Christopher", q, right, 2.31)
    reveal_wait()
    look("16-tie")
    q, right = ask_next()
    tv.wait_for_timeout(6000); answer("Paige", q, right, 5.78)
    tv.wait_for_timeout(4000); answer("Miles", q, right, 10.24)
    reveal_wait()
    first = tv.inner_text("#app .pod.first")
    check("5.78 s beats 10.24 s on the big screen", tv.locator("#app .pod.first").count() == 1 and "5.78 s" in first, first)

    for _ in range(15):  # the rest of the 20
        act("next"); act("reveal", force=True)
    tv.wait_for_timeout(1500)
    act("next")
    tv.wait_for_selector(".champ"); tv.wait_for_timeout(1100)
    tv.screenshot(path=str(OUT / "17-winner-lighting.png"))
    tv.wait_for_timeout(4200)
    check("fanfare", played("win") >= 1, played("win"))
    look("18-winner-trivia")
    # an exact tie for first: the real reply, with the runner-up moved up
    def tie(route):
        r = route.fetch().json()
        r["board"][1]["place"] = 1
        route.fulfill(json=r)
    tv.route("**/api/tv", tie)
    tv.wait_for_selector("text=&"); tv.wait_for_timeout(1000)
    look("19-winner-tie", SIZES[:2])
    tv.unroute("**/api/tv")

    # someone removed keeps 1st place: the best one still here is 2nd, not "nobody"
    def removed(route):
        r = route.fetch().json()
        for x in r["board"]:
            x["place"] += 1
        route.fulfill(json=r)
    tv.route("**/api/tv", removed)
    tv.wait_for_selector("#app .medal >> text=2nd")
    check("a round whose winner was removed", tv.locator("#app .champ").count() == 1)
    tv.unroute("**/api/tv")
    act("game", game="final"); tv.wait_for_selector("#app .runner >> nth=0"); tv.wait_for_timeout(1500)
    check("nothing sold yet: the final screen, fourteen at a time", tv.locator("#app .runner").count() == 14 and says("No prize"), (tv.locator("#app .runner").count(), len(pids)))
    look("20-final")


def case_math():
    crowd()
    act("game", game="math")
    tv.wait_for_selector(".rules"); tv.wait_for_timeout(900)
    look("21-math-rules")
    check("the math rules fit and read across a room", tv.evaluate(FITS))
    readable("math rules")
    act("next")
    tv.wait_for_selector("#clock", timeout=12000)
    rights = [x["answer"] for x in host()["problems"]]
    for i, n in enumerate(list(pids)[:14]):
        post("/api/math", pid=pids[n], answers=rights[:1 + i % 12], t=1)
    tv.wait_for_timeout(1500)
    look("22-race")
    post("/api/math", pid=pids["Maximiliankowalczyks"], answers=rights, t=2)
    post("/api/math", pid=pids["Aunt Bernadette-Rose"], answers=rights[:18], t=2)
    tv.wait_for_timeout(1500)
    look("23-race-moved")
    act("reveal", force=True)
    tv.wait_for_selector(".champ"); tv.wait_for_timeout(4500)
    look("24-winner-math", SIZES[:2])


def case_movies():
    crowd()
    act("game", game="movies")
    tv.wait_for_selector(".rules")
    act("next")
    tv.wait_for_function("document.getElementById('stage').className === ''", timeout=15000)
    tv.evaluate("__played.length = 0")
    tv.wait_for_timeout(1000)
    check("nothing is drawn over a clip", tv.evaluate("[0.1, 0.5, 0.9].every(function (x) { return [0.1, 0.5, 0.96].every(function (y) {"
          " return document.getElementById('stage').contains(document.elementFromPoint(innerWidth * x, innerHeight * y)); }); })"))
    check("snow pauses for the clip", tv.evaluate("document.getElementById('snow').off === true"))
    tv.wait_for_function("document.getElementById('stage').className === 'under'", timeout=15000)
    check("no sound over a clip", not tv.evaluate("__played.some(function (p) { return p[1]; })"))
    tv.wait_for_selector("#app .choice"); tv.wait_for_timeout(500)
    check("snow comes back", tv.evaluate("!document.getElementById('snow').off"))
    look("25-movie-question", SIZES[:2])
    tv.evaluate("window.noplay = true")   # the next clip is cued at this reveal, and never loads
    reveal_wait(3000)
    act("next")
    tv.wait_for_selector("text=Watch closely", timeout=12000)
    look("26-watch", SIZES[:1])
    tv.wait_for_selector("text=Clip didn't load", timeout=20000); tv.wait_for_timeout(500)
    look("27-clip-failed", SIZES[:2])

    # six answers, on the question with the longest one ("Barnaby, the Extraordinarily Long-Eared Donkey")
    while not any(c.startswith("Barnaby") for c in host()["question"]["choices"]):
        if host()["q"] == 9:
            tv.evaluate("window.noplay = false")   # that question's clip is cued at this reveal
        act("reveal", force=True)
        tv.wait_for_selector("#app .choice.right")
        act("next")
        tv.wait_for_timeout(700)
    tv.wait_for_selector("#app .choice:not(.right):not(.dim) >> text=Barnaby", timeout=40000)
    tv.wait_for_function("document.getElementById('stage').className === 'under'", timeout=20000)   # the clip is over
    tv.wait_for_timeout(500)
    h = host(); q, right = h["q"], h["question"]["answer"]
    for i, n in enumerate(list(pids)[:30]):
        post("/api/answer", pid=pids[n], game="movies", q=q, choice=right if i % 3 else (right + 1 + i // 3) % 6, t=1 + i * .01)
    tv.wait_for_selector("#app >> .mini.on >> nth=29"); tv.wait_for_timeout(900)
    check("six answers on the question", tv.locator("#app .choice").count() == 6)
    check("six answers stay above the windows", tv.evaluate("Math.max.apply(null, [].map.call(document.querySelectorAll('#app .choice'), function (e) { return e.getBoundingClientRect().bottom; }))"
          " < Math.min.apply(null, [].map.call(document.querySelectorAll('#app .mini'), function (e) { return e.getBoundingClientRect().top; }))"))
    look("29-six-question")
    reveal_wait()
    wide = tv.evaluate("[document.querySelector('#app .choice.right').offsetWidth, document.querySelector('#app .choice.dim').offsetWidth]")
    check("six answers at the reveal, the right one twice as wide", tv.locator("#app .choice").count() == 6 and wide[0] >= 1.9 * wide[1], wide)
    look("30-six-reveal")

    act("reset"); act("game", game="final")
    tv.wait_for_selector("#app .runner >> nth=0"); tv.wait_for_timeout(1500)
    look("28-no-scores", SIZES[:2])
    act("game", game="lobby"); tv.wait_for_selector("text=seated")


def case_silent():
    # no sound at all, however it breaks: the game goes on
    tv.route("**/static/sound.js*", lambda r: r.abort())
    tv.reload(); start()
    act("clear")   # the games are locked while an auction stands
    join("Quiet Quinn")
    tv.wait_for_selector("#app >> text=Quinn")
    tv.keyboard.press("m")
    act("game", game="trivia"); act("next")
    tv.wait_for_selector("#app .choice", timeout=12000)
    check("plays on without sound.js", True)


# the games first, then the auction, as the night runs; no sound.js last
CASES = dict(sorted(((name[5:], f) for name, f in list(globals().items()) if name.startswith("case_")),
                    key=lambda c: c[0] in ("auction", "faked", "ending", "silent")))

try:
    for _ in range(50):
        try:
            api.get("/"); break
        except httpx.TransportError:
            time.sleep(.2)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        tv = browser.new_context(viewport={"width": 1366, "height": 768}).new_page()
        tv.on("pageerror", lambda e: errors.append(str(e)))
        tv.route("https://www.youtube.com/iframe_api", lambda r: r.fulfill(content_type="text/javascript", body=YT))
        tv.add_init_script(SPY)

        tv.goto(B + "/screen")
        start()
        for name in sys.argv[1:] or list(CASES):
            print(f"-- {name}", flush=True)
            CASES[name]()
        check("no page errors", not errors, errors[:3])
finally:
    srv.kill()
print(f"FAILED ({len(bad)}): " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
