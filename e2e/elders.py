"""A grandma with huge text, a grandpa with shaky hands, a colorblind uncle with an old phone.

    python e2e/elders.py                  every case (it takes a while)
    python e2e/elders.py press names      only those cases

    android, iphone   every guest screen at large text and page zoom, and with browser bars: reach, cuts, overlaps, tap sizes
    press             long press, drag, double tap          reading  who can finish a question
    qr                the TV's code and address          inapp    blocked storage, private mode, in-app browsers
    names             autocorrect and two Grandmas       back     locks, closed tabs, calls
    nobear            never choosing a bear                colour   color blindness pictures
    modes             dark, forced colors, reduced motion

"Large text" multiplies every font size, as Android's text scaling does. "Zoom" shrinks the CSS viewport, as page zoom does on both.
Starts its own practice server. Pictures go to e2e/out/elders/. A FAIL is a finding to read, not always a bug.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "elders"
OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")
PORT, KEY = int(os.environ.get("ELDERS_PORT", 8970)), "1225"
os.environ.update(PARTY_KEY=KEY, PARTY_DATA=tempfile.mkdtemp())
sys.path.insert(0, str(ROOT))
import app.main as m  # noqa: E402
from app.content import ADDRESS, CONTENT  # noqa: E402
import segno  # noqa: E402

MODULES = segno.make(ADDRESS, error="m").symbol_size(border=0)[0]  # the join code, as /qr.svg draws it, with 2 more on each side

REAL = dict(m.LIMIT)
m.auto_reveal = lambda: None
m.au.clock = lambda bids: 900  # a prize stays open while it is looked at
B = f"http://127.0.0.1:{PORT}"
api = httpx.Client(base_url=B, headers={"X-Key": KEY}, timeout=10)
bad = []
ME, LONG = "Grandma", "Bartholomew Cartland"  # 20 letters
ENGINE = {"android": ("chromium", [(320, 568), (360, 640)], (360, 520)), "iphone": ("webkit", [(320, 568), (390, 844)], (390, 660))}
SCALES = [("normal", 1, 1), ("text130", 1.3, 1), ("text150", 1.5, 1), ("text200", 2, 1), ("zoom130", 1, 1.3), ("zoom150", 1, 1.5), ("zoom200", 1, 2)]


def check(what, ok, detail=""):
    print("  ok  " if ok else "  FAIL", what, "" if ok else detail, flush=True)
    if not ok:
        bad.append(what)


def serve():
    server = uvicorn.Server(uvicorn.Config(m.app, port=PORT, log_level="critical"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return server
        time.sleep(.1)
    raise SystemExit("server did not start")


def act(action, **kw):
    r = api.post("/api/host/act", json={"action": action, **kw})
    assert r.status_code == 200, r.text


def join(name, **kw):
    return api.post("/api/join", json={"name": name, **kw}).json()


def bear_of(pid, bear):
    api.post("/api/bear", json={"pid": pid, "bear": bear})


def cast():
    """An empty party, then me and three others with bears."""
    act("empty")
    ids = {}
    for name, bear in zip((ME, LONG, "Bo", "Christopher"), m.BEARS):
        ids[name] = join(name)["pid"]
        bear_of(ids[name], bear)
    return ids


def put(game, q=0, phase="open", answers=None):
    """Put the party straight onto one screen."""
    m.S["game"] = game
    if game in m.S["games"]:
        m.S["games"][game].update(q=q, phase=phase, opens_at=time.time() - 1, answers=answers or {})


def longest(game, key):
    return max(range(len(CONTENT[game])), key=lambda i: key(CONTENT[game][i]))


def bid(pid, amount):
    r = api.post("/api/bid", json={"pid": pid, "prize": 1, "amount": amount})
    assert r.status_code == 200, r.text


def auction(phase):
    cast_ids = cast()
    act("game", game="auction")
    act("prizes", n=22)
    act("rules")
    if phase != "rules":
        act("start", n=1)
    return cast_ids


# ---------------------------------------------------------------- the screens a guest sees. Each returns (my id or None, what to do on the page)

def s_join():
    cast()
    return None, None


def s_isthatyou():
    ids = cast()
    m.seen[ids[ME]] = 0

    def prep(pg):
        pg.fill("#app input", ME)
        pg.click("#app button.go")
        pg.wait_for_selector("#app .age:not([disabled])")
    return None, prep


def s_picker():
    ids = cast()
    m.S["players"][ids[ME]]["bear"] = None
    return ids[ME], None


def s_lobby():
    return cast()[ME], None


def s_rules():
    ids = cast()
    put("movies", -1, "intro")
    return ids[ME], None


def question(game, q):
    def state():
        ids = cast()
        put(game, q)
        return ids[ME], None
    return state


def s_revealed():
    ids = cast()
    q = longest("movies", lambda x: max(map(len, x["choices"])))
    put("movies", q, "revealed", {str(q): {ids[ME]: {"c": CONTENT["movies"][q]["answer"], "t": 2}}})
    return ids[ME], None


def s_wrong():
    ids = cast()
    q = longest("trivia", lambda x: sum(map(len, x["choices"])))
    put("trivia", q, "revealed", {str(q): {ids[ME]: {"c": (CONTENT["trivia"][q]["answer"] + 1) % 4, "t": 2}}})
    return ids[ME], None


def done(game):
    ids = cast()
    answers = {str(q): {ids[ME]: {"c": CONTENT["trivia"][q]["answer"], "t": 2}} for q in range(20)}
    put("trivia", 19, "done", answers)
    m.S["game"] = game
    return ids[ME], None


def s_done():
    return done("trivia")  # first round won: the golden bear offer shows too


def s_final():
    return done("final")


def s_auctionrules():
    return auction("rules")[ME], None


def s_bidding():
    ids = auction("open")
    bid(ids[LONG], 10)
    return ids[ME], None


def s_other():
    pid, _ = s_bidding()

    def prep(pg):
        pg.wait_for_selector("#foot .other:not([disabled])")
        pg.click("#foot .other")
    return pid, prep


def s_winning():
    ids = auction("open")
    bid(ids[ME], 10)
    return ids[ME], None


def s_outbid():
    ids = auction("open")
    bid(ids[ME], 10)

    def prep(pg):
        pg.wait_for_selector("#hi.win")
        bid(ids[LONG], 20)
        pg.wait_for_selector("#hi.out")
        pg.evaluate("outUntil = 1e15")  # the gold flash lasts 3 s: hold it for the picture
    return ids[ME], prep


def s_sold():
    ids = auction("open")
    bid(ids[LONG], 10)
    act("sell")
    m.S["auction"]["sold_at"] = m.S["auction"].get("sold_at", 0) + 900
    return ids[ME], None


STATES = {
    "join": s_join, "isthatyou": s_isthatyou, "picker": s_picker, "lobby": s_lobby, "rules": s_rules,
    "q-longtext": question("trivia", longest("trivia", lambda x: len(x["text"]))),
    "q-longchoices": question("trivia", longest("trivia", lambda x: sum(map(len, x["choices"])))),
    "q-movie6": question("movies", longest("movies", lambda x: sum(map(len, x["choices"])))),
    "mathpad": question("math", 0),
    "revealed": s_revealed, "wrong": s_wrong, "done": s_done, "final": s_final,
    "auctionrules": s_auctionrules, "bidding": s_bidding, "otheramount": s_other, "winning": s_winning, "outbid": s_outbid, "sold": s_sold,
}
# what proves the screen is up
UP = {"join": "#app input", "isthatyou": ".age", "picker": ".head", "lobby": ".pair", "rules": ".rules", "q-longtext": ".choice", "q-longchoices": ".choice",
      "q-movie6": ".choice", "mathpad": ".pad", "revealed": ".choice.right", "wrong": ".choice.right", "done": ".gilded", "final": "#app .window, #app .champion",
      "auctionrules": ".card.rules", "bidding": "#foot button", "otheramount": "#foot .box", "winning": "#hi.win", "outbid": "#foot button", "sold": "#app h1:text-is('Sold')"}


def watch(pg):
    pg.on("pageerror", lambda e: "access control" in str(e) or check("page error", False, str(e)))
    return pg


def phone(browser, pid=None, w=390, h=844, script=None, **kw):
    ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=True, is_mobile=True, **kw)
    if script:
        ctx.add_init_script(script)
    pg = watch(ctx.new_page())
    pg.goto(B)
    if pid:
        seat(pg, pid)
    return pg


def seat(pg, pid):
    pg.evaluate("p => { localStorage.setItem('party-pid', p) }", pid)
    pg.reload()


def show(pg, name, pid, prep):
    pg.evaluate("p => { if (p) localStorage.setItem('party-pid', p); else localStorage.clear(); }", pid)
    pg.reload()
    if prep:
        prep(pg)
    pg.wait_for_selector(UP[name], timeout=8000)
    pg.evaluate("() => document.fonts.ready.then(() => 0)")
    pg.wait_for_timeout(700 if name in ("bidding", "otheramount", "outbid", "isthatyou") else 150)


# every font size (and fixed line height) times f, the way a phone's large-text setting does it
BIGGER = """f => { var all = [].slice.call(document.querySelectorAll('body *'));
  var was = all.map(function (e) { var c = getComputedStyle(e); return [parseFloat(c.fontSize), c.lineHeight]; });
  all.forEach(function (e, i) { e.style.fontSize = was[i][0] * f + 'px'; if (/px$/.test(was[i][1])) e.style.lineHeight = parseFloat(was[i][1]) * f + 'px'; }); }"""

MEASURE = """() => {
  var vw = document.documentElement.clientWidth, vh = innerHeight, out = {cut: [], over: [], unreach: [], below: [], small: [], gap: [], side: 0, more: 0, last: 0, head: 0};
  function name(e) { var t = (e.getAttribute('aria-label') || e.textContent || e.placeholder || e.tagName).trim().replace(/\\s+/g, ' '); return (e.id ? '#' + e.id + ' ' : '') + '"' + t.slice(0, 28) + '"'; }
  function shown(e) { var r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 1 && r.height > 1 && c.visibility !== 'hidden' && !e.closest('[hidden]'); }
  function letters(t) { var h = Math.min(t.r.height, parseFloat(getComputedStyle(t.p).fontSize)), top = t.r.top + (t.r.height - h) / 2; return {top: top, bottom: top + h, height: h}; }  // a big font's box is taller than its letters
  scrollTo(0, 0);
  out.side = Math.max(0, document.documentElement.scrollWidth - vw);
  out.more = Math.max(0, document.documentElement.scrollHeight - vh);
  var texts = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), n;
  while ((n = walk.nextNode())) {
    var p = n.parentElement;
    if (!n.textContent.trim() || !shown(p) || p.closest('script, #splat, .dot') || getComputedStyle(p).fontSize === '0px') continue;
    var range = document.createRange(); range.selectNodeContents(n);
    [].forEach.call(range.getClientRects(), function (r) { if (r.width > 1) texts.push({r: r, p: p, t: n.textContent.trim().slice(0, 24)}); });
  }
  texts.forEach(function (x) {
    var r = x.r, box = null, a = x.p;
    for (; a && a !== document.body; a = a.parentElement) {
      var c = getComputedStyle(a);
      if (c.overflow === 'hidden' || c.overflowX === 'hidden' || a.tagName === 'BUTTON') { box = a; break; }
    }
    var b = box ? box.getBoundingClientRect() : {left: 0, right: vw, top: -1e9, bottom: 1e9};
    var side = Math.max(b.left - r.left, r.right - b.right, -r.left, r.right - vw);
    var high = box ? Math.max(b.top - r.top, r.bottom - b.bottom) : 0;
    var dots = box && getComputedStyle(box).textOverflow === 'ellipsis';
    if (dots && side > 2) { x.r = {left: Math.max(r.left, b.left), right: Math.min(r.right, b.right), top: r.top, bottom: r.bottom, height: r.height}; return; }  // on purpose: a long name on a taken bear ends in …
    if (side > 2 || high > r.height * 0.25) out.cut.push(x.t + ' by ' + Math.round(Math.max(side, high)) + 'px');
  });
  for (var i = 0; i < texts.length; i++) for (var j = i + 1; j < texts.length; j++) {
    var p = texts[i], q = texts[j];
    if (p.p === q.p || p.p.contains(q.p) || q.p.contains(p.p)) continue;
    if (p.p.closest('h1') && p.p.closest('h1') === q.p.closest('h1')) continue;  // tight title lines: their boxes touch, their letters don't
    if (p.p.closest('#mybear, .top, #foot') !== q.p.closest('#mybear, .top, #foot')) continue;  // the sticky bar, or the bid buttons, cover what scrolls under it
    var a = letters(p), b_ = letters(q), x = Math.min(p.r.right, q.r.right) - Math.max(p.r.left, q.r.left), y = Math.min(a.bottom, b_.bottom) - Math.max(a.top, b_.top);
    if (x > 3 && y > Math.min(a.height, b_.height) * 0.3) out.over.push(p.t + ' / ' + q.t);
  }
  var taps = [].filter.call(document.querySelectorAll('button, input, a[href]'), shown);
  var boxes = taps.map(function (e) { var r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, e: e}; });
  boxes.forEach(function (b) {
    if (b.w < 43.5 || b.h < 43.5) out.small.push(name(b.e) + ' ' + Math.round(b.w) + 'x' + Math.round(b.h));
    if (b.b > vh + 1 && !b.e.closest('.head, .target, .hosts') && !b.e.matches('.head, .target, .hosts')) out.below.push(name(b.e));
  });
  for (var i = 0; i < boxes.length; i++) for (var j = i + 1; j < boxes.length; j++) {
    var a = boxes[i], c = boxes[j], gx = Math.max(c.l - a.r, a.l - c.r), gy = Math.max(c.t - a.b, a.t - c.b);
    if ((gx < 0 && gy >= 0 && gy < 7.5) || (gy < 0 && gx >= 0 && gx < 7.5)) out.gap.push(name(a.e) + ' | ' + name(c.e) + ' ' + Math.round(Math.max(gx, gy)) + 'px');
  }
  var bar = document.getElementById('mybear'); if (bar) out.head = Math.round(bar.getBoundingClientRect().height / vh * 100);
  var choices = document.querySelectorAll('#app .choice'); if (choices.length) out.last = Math.max(0, Math.round(choices[choices.length - 1].getBoundingClientRect().bottom - vh));
  taps.forEach(function (e) {
    if (e.disabled) return;
    e.scrollIntoView({block: 'center', inline: 'center'});
    var r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!(hit && (e === hit || e.contains(hit)))) out.unreach.push(name(e));
  });
  scrollTo(0, 0);
  return out;
}"""


def layout(p, which):
    engine, sizes, bars = ENGINE[which]
    br = getattr(p, engine).launch()
    pg = phone(br)
    rows = []
    only = os.environ.get("ELDERS_ONLY")
    conditions = [(w, h, *s) for w, h in sizes for s in SCALES if w / s[2] > 190] + [(*bars, "bars", 1, 1)]
    for name, state in STATES.items():
        if only and name not in only.split(","):
            continue
        pid, prep = state()
        for w, h, label, text, zoom in conditions:
            vw, vh = round(w / zoom), round(h / zoom)
            pg.set_viewport_size({"width": vw, "height": vh})
            tag = f"{which} {name} {w}x{h} {label}"
            try:
                if name == "outbid":
                    pid, prep = state()  # it can only be outbid once
                # real clocks, restarted for each picture: three-digit seconds would not fit the arch and aren't the game
                if m.S["game"] in m.S["games"]:
                    m.LIMIT.update(REAL)
                    m.S["games"][m.S["game"]]["opens_at"] = time.time() - .5
                if m.S["auction"]["phase"] == "open":
                    m.S["auction"]["closes_at"] = time.time() + 19
                show(pg, name, pid, prep)
                if text != 1:
                    pg.evaluate(BIGGER, text)
                pg.screenshot(path=str(OUT / f"{which}-{name}-{w}x{h}-{label}.png"), full_page=True)
                if label == "bars" or label == "text200":
                    pg.screenshot(path=str(OUT / f"{which}-{name}-{w}x{h}-{label}-firstscreen.png"))
                r = pg.evaluate(MEASURE)
            except Exception as e:
                check(tag, False, "could not show it: " + str(e).split("\n")[0])
                continue
            rows.append({"state": name, "w": w, "h": h, "cond": label, **r})
            broken = {k: sorted(set(r[k]))[:5] for k in ("unreach", "cut", "over") if r[k]}
            if r["side"] > 1:
                broken["sideways"] = f"{r['side']}px"
            check(tag, not broken, json.dumps(broken, ensure_ascii=False))
            extra = {k: v for k, v in (("lastAnswerBelow", r["last"]), ("pageScrolls", r["more"]), ("pickerBar%", r["head"])) if v}
            if extra or r["below"]:
                print("       info", json.dumps({**extra, "buttonsBelowFold": r["below"][:6]}, ensure_ascii=False))
            if label == "normal":
                if r["small"]:
                    print("       under 44px:", "; ".join(sorted(set(r["small"]))))
                if r["gap"]:
                    print("       under 8px apart:", len(r["gap"]), "pairs, e.g.", "; ".join(r["gap"][:3]))
    (OUT / f"layout-{which}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    br.close()


def case_android(p):
    layout(p, "android")


def case_iphone(p):
    layout(p, "iphone")


# ---------------------------------------------------------------- fingers

def finger(pg):
    """Real touches: press, maybe move, wait, lift. Chromium decides what was a tap, as it does on an Android phone."""
    cdp = pg.context.new_cdp_session(pg)

    def touch(selector, hold=.08, move=0, nth=0):
        b = pg.locator(selector).nth(nth).bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for i in range(1, 6 if move else 1):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + move * i / 5, "y": y}]})
        pg.wait_for_timeout(hold * 1000)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        pg.wait_for_timeout(400)
    return touch


SPY = """window.menus = []; addEventListener('contextmenu', function (e) { menus.push(e.target.tagName + '.' + e.target.className); }, true);"""


def case_press(p):
    br = p.chromium.launch()
    pg = phone(br, script=SPY)
    touch = finger(pg)

    def fresh(state):
        pid, prep = STATES[state]()
        show(pg, state, pid, prep)
        return pid

    def held(pid):
        return m.S["games"]["trivia"]["answers"].get(str(m.S["games"]["trivia"]["q"]), {}).get(pid)

    for label, kw in [("quick tap (control)", {}), ("finger rests 0.3 s", {"hold": .3}), ("finger rests 0.7 s", {"hold": .7}), ("finger rests 1.5 s", {"hold": 1.5}),
                      ("finger slides 8 px", {"move": 8}), ("finger slides 25 px", {"move": 25}), ("finger slides 60 px", {"move": 60})]:
        pid = fresh("q-longtext")
        touch("#app .choice", nth=1, **kw)
        slid = kw.get("move", 0) > 20  # the browser takes that as scrolling, so nothing is sent
        check(f"answer button, {label}: {'nothing is sent by scrolling' if slid else 'the answer counts'}", bool(held(pid)) != slid, str(held(pid)))
    for hold in (.08, .7, 1.5):
        pid = fresh("mathpad")
        touch(".pad button", hold=hold)
        check(f"math key held {hold}s types one digit", pg.inner_text("#typed") == "1", repr(pg.inner_text("#typed")))
        ids = auction("open")
        bid(ids[LONG], 10)
        show(pg, "bidding", ids[ME], None)
        touch("#foot button.bid", hold=hold)
        bids = len(m.S["auction"]["bids"])
        check(f"bid button held {hold}s places one bid", bids == 2, f"{bids - 1} bids")
    ids = auction("open")
    bid(ids[LONG], 10)
    show(pg, "bidding", ids[ME], None)
    touch("#foot button.bid")
    touch("#foot button.bid") if pg.locator("#foot button.bid").count() else None
    check("double tap on bid: one bid", len(m.S["auction"]["bids"]) == 2, str(len(m.S["auction"]["bids"])))
    fresh("q-longtext")
    for _ in range(2):
        touch("#app .q h2", hold=.05)
    check("double tap on the question: no zoom", pg.evaluate("visualViewport.scale") == 1, str(pg.evaluate("visualViewport.scale")))
    for state, sel, what in [("lobby", ".hero-bear", "my bear picture"), ("lobby", ".target .bear", "a snowball target"), ("lobby", "#face .bear", "the bear in the top bar"),
                             ("lobby", ".lobby .name", "my name"), ("lobby", "#who", "the top bar name"), ("picker", ".head .bear", "a bear to choose"),
                             ("q-longtext", ".q h2", "the question"), ("lobby", ".rules p", "the rules")]:
        fresh(state)
        pg.evaluate("getSelection().removeAllRanges(); menus.length = 0")
        touch(sel, hold=1.2)
        menus, sel_text = pg.evaluate("menus"), pg.evaluate("String(getSelection())")
        image = any(x.startswith("IMG") for x in menus)
        check(f"long press on {what}: no text selected, no picture menu asked for", not sel_text and not image, f"selected {sel_text!r}, menu on {menus}")
    css = pg.evaluate("Array.from(document.styleSheets).map(s => Array.from(s.cssRules).map(r => r.cssText).join(' ')).join(' ')")
    print("       -webkit-touch-callout in the CSS:", "touch-callout" in css, "(iPhone's picture preview can't be tried headless)")
    br.close()


# ---------------------------------------------------------------- reading speed

def case_reading(p):
    for game in ("trivia", "movies"):
        limit = REAL[game]
        print(f"   {game}: seconds allowed {limit} (the server takes answers {m.GRACE:.0f} s longer, but the buttons go at {limit})")
        words = [len(x["text"].split()) + sum(len(c.split()) for c in x["choices"]) for x in CONTENT[game]]
        print(f"       words in question and choices: {min(words)} to {max(words)}")
        for wpm in (200, 130, 90):
            need = [w / wpm * 60 for w in words]
            print(f"       at {wpm} words a minute: {sum(t <= limit - 1 for t in need)} of {len(words)} with 1 s to tap, "
                  f"{sum(t <= limit for t in need)} of {len(words)} with none; reading takes {min(need):.1f} to {max(need):.1f} s")
    br = p.chromium.launch()
    ids = cast()
    m.LIMIT["trivia"] = REAL["trivia"]
    put("trivia", 0)
    pg = phone(br, ids[ME])
    pg.wait_for_selector(".choice:not([disabled])")
    m.S["games"]["trivia"]["opens_at"] = time.time() - 8.5
    pg.wait_for_timeout(1200)
    check("10 s of reading: buttons still there at about 9.7 s (control)", pg.locator(".choice:not([disabled])").count() == 4)
    pg.wait_for_timeout(1500)
    check("10 s of reading: at 10 s the time is up, and the phone says so", pg.locator(".choice:not([disabled])").count() == 0 and "time's up" in pg.inner_text("#app h1").lower(), pg.inner_text("#app h1"))
    pg.screenshot(path=str(OUT / "android-timesup-390-after10s.png"))
    br.close()


# ---------------------------------------------------------------- the TV: code, address, color

def tv(br, w=1920, h=1080, **kw):
    pg = watch(br.new_context(viewport={"width": w, "height": h}, **kw).new_page())
    pg.route("**youtube**", lambda r: r.abort())
    pg.goto(B + "/screen")
    pg.fill("#code", KEY)
    pg.click("#begin")
    pg.wait_for_selector("#start", state="hidden")
    return pg


def case_qr(p):
    br = p.chromium.launch()
    act("empty")
    for i, name in enumerate(("Grandma", "Grandpa", "Uncle Rob", "Bo", LONG, "Remy", "Tessa", "Lena", "Winston", "Nadia", "Christopher")):
        bear_of(join(name)["pid"], list(m.BEARS)[i])
    for w, h in ((1920, 1080), (1366, 768)):
        pg = tv(br, w, h)
        pg.wait_for_selector(".qr")
        pg.wait_for_timeout(1500)
        pg.screenshot(path=str(OUT / f"tv-lobby-{w}x{h}.png"))
        box = pg.locator(".qr").bounding_box()
        url = pg.locator(".sign .url").bounding_box()
        symbol = box["width"] * MODULES / (MODULES + 4)
        print(f"   {w}x{h}: code {symbol:.0f}px = {symbol / w:.1%} of the width; the address box {url['width']:.0f}x{url['height']:.0f}px")
        for diagonal in (43, 55, 65):
            wide = diagonal * 16 / (16 ** 2 + 9 ** 2) ** .5
            size = wide * symbol / w
            letters = wide / w * url["height"] / 1.1 * .72  # capital height, about 0.72 of the font size
            print(f"       {diagonal}in TV: code {size:.1f} in, 10:1 rule reads from {size * 10 / 12:.1f} ft; address capitals about {letters:.2f} in tall")
        if w == 1920:
            decode(pg.screenshot(), box)
        pg.context.close()
    pg = tv(br)
    for label, state in (("ask", "q-movie6"), ("revealed", "revealed"), ("race", "mathpad"), ("bidding", "bidding"), ("sold", "sold")):
        STATES[state]()
        pg.wait_for_timeout(3500)
        pg.screenshot(path=str(OUT / f"tv-{label}-1920x1080.png"))
        print(f"   during {label}: code on screen: {pg.locator('.qr:visible').count() > 0}; bar says: {pg.inner_text('.bar')!r}")
    br.close()


def decode(png, box):
    try:
        import cv2
        import numpy as np
    except ImportError:
        print("       decode: not tried here (no OpenCV)")
        return
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    pad = int(box["width"] * .25)
    y, x, s = int(box["y"]), int(box["x"]), int(box["width"])
    crop = img[max(0, y - pad):y + s + pad, max(0, x - pad):x + s + pad]
    detector = cv2.QRCodeDetector()

    def read(a):
        return detector.detectAndDecode(a)[0]

    print("       the code says:", repr(read(crop)))
    rng = np.random.default_rng(1)

    def shot(across, tilt=0, blur=0.0, bright=1.0, noise=0):
        """What a camera might see: the code `across` pixels wide, turned away by `tilt` degrees, soft, dim and grainy."""
        f = across / (s * MODULES / (MODULES + 4))
        a = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        hh, ww = a.shape
        if tilt:
            k = np.cos(np.radians(tilt))
            drop = np.sin(np.radians(tilt)) * .15 * hh
            src = np.float32([[0, 0], [ww, 0], [ww, hh], [0, hh]])
            dx = ww * (1 - k) / 2
            a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, np.float32([[dx, 0], [ww - dx, drop], [ww - dx, hh - drop], [dx, hh]])), (ww, hh), borderValue=80)
        a = cv2.copyMakeBorder(a, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=60)
        if blur:
            a = cv2.GaussianBlur(a, (0, 0), blur)
        a = a.astype(float) * bright + (rng.normal(0, noise, a.shape) if noise else 0)
        return np.clip(a, 0, 255).astype(np.uint8)

    for label, kw in [("sharp", {}), ("tilted 30", {"tilt": 30}), ("tilted 45", {"tilt": 45}), ("tilted 60", {"tilt": 60}), ("soft", {"blur": 1.2}),
                      ("very soft", {"blur": 2}), ("dim 25%", {"bright": .25, "noise": 3}), ("dim 10%, grainy", {"bright": .1, "noise": 4}), ("tilt 30, soft, dim", {"tilt": 30, "blur": 1, "bright": .3, "noise": 3})]:
        ok = [n for n in (200, 140, 100, 80, 60) if read(shot(n, **kw))]
        print(f"       decode {label}: read at {ok or 'no size'} px across (of 200,140,100,80,60)")


# Machado 2009, full strength
SIGHT = {"protan": [[.152286, 1.052583, -.204868], [.114503, .786281, .099216], [-.003882, -.048116, 1.051998]],
         "deutan": [[.367322, .860646, -.227968], [.280085, .672501, .047413], [-.01182, .04294, .968881]],
         "tritan": [[1.255528, -.076749, -.178779], [-.078411, .930809, .147602], [.004733, .691367, .3039]],
         "gray": [[.2126, .7152, .0722]] * 3}


def as_seen(png, name):
    import io

    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")) / 255
    lin = np.where(a <= .04045, a / 12.92, ((a + .055) / 1.055) ** 2.4)
    for kind, matrix in SIGHT.items():
        c = np.clip(lin @ np.array(matrix).T, 0, 1)
        c = np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)
        Image.fromarray((c * 255).round().astype(np.uint8)).save(OUT / f"colour-{name}-{kind}.png")
    Image.open(io.BytesIO(png)).save(OUT / f"colour-{name}-full.png")


def case_colour(p):
    br = p.chromium.launch()
    pg = phone(br)
    for name in ("picker", "revealed", "wrong", "bidding", "winning", "outbid", "q-movie6", "otheramount"):
        pid, prep = STATES[name]()
        show(pg, name, pid, prep)
        as_seen(pg.screenshot(), f"{name}-390")
    screen = tv(br)
    for name in ("lobby", "q-movie6", "revealed", "mathpad", "bidding", "sold"):
        STATES[name]()
        screen.wait_for_timeout(3500)
        as_seen(screen.screenshot(), f"tv-{name}-1920")
    check("color pictures saved (judged by eye)", len(list(OUT.glob("colour-*.png"))) == 14 * 5)
    br.close()


# ---------------------------------------------------------------- other browsers

BLOCKED = "Object.defineProperty(window, 'localStorage', {get: function () { throw new DOMException('blocked', 'SecurityError'); }});"
FACEBOOK = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/440.0.0]"


def type_name(pg, name):
    pg.fill("#app input", name)
    pg.click("#app button.go")
    pg.wait_for_timeout(1500)


def case_inapp(p):
    br = p.webkit.launch()
    for label, kw in (("Facebook's browser", {"user_agent": FACEBOOK}), ("storage blocked", {"script": BLOCKED}), ("private window", {})):
        act("empty")
        pg = phone(br, **kw)
        type_name(pg, ME)
        check(f"{label}: can join", ME in m_names() and pg.locator("#app input").count() == 0, pg.inner_text("#app")[:120])
        pg.screenshot(path=str(OUT / f"iphone-inapp-{label.split()[0].strip(chr(39))}-390.png"))
        pg.reload()
        pg.wait_for_timeout(1500)
        back = pg.locator("#app input").count() == 0
        if label == "storage blocked":  # nothing on the phone can remember them: the name gets them back in, below
            print("       storage blocked, after a reload:", "still in" if back else "back at the name box")
        else:
            check(f"{label}: a reload keeps the seat", back, "back at the name box")
        if not back:
            type_name(pg, ME)
            print("       typing the same name at once:", pg.inner_text("#app .err"))
            for pid in m.S["players"]:
                m.seen[pid] = 0
            type_name(pg, ME)
            print("       after 30 s:", pg.inner_text("#app")[:80].replace("\n", " "))
    # the link was opened inside another app, then in the real browser
    act("empty")
    inside, outside = phone(br, user_agent=FACEBOOK), phone(br)
    type_name(inside, ME)
    inside.context.close()
    type_name(outside, ME)
    check("joined inside Facebook, then in Safari: told how to get back in", "try again in 30 seconds" in outside.inner_text("#app .err"), outside.inner_text("#app .err"))
    outside.screenshot(path=str(OUT / "iphone-inapp-switched-390.png"))
    br.close()


def m_names():
    return [x["name"] for x in m.S["players"].values()]


def away():
    for pid in m.S["players"]:
        m.seen[pid] = 0


def case_names(p):
    br = p.chromium.launch()
    for typed in ("Grandma ", "  grandma", "GRANDMA", "Grandma.", "Grand ma", "Grandma 👵", "Grandma!"):
        act("empty")
        first = join(ME)["pid"]
        away()
        r = join(typed)
        same = "ask" in r
        print(f"       joined as 'Grandma', comes back typing {typed!r}: {'asked if that is her' if same else 'a new, second player with $100'}")
        check(f"{typed!r} finds Grandma's seat", same, str(m_names()))
    act("empty")
    join("O’Brien")
    away()
    check("a curly and a straight apostrophe are one name", "ask" in join("O'Brien"), str(m_names()))
    pg = phone(br, w=390, h=660)
    for typed in ("Grandma.", "👵👵👵", "Mom "):
        act("empty")
        pg.evaluate("localStorage.clear()")
        pg.reload()
        type_name(pg, typed)
        check(f"{typed!r} can join on the page", typed.strip() in m_names(), str(m_names()))
    print("       name box attributes:", pg.evaluate("() => { localStorage.clear(); return 0 }"), end=" ")
    pg.reload()
    print(pg.evaluate("Array.from(document.querySelector('#app input').attributes).map(a => a.name + '=' + a.value).join(' ')"))
    pid = cast()[ME]
    seat(pg, pid)
    pg.wait_for_selector(".pair")
    for label, state in (("lobby", lambda: put("lobby")), ("rules before a game", lambda: put("trivia", -1, "intro")), ("a question", lambda: put("trivia", 0)),
                         ("an answer shown", lambda: put("trivia", 0, "revealed")), ("between games", lambda: put("trivia", 19, "done")), ("auction", lambda: put("auction"))):
        state()
        pg.wait_for_timeout(4500)
        b = pg.locator("button:text-is('Fix my name')")
        where = f"yes, {b.bounding_box()['y']:.0f}px down a 660px screen" if b.count() else "no"
        print(f"       'Fix my name' on {label}: {where}")
    put("lobby")
    pg.wait_for_selector("button:text-is('Fix my name')")
    pg.locator("button:text-is('Fix my name')").click()
    pg.screenshot(path=str(OUT / "android-fixname-390-660.png"))
    type_name(pg, "Granny")
    check("Fix my name renames the same seat", "Granny" in m_names() and ME not in m_names() and len(m_names()) == 4, str(m_names()))
    # two Grandmas
    act("empty")
    one, two = phone(br, w=360, h=640), phone(br, w=360, h=640)
    type_name(one, ME)
    type_name(two, ME)
    print("       second Grandma, first one looking at her phone:", two.inner_text("#app .err"))
    two.screenshot(path=str(OUT / "android-twograndmas-360-refused.png"), full_page=True)
    check("second Grandma gets no seat while the first is active", two.locator("#app input").count() == 1 and len(m_names()) == 1)
    one.context.close()  # the first one's phone locks
    away()
    type_name(two, ME)
    print("       second Grandma, first one's phone asleep 25 s:", two.inner_text("#app").replace("\n", " ")[:140])
    two.screenshot(path=str(OUT / "android-twograndmas-360-isthatyou.png"), full_page=True)
    check("then she is asked whether it's her, never let in without asking", two.locator("button:text-is(\"Yes, that's me\")").count() == 1 and len(m_names()) == 1)
    br.close()


# ---------------------------------------------------------------- putting the phone down

def lock(pg, chromium, meanwhile, seconds=40):
    """The phone sleeps: the page is hidden and frozen (iPhone test: hidden and cut off), the server stops hearing from it, the party moves on."""
    cdp = pg.context.new_cdp_session(pg) if chromium else None
    hide = "h => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => h}); Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => h ? 'hidden' : 'visible'}); document.dispatchEvent(new Event('visibilitychange')); }"
    pg.evaluate(hide, True)
    if cdp:
        cdp.send("Page.setWebLifecycleState", {"state": "frozen"})
    else:
        pg.context.set_offline(True)
    time.sleep(seconds)
    meanwhile()
    if cdp:
        cdp.send("Page.setWebLifecycleState", {"state": "active"})
        cdp.detach()
    else:
        pg.context.set_offline(False)
    started = time.time()
    pg.evaluate(hide, False)
    return started


def case_back(p):
    for chromium, engine in ((True, "chromium"), (False, "webkit")):
        br = getattr(p, engine).launch()
        ids = cast()
        pg = phone(br, ids[ME])
        pg.wait_for_selector(".pair")

        def open_auction():
            act("empty")
            new = auction("open")
            bid(new[LONG], 10)
            seat(pg, new[ME])
            pg.wait_for_selector("#foot button")

        steps = [("lobby to a question", None, lambda: put("trivia", 0), ".choice:not([disabled])"),
                 ("question to the answer", None, lambda: put("trivia", 0, "revealed"), ".choice.right"),
                 ("answer to the next question", None, lambda: put("trivia", 1), ".choice:not([disabled])"),
                 ("game to the math race", None, lambda: put("math", 0), ".pad"),
                 ("during bidding, price moves", open_auction, None, "#foot button")]
        for i, (label, before, after, want) in enumerate(steps, 1):
            if before:
                before()
                other = next(pid for pid, x in m.S["players"].items() if x["name"] == "Bo")

                def after():
                    bid(other, 50)
            start = lock(pg, chromium, after, 40 if chromium else 27)
            try:
                pg.wait_for_selector(want, timeout=12000)
                if before:
                    pg.wait_for_function("document.querySelector('#hi').textContent.includes('50')", timeout=12000)
                check(f"{engine} lock {i} ({label}): back to the right screen by itself", True)
                print(f"       in {time.time() - start:.1f} s")
            except Exception:
                check(f"{engine} lock {i} ({label}): back to the right screen by itself", False, pg.inner_text("#app")[:100])
            pg.screenshot(path=str(OUT / f"{engine}-unlock{i}-390.png"))

        # a call in the middle of a bid: the tap never reaches the server before the phone goes away
        open_auction()
        pg.wait_for_timeout(1200)
        pg.route("**/api/bid", lambda r: None)
        pg.locator("#foot button.bid").tap()
        lock(pg, chromium, lambda: None, 8)
        pg.unroute("**/api/bid")
        pg.wait_for_timeout(2500)
        said = pg.inner_text("#app").replace("\n", " ")
        check(f"{engine} call during a bid: the phone says the bid may not have gone through", "may not have gone through" in said, said[:140])
        check(f"{engine} call during a bid: and it did not", len(m.S["auction"]["bids"]) == 1, str(len(m.S["auction"]["bids"])))
        pg.screenshot(path=str(OUT / f"{engine}-callinbid-390.png"))
        # and during a question, typed but the tap's request lost
        ids = cast()
        put("trivia", 0)
        seat(pg, ids[ME])
        pg.wait_for_selector(".choice:not([disabled])")
        pg.route("**/api/answer", lambda r: r.abort())
        pg.locator(".choice").nth(1).tap()
        lock(pg, chromium, lambda: pg.unroute("**/api/answer"), 4)
        pg.wait_for_timeout(3000)
        check(f"{engine} call during a question: the answer still lands", ids[ME] in m.S["games"]["trivia"]["answers"].get("0", {}), pg.inner_text("#app")[:100])

        # back, close the tab, scan again
        put("lobby")
        pg.wait_for_selector(".pair")
        pg.click(".lobby .name")
        pg.go_back()
        pg.wait_for_timeout(500)
        check(f"{engine} one Back stays in the game", pg.url.startswith(B) and pg.locator(".pair").count() == 1, pg.url)
        before = dict(m.S["players"][ids[ME]])
        ctx = pg.context
        pg.close()
        away()
        again = watch(ctx.new_page())
        again.goto(B)
        again.wait_for_selector(".pair")
        check(f"{engine} closed tab, scanned again: same seat, no questions", again.inner_text("#who") == ME and m.S["players"][ids[ME]]["bear"] == before["bear"])
        again.close()
        fresh = phone(br)
        away()
        type_name(fresh, ME)
        asked = fresh.locator("button:text-is(\"Yes, that's me\")")
        if asked.count():
            fresh.wait_for_timeout(700)
            asked.click()
            fresh.wait_for_selector(".pair")
        check(f"{engine} closed tab, storage gone, away 25 s: one question, then same bear and seat", fresh.locator("#face .bear").count() == 1 and len(m_names()) == 4, str(m_names()))
        br.close()


def case_nobear(p):
    br = p.chromium.launch()
    act("empty")
    pid = join(ME)["pid"]
    other = join("Bo")["pid"]
    bear_of(other, next(iter(m.BEARS)))
    pg = phone(br, pid)
    pg.wait_for_selector(".head")
    put("warmup", -1, "intro")
    pg.wait_for_timeout(2000)
    print("       before a game, with no bear, the rules show on the phone:", pg.locator(".rules").count() > 0)
    pg.screenshot(path=str(OUT / "android-nobear-intro-390.png"))
    put("trivia", 0)
    pg.wait_for_selector(".choice:not([disabled])")
    pg.locator(".choice").nth(CONTENT["trivia"][0]["answer"]).tap()
    pg.wait_for_timeout(1500)
    check("no bear: can still answer", pid in m.S["games"]["trivia"]["answers"].get("0", {}))
    m.S["games"]["trivia"].update(q=19, phase="done")
    pg.wait_for_timeout(5000)
    got = m.S["players"][pid].get("won_gold")
    pg.locator("button:text-is('Pick a bear')").tap()
    pg.locator(".head:not(.taken)").first.tap()
    pg.wait_for_timeout(1500)
    pg.locator("button.go:visible").last.tap()
    pg.wait_for_timeout(1500)
    check("no bear: the winner of the first round picks one and it is gold", got and "/gold/" in (pg.locator("#face img").get_attribute("src") or ""),
          f"won_gold={got}, screen: {pg.inner_text('#app')[:90]!r}")
    pg.screenshot(path=str(OUT / "android-nobear-won-390.png"), full_page=True)
    act("game", game="auction")
    act("prizes", n=2)
    act("rules")
    act("start", n=1)
    pg.wait_for_selector("#foot button.bid:not([disabled])")
    pg.locator("#foot button.bid").tap()
    pg.wait_for_timeout(1500)
    check("no bear: can bid", len(m.S["auction"]["bids"]) == 1)
    br.close()


# ---------------------------------------------------------------- phone settings

def case_modes(p):
    from PIL import Image, ImageChops
    br = p.chromium.launch()
    ids = cast()

    def shot(pg, name):
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(OUT / name))
        return Image.open(OUT / name).convert("RGB")

    for state in ("lobby", "q-movie6", "bidding"):
        pid, prep = STATES[state]()
        plain = phone(br, pid)
        base = shot(plain, f"android-{state}-390-light.png")
        for label, kw in (("dark", {"color_scheme": "dark"}), ("forcedcolors", {"forced_colors": "active", "color_scheme": "dark"}), ("reducedmotion", {"reduced_motion": "reduce"})):
            pg = phone(br, pid, **kw)
            img = shot(pg, f"android-{state}-390-{label}.png")
            print(f"       {state} {label}: {'same as light' if not ImageChops.difference(base, img).getbbox() else 'looks different'}")
            pg.context.close()
        cdp = plain.context.new_cdp_session(plain)
        cdp.send("Emulation.setAutoDarkModeOverride", {"enabled": True})
        forced = shot(plain, f"android-{state}-390-forceddark.png")
        # this switch ignores the page's "only light"; the pictures show every word and button still readable
        print(f"       {state} forced dark: {'same as light' if not ImageChops.difference(base, forced).getbbox() else 'recolored, see the picture'}")
        plain.context.close()
    control = br.new_page()
    control.set_content("<body style='background:#fff;color:#000'>control</body>")
    control.context.new_cdp_session(control).send("Emulation.setAutoDarkModeOverride", {"enabled": True})
    control.wait_for_timeout(500)
    control.screenshot(path=str(OUT / "control-forceddark.png"))
    check("control: forced dark does darken a page that allows it", Image.open(OUT / "control-forceddark.png").convert("RGB").getpixel((300, 300))[0] < 100)
    # reduced motion: the result still waits for the big screen, and the TV stops moving
    ids = cast()
    put("trivia", 0)
    a, b = phone(br, ids[ME]), phone(br, ids["Bo"], reduced_motion="reduce")
    for pg in (a, b):
        pg.wait_for_selector(".choice")
    put_at = time.time()
    m.S["games"]["trivia"]["phase"] = "revealed"
    took = []
    for pg in (a, b):
        pg.wait_for_selector(".choice.right", timeout=12000)
        took.append(time.time() - put_at)
    check("reduced motion: the answer shows at the same moment", abs(took[0] - took[1]) < 1.5, f"{took[0]:.1f}s and {took[1]:.1f}s")
    act("empty")
    for i, name in enumerate(("A", "B")):
        bear_of(join(name)["pid"], list(m.BEARS)[i])
    screen = tv(br, reduced_motion="reduce")
    put("warmup", -1, "intro")
    screen.wait_for_timeout(2500)
    moving = screen.evaluate("document.getAnimations().filter(a => a.playState === 'running').length")
    print(f"       TV with reduced motion on its laptop: {moving} animations still running")
    br.close()


if __name__ == "__main__":
    cases = {k[5:]: v for k, v in list(globals().items()) if k.startswith("case_")}
    server = serve()
    with sync_playwright() as p:
        for name in sys.argv[1:] or cases:
            print(f"== {name}", flush=True)
            m.LIMIT.update(warmup=900, trivia=900, movies=900, math=900)
            m.LEAD, m.CLIP_LEAD = 0, 0
            try:
                cases[name](p)
            except Exception as e:
                import traceback
                traceback.print_exc()
                check(f"case {name} ran to the end", False, str(e).split("\n")[0])
    server.should_exit = True
    print(f"\n{len(bad)} failed" if bad else "\nall ok")
    sys.exit(1 if bad else 0)
