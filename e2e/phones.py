"""The guests' phone page on every screen size, against a throwaway local server (about three minutes).

    python e2e/phones.py                    everything
    python e2e/phones.py trivia math        only these parts (the case_ functions); each sets up what it needs

WebKit stands in for iPhone and iPad (Safari and Chrome there are both WebKit), Chromium for Android. Each state of a real
game is checked for fit, tap sizes and contrast (sampled from the pixels behind the text) and saved to e2e/out/phones/.
Then every question and math problem in tests/files is drawn at every size.
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import io
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT, OUT = Path(__file__).parent.parent, Path(__file__).parent / "out" / "phones"
sys.path.insert(0, str(ROOT))
from app.content import CONTENT, NAME  # noqa: E402
from bears import pick  # noqa: E402

OUT.mkdir(parents=True, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")
for old in OUT.glob("*.png"):
    old.unlink()
B, KEY = "http://127.0.0.1:8832", "1225"
IPHONE = [(320, 568), (375, 667), (375, 548), (390, 664), (390, 669), (390, 844), (430, 932), (667, 375), (810, 1080), (1080, 810)]
ANDROID = [(320, 568), (360, 640), (412, 915), (851, 393)]
PICTURES = {(320, 568), (375, 548), (390, 664), (390, 844), (667, 375), (810, 1080), (360, 640), (412, 915)}
BID_IOS = [(320, 568), (375, 548), (390, 664), (390, 844), (667, 375)]  # where bidding is checked
BID_ANDROID = [(320, 568), (360, 640), (412, 915), (851, 393)]
LONG = "Bartholomew Cartland"  # 20 letters
STATIC = ROOT / "app" / "static"
srv = subprocess.Popen([sys.executable, "-c", "import app.main as m, uvicorn; m.auto_reveal = lambda: None; m.au.clock = lambda bids: 60; m.LEAD = 7; m.LIMIT['trivia'] = 22; m.LIMIT['math'] = 30; uvicorn.run(m.app, port=8832, log_level='warning')"],
                       cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": tempfile.mkdtemp()}, creationflags=0x08000000 if os.name == "nt" else 0)
api = httpx.Client(base_url=B, headers={"X-Key": KEY})
bad, errors = [], []


def check(what, ok, detail=""):
    if not ok:
        bad.append(f"{what} {detail}".strip())
        print("FAIL  ", what, detail, flush=True)


def act(action, **kw):
    r = api.post("/api/host/act", json={"action": action, **kw})
    assert r.status_code == 200, r.text


# What is wrong with the layout right now. `tight` screens (questions, math) must not scroll at all.
FIT = """tight => {
  var out = [], W = innerWidth, H = innerHeight, de = document.documentElement, small = H < 460 || (W <= 340 && H < 600);
  function name(e) { return (e.className || e.tagName) + ' "' + e.textContent.slice(0, 24) + '"'; }
  if (de.scrollWidth > W) out.push('sideways scroll ' + de.scrollWidth);
  if (tight && de.scrollHeight > H) out.push('scrolls ' + de.scrollHeight + ' of ' + H);
  [].forEach.call(document.querySelectorAll('#app button, #app h1, #app h2, #app p, #app input, #app .problem, #app .typed, .top span'), function (e) {
    var r = e.getBoundingClientRect(); if (!r.width || !r.height) return;
    if (r.left < -0.5 || r.right > W + 0.5 || (tight && (r.top < -0.5 || r.bottom > H + 0.5))) out.push('off screen ' + name(e) + ' ' + Math.round(r.top) + '..' + Math.round(r.bottom));
    if (e.tagName !== 'INPUT' && e.id !== 'who' && (e.scrollWidth > e.clientWidth + 1 && e.clientWidth)) out.push('text cut ' + name(e));
    if (e.tagName === 'BUTTON') {
      var min = e.classList.contains('choice') ? (e.parentNode.children.length === 6 ? 48 : small ? 56 : 60) : e.parentNode.className === 'pad' ? (small ? 50 : 56) : 44;
      if (r.height < min - 0.5 || r.width < 44) out.push('small target ' + Math.round(r.width) + 'x' + Math.round(r.height) + ' ' + name(e));
      if (getComputedStyle(e).touchAction !== 'manipulation') out.push('double tap can zoom ' + name(e));
      if (!e.classList.contains('head') && e.scrollHeight > e.clientHeight + 1) out.push('text taller than button ' + name(e));
    }
    if (e.tagName === 'INPUT' && parseFloat(getComputedStyle(e).fontSize) < 16) out.push('iOS zooms into a small input');
  });
  [].forEach.call(document.querySelectorAll('.top span, #app *'), function (e) {
    if (!e.getClientRects().length || ![].some.call(e.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); })) return;
    if (parseFloat(getComputedStyle(e).fontSize) < 16) out.push('text under 16 px ' + name(e));
  });
  [].forEach.call(document.querySelectorAll('#app .corner'), function (b) {
    b = b.getBoundingClientRect();
    if (b.width) [].forEach.call(document.querySelectorAll('#app .glow > :not(.corner):not(.rank)'), function (e) {
      var words = document.createRange(); words.selectNodeContents(e); var r = words.getBoundingClientRect();
      if (Math.min(r.right, b.right) - Math.max(r.left, b.left) > 6 && Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top) > 6) out.push('bear over ' + name(e));
    });
  });
  var cs = [].filter.call(document.querySelectorAll('#app .choice'), function (e) { return e.offsetHeight; });  // offsets ignore the pop animation; they are whole numbers, so a 6 px gap can read 5
  cs.forEach(function (a, i) { cs.slice(i + 1).forEach(function (b) {
    var gap = Math.max(b.offsetLeft - a.offsetLeft - a.offsetWidth, a.offsetLeft - b.offsetLeft - b.offsetWidth, b.offsetTop - a.offsetTop - a.offsetHeight, a.offsetTop - b.offsetTop - b.offsetHeight);
    if (gap < 5) out.push('answers closer than 6 px ' + name(a) + ' ' + gap);
  }); });
  var kids = [].filter.call(document.querySelectorAll('#app .window, #app .choice, #app .pad button, #app .card, #app .typed, #app .problem'), function (e) { return e.offsetHeight; });
  for (var i = 0; i < kids.length; i++) for (var j = i + 1; j < kids.length; j++) {
    if (kids[i].contains(kids[j]) || kids[j].contains(kids[i])) continue;
    var a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 3 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 3) out.push('overlap ' + name(kids[i]) + ' and ' + name(kids[j]));
  }
  return out;
}"""
TEXTS = """() => { var out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), n;
  function add(e, rects, text) {
    var c = getComputedStyle(e); if (c.visibility === 'hidden' || e.closest('.shout')) return;  // .shout is gold inside a thick ink outline, which HIDE takes away
    var bar = document.getElementById('mybear'), lid = bar && !bar.contains(e) ? bar.getBoundingClientRect().top : 1e9;  // the bears scroll under this bar
    if (e.tagName === 'SMALL') rects = [e.getBoundingClientRect()];  // a long name on a taken bear is cut with dots
    rects = [].filter.call(rects, function (r) { return r.bottom <= lid; });
    var alpha = 1; for (var p = e; p; p = p.parentElement) alpha *= +getComputedStyle(p).opacity;
    [].forEach.call(rects, function (r) { if (r.width > 2 && r.height > 2) out.push({ t: text.slice(0, 24), c: c.color, a: alpha, x: r.left, y: r.top, w: r.width, h: r.height }); });
  }
  while ((n = w.nextNode())) {
    if (!n.textContent.trim() || /SCRIPT|STYLE/.test(n.parentNode.tagName)) continue;
    var range = document.createRange(); range.selectNodeContents(n); add(n.parentNode, range.getClientRects(), n.textContent);
  }
  [].forEach.call(document.querySelectorAll('input'), function (i) {
    var r = i.getBoundingClientRect(); add(i, [{ left: r.left + 10, top: r.top + 8, width: r.width - 20, height: r.height - 16 }], 'name box'); });
  return out; }"""
HIDE = "*, *::placeholder { color: transparent !important; text-shadow: none !important; caret-color: transparent !important; } #snow { visibility: hidden; }"


def lum(rgb):
    v = [c / 255 for c in rgb]
    v = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast(pg):
    texts = pg.evaluate(TEXTS)
    style = pg.add_style_tag(content=HIDE)
    img = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
    style.evaluate("s => s.remove()")
    out = []
    for t in texts:
        box = (max(0, int(t["x"]) + 1), max(0, int(t["y"] + t["h"] * 0.2)), min(img.width, int(t["x"] + t["w"]) - 1), min(img.height, int(t["y"] + t["h"] * 0.8)))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        fg = [float(x) for x in re.findall(r"[\d.]+", t["c"])]
        alpha = t["a"] * (fg[3] if len(fg) > 3 else 1)
        ratios = []
        region = img.crop(box)
        for count, bg in region.getcolors(region.width * region.height):
            mixed = [f * alpha + b * (1 - alpha) for f, b in zip(fg[:3], bg)]
            hi, lo = sorted((lum(mixed), lum(bg)), reverse=True)
            ratios.append(((hi + 0.05) / (lo + 0.05), count))
        ratios.sort()
        need, seen = 0.05 * region.width * region.height, 0  # the worst twentieth of the pixels is allowed to be an edge
        for ratio, count in ratios:
            seen += count
            if seen >= need:
                break
        if ratio < 4.5:
            out.append(f"contrast {ratio:.1f} on {t['t']!r}")
    return out


def snap(pg, state, sizes, tag, tight=False):
    for w, h in sizes:
        pg.set_viewport_size({"width": w, "height": h})
        pg.evaluate("new Promise(function (ok) { requestAnimationFrame(function () { requestAnimationFrame(function () { scrollTo(0, 0); ok(); }); }); })")
        found = pg.evaluate(FIT, tight)
        if (w, h) in PICTURES or state == "01-join":  # layout is checked at every size; painting is slow, so colors and pictures at a few
            found += contrast(pg)
            pg.screenshot(path=str(OUT / f"{state}-{tag}-{w}x{h}.png"))
        found += re.findall(r"\b(?:false|undefined|null|NaN)\b", pg.inner_text("body"))  # code showing through
        for p in found:
            check(f"{state} {tag} {w}x{h}:", False, p)


def text_of(pg):
    return pg.inner_text("#app")


def seen_contrast(pg):
    """Contrast as painted, for forced dark mode where the computed colors are not what shows: the pixels that change when the text is hidden are the text."""
    texts, shown = pg.evaluate(TEXTS), Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
    style = pg.add_style_tag(content=HIDE)
    bare = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
    style.evaluate("s => s.remove()")
    out = []
    for t in texts:
        box = (max(0, int(t["x"])), max(0, int(t["y"])), min(shown.width, int(t["x"] + t["w"])), min(shown.height, int(t["y"] + t["h"])))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2 or t["t"] == "name box":
            continue
        ratios = []
        for fg, bg in zip(shown.crop(box).get_flattened_data(), bare.crop(box).get_flattened_data()):
            if sum(abs(a - b) for a, b in zip(fg, bg)) > 30:
                hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
                ratios.append((hi + 0.05) / (lo + 0.05))
        ratios.sort()
        ratio = ratios[int(len(ratios) * 0.8)] if ratios else 1.0  # edges are blended; the strokes are the top pixels
        if ratio < 4.5:
            out.append(f"contrast {ratio:.1f} on {t['t']!r}")
    return out


# Android's large-text setting multiplies every font size, px included, so do the same to what is on screen
BIGGER = """(() => { var all = [].slice.call(document.querySelectorAll('body *')); all.forEach(function (e) { e.style.fontSize = ''; });  // never on top of the last time
  var sizes = all.map(function (e) { return parseFloat(getComputedStyle(e).fontSize); });
  all.forEach(function (e, i) { e.style.fontSize = sizes[i] * 1.3 + 'px'; }); })()"""


def answer_key():
    return api.get("/api/host").json()["question"]["answer"]


# every question and problem, drawn by the page's own draw() at whatever size it has
EVERY = """([content, name]) => {
  var problems = [], fit = %s;
  function show(state, st, pick, tag, tight) {
    live = false; s = st; picked = pick; drawn = ''; draw();
    fit(tight).forEach(function (p) { problems.push(tag + ' ' + state + ': ' + p); });
  }
  function base(game, q, phase, extra) {
    var t = Date.now() / 1000 + skew, o = { game: game, q: q, phase: phase, total: content[game].length, limit: 30, opens_at: t - 3, now: t, bank: 9999,
      me: { n: 1, name: name, title: 'the Keeper of the Good Scissors' }, mine: null, standing: { place: 40, score: 41250 } };
    for (var k in extra) o[k] = extra[k];
    return o;
  }
  ['trivia', 'movies'].forEach(function (g) {
    content[g].forEach(function (c, q) {
      var Q = { text: c.text, choices: c.choices }, A = { text: c.text, choices: c.choices, answer: c.answer }, tag = g + ' ' + (q + 1);
      var open = base(g, q, 'open', { question: Q });
      show('ask', open, null, tag, true);
      show('locked', open, { at: open.opens_at, c: 0 }, tag, true);
      show('times up', base(g, q, 'open', { question: Q, opens_at: open.opens_at - 40 }), null, tag, true);
      show('right', base(g, q, 'revealed', { question: A, mine: c.answer, earned: 1000 }), null, tag, true);
      show('wrong', base(g, q, 'revealed', { question: A, mine: (c.answer + 1) %% 4 }), null, tag, true);
    });
  });
  ['math'].forEach(function (sheetName) { content[sheetName].forEach(function (p, i) {
    var mine = content[sheetName].slice(0, i).map(function () { return 0; });
    localStorage.removeItem('party-sheet'); sheet = null;
    show('math', base('math', 0, 'open', { problems: content[sheetName], mine: mine, opens_at: Date.now() / 1000 + skew - 200 }), null, sheetName + ' problem ' + (i + 1), true);
  }); });
  return problems.slice(0, 8);
}""" % FIT
# the same with large text: it may scroll, but nothing may be cut off or too small to tap
LARGE = """([content, name]) => {
  var problems = [], fit = %s;
  ['trivia', 'movies'].forEach(function (g) {
    content[g].forEach(function (c, q) {
      var t = Date.now() / 1000 + skew;
      s = { game: g, q: q, phase: 'open', total: content[g].length, limit: 30, opens_at: t - 3, now: t, bank: 9999, me: { n: 1, name: name, title: 'the Keeper of the Good Scissors' }, mine: null,
        standing: { place: 1, score: 0 }, question: { text: c.text, choices: c.choices } };
      live = false; picked = null; drawn = ''; draw(); %s;
      fit(false).forEach(function (p) { problems.push(g + ' ' + (q + 1) + ': ' + p); });
      var bs = document.querySelectorAll('#app .choice');
      if (bs.length !== c.choices.length) problems.push(g + ' ' + (q + 1) + ': ' + bs.length + ' answers');
      var last = bs[c.choices.length - 1];
      last.scrollIntoView(false);
      if (last.getBoundingClientRect().bottom > innerHeight + 1) problems.push(g + ' ' + (q + 1) + ': the last answer cannot be scrolled to');
      scrollTo(0, 0);
    });
  });
  return problems.slice(0, 8);
}""" % (FIT, BIGGER)

def host():
    return api.get("/api/host").json()


def unmeant(ios, droid, state, outbid, both_fit, pids):
    """Prize 1 is open with no bids: taps nobody meant, old news, and a bid that doesn't arrive."""
    sent = {ios: [], droid: []}
    polls = []
    for pg in (ios, droid):
        pg.on("request", lambda q, pg=pg: sent[pg].append(time.time()) if "/api/bid" in q.url else polls.append((pg, time.time())) if "/api/state" in q.url else None)
    ios.wait_for_selector("#foot .bid:not([disabled])")
    polls.clear()
    ios.wait_for_timeout(3000)
    count = len([1 for pg, _ in polls if pg is ios])
    check("an open prize is asked about at least twice a second", count >= 6, f"{count} in 3 s")

    # a quick double tap on Back: the second tap lands on a bid button that just appeared there
    for w, h in ((320, 568), (390, 664)):
        ios.set_viewport_size({"width": w, "height": h})
        ios.click("#foot .other")
        ios.wait_for_selector("#foot .pad")
        ios.wait_for_timeout(700)
        box = ios.locator("#foot .pad button", has_text="Back").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        ios.touchscreen.tap(x, y)
        ios.wait_for_timeout(120)
        under = ios.evaluate("([x, y]) => { var b = document.elementFromPoint(x, y).closest('button'); return b ? b.textContent : ''; }", [x, y])
        check(f"(control) {w}x{h}: a bid button is under where Back was", "$" in under, repr(under))
        ios.touchscreen.tap(x, y)
        ios.wait_for_timeout(900)
        check(f"{w}x{h}: a double tap on Back bids nothing", not sent[ios] and state()["auction"]["high"] is None, f"{under!r} {state()['auction']['high']}")

    # a finger that is down while the price moves bids nothing, however long it stays
    cdp = droid.context.new_cdp_session(droid)
    droid.set_viewport_size({"width": 360, "height": 640})

    def hold(seconds, move):
        droid.wait_for_selector("#foot .bid:not([disabled])")
        droid.wait_for_timeout(700)
        box, before = droid.locator("#foot .bid").bounding_box(), len(sent[droid])
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}]})
        t0 = time.time()
        if move:
            outbid(state()["auction"]["lowest"], move)
            droid.evaluate("refresh(true)")
        droid.wait_for_timeout(max(0, seconds - (time.time() - t0)) * 1000)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        droid.wait_for_timeout(900)
        return len(sent[droid]) - before

    for i, seconds in enumerate((0.2, 0.7, 1.5)):
        n = hold(seconds, pids[0] if i % 2 else state()["cy"])
        check(f"a {seconds} s press across a new price sends nothing", n == 0, f"{n} sent")
    n = hold(0.2, None)
    check("(control) the same press with the price still does bid", n == 1, f"{n} sent")

    def beat(who=None):
        """Cy (or who) bids, and the iPhone is showing it, so the next click is on the new price."""
        amount = state()["auction"]["lowest"]
        outbid(amount, who or state()["cy"])
        ios.wait_for_selector(f"#hi .amt:text-is('${amount}')")
        ios.wait_for_selector("#foot .bid:not([disabled])")

    # old news: nothing is claimed and nothing can be tapped until a fresh reply
    beat()
    ios.click("#foot .bid")
    ios.wait_for_selector("#hi.win")

    # a slow connection is not a lost one: replies that take 2 s keep the buttons on
    droid.wait_for_selector("#foot .bid:not([disabled])")
    droid.wait_for_timeout(700)
    droid.evaluate("window.real = fetch; window.fetch = function (p, o) { return real(p, o).then(function (r) { return new Promise(function (ok) { setTimeout(ok, 2000, r); }); }); }")
    off = 0
    for _ in range(40):
        off += droid.locator("#foot .bid[disabled]").count()
        droid.wait_for_timeout(200)
    check("replies 2 s late keep the bid buttons on", not off, f"off in {off} of 40 looks")
    droid.evaluate("window.fetch = real")

    def old_news(name, tag):
        ios.wait_for_selector("#hi >> text=Reconnecting", timeout=5000)
        ios.wait_for_timeout(200)
        check(f"{tag}: the winning claim is gone", ios.locator("#hi.win").count() == 0 and "reconnecting" in ios.inner_text("#hi").lower(), ios.inner_text("#hi"))
        check(f"{tag}: the seconds stop", ios.locator("#where .arch").count() == 0, ios.inner_text("#where"))
        check(f"{tag}: every bid button is off", ios.locator("#foot button").count() > 0 and ios.locator("#foot button:not([disabled])").count() == 0)
        snap(ios, name, BID_IOS, "ios", True)

    ios.route("**/api/**", lambda r: r.abort())
    old_news("32-offline", "failing")
    ios.unroute("**/api/**")
    ios.wait_for_selector("#hi.win", timeout=8000)
    hung = []
    ios.route("**/api/**", lambda r: hung.append(r))  # never answered
    old_news("33-hanging", "hanging")
    ios.unroute_all(behavior="ignoreErrors")  # the hung requests were dropped by the page
    ios.wait_for_selector("#hi.win", timeout=6500)  # the hung poll is given up after 4 s, not 10

    # a bid that gets no answer is tried again once, then given up for good
    beat()
    before, high = len(sent[ios]), state()["auction"]["high"]
    ios.route("**/api/bid", lambda r: hung.append(r))
    ios.click("#foot .bid")
    ios.wait_for_selector("text=Your bid may not have gone through. Check the high bid.", timeout=7000)
    tries = sent[ios][before:]
    check("an unanswered bid is sent again after about 2.5 s", len(tries) == 2 and 2.2 <= tries[1] - tries[0] <= 3.5, str([round(t - tries[0], 2) for t in tries]))
    snap(ios, "34-unsent", BID_IOS, "ios", True)
    ios.wait_for_timeout(3000)
    check("and never after that", len(sent[ios]) - before == 2 and state()["auction"]["high"] == high, f"{len(sent[ios]) - before} {state()['auction']['high']}")
    ios.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # back from a call: the full 8 s again
    ios.wait_for_timeout(6500)
    check("the note gets its full time again after a call", "may not have gone through" in ios.inner_text("#hi"), ios.inner_text("#hi"))
    ios.unroute_all(behavior="ignoreErrors")

    # a sleeping phone may stop its stopwatch: once the page has been hidden, the bid is not sent again
    beat(pids[1])
    before = len(sent[ios])
    ios.route("**/api/bid", lambda r: hung.append(r))
    ios.click("#foot .bid")
    ios.evaluate("var t = performance.now(); performance.now = function () { return t; }; document.dispatchEvent(new Event('visibilitychange'));")
    ios.wait_for_timeout(4500)
    check("hidden after the tap, the bid is not sent again", len(sent[ios]) - before == 1 and "may not have gone through" in ios.inner_text("#hi"), f"{len(sent[ios]) - before} {ios.inner_text('#hi')!r}")
    ios.evaluate("delete performance.now")
    ios.unroute_all(behavior="ignoreErrors")

    # every reply lost but the bid counted: no doubt is left beside "You're winning"
    beat()

    def deaf(route):
        route.fetch()
        route.abort()

    ios.route("**/api/bid", deaf)
    ios.click("#foot .bid")
    ios.wait_for_selector("#hi.win", timeout=8000)
    ios.wait_for_function("!offer", timeout=8000)
    ios.wait_for_timeout(300)
    check("winning, nothing says the bid may not have gone through", ios.locator("#hi.win").count() == 1 and ios.locator("#hi .msg").count() == 0, ios.inner_text("#hi"))
    ios.unroute("**/api/bid")

    # a refusal comes with the new price, and goes when the price moves again
    beat()  # the iPhone leads after the last step

    def beaten(route):
        outbid(state()["auction"]["lowest"] + 20, pids[1])
        route.continue_()

    ios.route("**/api/bid", beaten)
    ios.click("#foot .bid")
    ios.wait_for_selector("#hi .msg >> text=Bo is at", timeout=4000)
    ios.wait_for_timeout(300)
    price = state()["auction"]["high"]["amount"]
    check("the refusal and the price on screen agree", f"${price}" in ios.inner_text("#hi .amt") and f"${price} now" in ios.inner_text("#hi .msg"), ios.inner_text("#hi"))
    ios.unroute("**/api/bid")
    outbid(state()["auction"]["lowest"], state()["cy"])
    ios.wait_for_timeout(1500)
    check("the refusal is gone once the price moves", ios.locator("#hi .msg").count() == 0, ios.inner_text("#hi"))


def auction(ios, droid):
    """Both phones bid for real; a third player, Cy, bids through the API."""
    cy = api.post("/api/join", json={"name": "Cy", "key": "cy"}).json()["pid"]
    pids = [pg.evaluate("localStorage.getItem('party-pid')") for pg in (ios, droid)]
    n = {r["name"]: r["n"] for r in host()["players"]}

    def state(pid=cy):
        return {**api.get("/api/state", params={"pid": pid}).json(), "cy": cy}

    def outbid(amount, pid=cy):
        r = api.post("/api/bid", json={"pid": pid, "prize": state()["auction"]["prize"], "amount": amount})
        assert r.status_code == 200, r.text

    def both_fit(name):
        for pg, sizes, tag in ((ios, BID_IOS, "ios"), (droid, BID_ANDROID, "android")):
            snap(pg, name, sizes, tag, True)

    for name in (LONG, "Bo"):  # an exact balance for the two phones, and plenty for Cy
        r = api.post("/api/host/edit", json={"n": n[name], "name": name, "money": 640 - state(pids[name == "Bo"])["bank"]})
        assert r.status_code == 200, r.text
    api.post("/api/host/edit", json={"n": n["Cy"], "name": "Cy", "money": 900}).raise_for_status()
    act("game", game="auction")
    ios.wait_for_selector("text=Waiting for the hosts")
    act("prizes", n=22); act("rules")
    for pg in (ios, droid):
        pg.wait_for_selector("text=22 prizes tonight")
    snap(ios, "20-rules", BID_IOS, "ios")
    ios.evaluate("fixing = true; draw()")  # "Fix my name" left open
    ios.wait_for_selector("#app input")
    act("start", n=1)
    ios.wait_for_selector("#foot .bid", timeout=3000)  # the prize closes it
    droid.wait_for_selector("#foot .bid")
    both_fit("21-bidding-nobids")
    first = [t.split("\n")[0].upper() for t in ios.locator("#foot button").all_inner_texts()]
    check("the first buttons are $10, $25 and $50", first == ["BID $10", "$25", "$50", "OTHER AMOUNT"], str(first))

    ios.click("#foot .bid")
    ios.wait_for_selector("#hi.win")
    check("the winner has no bid buttons", ios.locator("#app button").count() == 0)
    both_fit("22-winning-and-behind")
    outbid(20)
    ios.wait_for_selector("#foot .bid:disabled", timeout=3000)  # the winner had no buttons, so this is the short rest after the price moved
    check("the buttons rest when the price has just moved", True)
    ios.wait_for_selector("#hi.out", timeout=3000)
    check("outbid says who has it", "cy has it" in ios.inner_text("#hi").lower(), ios.inner_text("#hi"))
    snap(ios, "23-outbid", BID_IOS, "ios", True)
    ios.wait_for_selector("#foot .bid:not([disabled])")
    ios.wait_for_selector("#hi:not(.out)", timeout=5000)

    # a phone showing an old price: its tap sends what it showed, and is refused with the price now
    old = state(pids[0])
    ios.route("**/api/state**", lambda r: r.fulfill(json={**old, "now": time.time()}))
    outbid(100, pids[1])
    sent = []
    ios.on("request", lambda q: sent.append(q.post_data_json) if "/api/bid" in q.url else None)
    shown = ios.inner_text("#foot .bid span")
    ios.click("#foot .bid")
    ios.wait_for_selector("text=Bo is at $100 now.")
    check("the stale tap sent the amount on the button", [b["amount"] for b in sent] == [int(shown.split("$")[1])], f"{shown} {sent}")
    check("and nobody was charged or moved", state()["auction"]["high"] == {"n": n["Bo"], "name": "Bo", "bear": state(pids[1])["me"]["bear"], "amount": 100}, str(state()["auction"]["high"]))
    snap(ios, "24-refused", BID_IOS, "ios", True)
    ios.unroute("**/api/state**")
    ios.wait_for_selector("#hi .amt:text-is('$100')")
    ios.wait_for_timeout(600)  # past the rest after a new price, or the pictures below catch it

    # Other amount: the number typed stays when the price moves, and the button says why
    ios.wait_for_selector("#foot .other")
    ios.click("#foot .other")

    def key(name):
        ios.locator("#foot .pad button", has_text=name).first.tap()

    for d in "130":
        key(d)
    ios.wait_for_selector("#foot .bid:not([disabled])")
    check("the typed amount is on the button", ios.inner_text("#foot .bid").upper() == "BID $130", ios.inner_text("#foot .bid"))
    snap(ios, "25-other", BID_IOS, "ios", True)
    outbid(150)
    ios.wait_for_selector("text=Too low, it's at $150")
    check("the typed number is kept", ios.inner_text("#foot .box") == "$130" and ios.locator("#foot .bid").is_disabled(), ios.inner_text("#foot .box"))
    snap(ios, "26-toolow", BID_IOS, "ios", True)
    for _ in range(3):
        ios.locator('#foot .pad button[aria-label="Delete"]').tap()
    for d in "999":
        key(d)
    check("over the balance says what there is", ios.inner_text("#foot .bid").upper() == "YOU HAVE $640" and ios.locator("#foot .bid").is_disabled(), ios.inner_text("#foot .bid"))
    key("Back")
    ios.wait_for_selector("#foot .other")
    ios.wait_for_timeout(600)
    check("Back shows the bid buttons, and the lifting finger presses nothing", ios.locator("#foot .pad").count() == 0 and len(sent) == 1, str(sent))

    # the reply is lost after the server took the bid: the same bid goes again and counts once
    ios.wait_for_selector("#foot .bid:not([disabled])")
    lost = []

    def lose(route):
        lost.append(route.request.post_data_json)
        if len(lost) == 1:
            route.fetch()
            route.abort()
        else:
            route.continue_()

    ios.route("**/api/bid", lose)
    ios.click("#foot .bid")
    ios.wait_for_selector("#hi.win", timeout=8000)
    for _ in range(40):
        if len(lost) > 1:
            break
        ios.wait_for_timeout(100)
    ios.unroute("**/api/bid")
    check("a lost reply sends the same bid again", len(lost) == 2 and lost[0] == lost[1], str(lost))
    check("and it counts once", [b["amount"] for b in state()["auction"]["last"]].count(lost[0]["amount"]) == 0 and state()["auction"]["high"]["amount"] == lost[0]["amount"], str(state()["auction"]))

    # with too little money for the next bid there is no button, and the phone says why
    outbid(600)
    ios.wait_for_selector("#foot .broke")
    said = " ".join(ios.inner_text("#foot").split())
    check("too dear: You can't bid, the next bid and what they have", "can't bid" in said.lower() and f"The next bid is ${state()['auction']['lowest']:,}" in said and "You have $640" in said, said)
    check("and nothing left to tap", ios.locator("#foot button").count() == 0)
    snap(ios, "27-cannot", BID_IOS, "ios", True)

    act("cancel"); act("start", n=1); outbid(20)  # a price this host can still beat
    droid.evaluate("localStorage.setItem('party-key', '%s')" % KEY)  # a host who is playing
    droid.reload()
    droid.wait_for_selector("#main:visible")
    check("a host's phone has the main button", droid.inner_text("#main").upper() == "SELL NOW", droid.inner_text("#main"))
    droid.wait_for_selector("#foot .bid")
    snap(droid, "28-hostbar", BID_ANDROID, "android", True)
    on_top = droid.evaluate("document.querySelector('.dock').getBoundingClientRect().top - document.querySelector('#foot').getBoundingClientRect().bottom")
    check("the host bar is under the buttons, not over them", on_top >= -0.5, str(on_top))
    act("cancel"); act("start", n=1)
    unmeant_key = droid.evaluate("localStorage.getItem('party-key')")
    droid.evaluate("localStorage.removeItem('party-key')")
    droid.reload()
    unmeant(ios, droid, state, outbid, both_fit, pids)

    act("cancel"); act("start", n=1)
    droid.evaluate("localStorage.setItem('party-key', '%s')" % unmeant_key)
    droid.reload()
    outbid(640, pids[1])  # the whole balance
    droid.wait_for_selector("#main:not([disabled])")
    droid.locator("#main").dblclick()
    droid.wait_for_timeout(300)
    check("one tap, or a quick double tap, does not sell from a playing host's phone", state()["auction"]["phase"] == "open" and droid.inner_text("#main").upper() == "TAP AGAIN TO SELL", droid.inner_text("#main"))
    snap(droid, "28b-tapagain", [(320, 568), (360, 640)], "android", True)
    droid.locator("#main").tap()
    droid.wait_for_selector("text=You won")
    check("the second tap on the hosts' bar sells", state()["auction"]["phase"] == "sold", state()["auction"]["phase"])
    droid.evaluate("localStorage.removeItem('party-key')")  # the hosts' bar goes at its next look
    droid.wait_for_selector("#main", state="hidden")
    ios.wait_for_selector("text=Sold")
    both_fit("29-sold")
    ios.wait_for_selector("text=Prize 2 is next", timeout=10000)
    droid.wait_for_selector("text=Your prizes")
    check("the winner's balance is what's left", droid.inner_text("#have").lower() == "you have $0", droid.inner_text("#have"))
    snap(droid, "30-between", BID_ANDROID, "android")
    act("start", n=2)
    droid.wait_for_selector("#foot .broke")
    check("with no money there is nothing to tap", droid.locator("#foot button").count() == 0)
    outbid(10)
    run = droid.context.new_page()
    run.set_default_timeout(30000)
    run.on("pageerror", lambda e: errors.append(str(e)))
    run.goto(B)
    run.evaluate("localStorage.setItem('party-key', '%s')" % KEY)
    run.goto(B + "/host")
    run.wait_for_selector("#main:not([disabled]) >> text=Sell now")
    run.locator("#main").tap()
    run.wait_for_timeout(800)
    check("on the Run page one tap sells", state()["auction"]["phase"] != "open", state()["auction"]["phase"])
    run.evaluate("localStorage.removeItem('party-key')")
    run.close()
    ios.wait_for_selector("text=Prize 3 is next")
    act("finish")
    droid.wait_for_selector("text=Left over: $")  # "Your prizes" was there before the finish, and "Look up!" comes in between
    ios.wait_for_selector("text=No prizes this time")
    for pg in (ios, droid):
        check("after the auction nobody is given a place", not re.search(r"\d(st|nd|rd|th) ?place|\d(st|nd|rd|th)\b", text_of(pg), re.I) and "Left over: $" in text_of(pg), repr(text_of(pg)))
    check("what they won and paid is listed", "Prize 1 for $640" in text_of(droid), repr(text_of(droid)))
    snap(droid, "31-final-won", BID_ANDROID, "android")
    snap(ios, "31-final-none", BID_IOS, "ios")


def page(browser, w, h):
    pg = browser.new_context(viewport={"width": w, "height": h}, is_mobile=True, has_touch=True, reduced_motion="reduce").new_page()
    pg.set_default_timeout(30000)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(B)
    return pg


def all_snap(state, tight=True):
    for pg, sizes, tag in both:
        snap(pg, state, sizes, tag, tight)

def won_gold(state):
    """The first round's winner sees their bear in gold above the results, without scrolling."""
    for pg, sizes, tag in both:
        if not pg.locator("#app .gilded").count():
            continue
        for w, h in sizes:
            pg.set_viewport_size({"width": w, "height": h})
            bottom = pg.evaluate("scrollTo(0, 0), document.querySelector('.gilded').getBoundingClientRect().bottom")
            check(f"{state} {tag} {w}x{h}: the golden bear shows without scrolling", bottom <= h, f"bottom {bottom:.0f}")


def on_screen(state, selector):
    """This part shows without scrolling on every phone size."""
    for pg, sizes, tag in both:
        for w, h in sizes:
            pg.set_viewport_size({"width": w, "height": h})
            pg.evaluate("new Promise(function (ok) { requestAnimationFrame(function () { scrollTo(0, 0); ok(); }); })")
            bottom = pg.evaluate("s => document.querySelector(s).getBoundingClientRect().bottom", selector)
            check(f"{state} {tag} {w}x{h}: {selector} shows without scrolling", bottom <= h, f"bottom {bottom:.0f}")


def both_in():
    """Both phones joined, for a part run without the joining one before it."""
    if not host()["players"]:
        for pg, name in ((ios, LONG), (droid, "Bo")):
            pg.fill("#app input", name); pg.click("#app button.go"); pick(pg); pg.wait_for_selector("text=How to win")


def case_join():
    for f in ("index.html", "phone.css"):
        src = (STATIC / f).read_text(encoding="utf-8")
        for old in (r"\binset\s*:", "aspect-ratio", r":has\(", "color-mix", r"(?<!grid-)(?<!grid-column-)(?<!grid-row-)\bgap\s*:", r"\?\.", "=>", r"\bconst ", r"\blet ", "clamp\\("):
            check(f"{f} has nothing too new for iOS 13", not re.search(old, src), old)
        check(f"{f} has no em dash", "\u2014" not in src)
    asked = "".join((STATIC / f).read_text(encoding="utf-8") for f in ("index.html", "phone.css", "style.css", "common.js"))
    art = sum(p.stat().st_size for p in (STATIC / "art").iterdir() if p.name in asked)  # the rest is the big screen's
    check("phone art is under 300 KB", art < 300_000, str(art))
    if "warmup" in CONTENT:
        ios.fill("#app input", "Wu"); ios.click("#app button.go"); pick(ios); ios.wait_for_selector("text=How to win")
        act("game", game="warmup"); act("next"); ios.wait_for_selector(".choice:not([disabled])")
        ios.locator(".choice").nth(answer_key()).click(); act("reveal", force=True)
        ios.wait_for_selector("text=That was just practice.", timeout=6000)
        check("warm-up shows no points and no place", "+" not in text_of(ios) and "You're in" not in text_of(ios), repr(text_of(ios)))
        act("empty"); ios.evaluate("localStorage.clear()"); ios.reload(); ios.wait_for_selector("text=Join the party")
    check("page title and heading are the party's name", ios.title() == NAME and ios.inner_text("#app h1").replace("\n", " ").lower() == NAME.lower(), f"{ios.title()!r} {ios.inner_text('#app h1')!r}")
    all_snap("01-join", True)
    for pg, _, tag in both:
        # old Androids shrink the window for the keyboard, new ones and iOS cover the bottom; Chrome on a small iPhone leaves
        # about 290 px, on an iPhone 17 355 px (measured), Safari there about 420
        for w, h, limit in ((320, 568, 300), (320, 300, 300), (375, 548, 274), (375, 290, 274), (402, 660, 345), (402, 715, 400), (360, 640, 345), (390, 844, 350), (412, 915, 350)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(150)
            bottom = pg.evaluate("document.querySelector('#app button.go').getBoundingClientRect().bottom")
            check(f"{tag}: Join stays above the keyboard at {w}x{h}", bottom <= limit, f"bottom {bottom:.0f}")
        pg.screenshot(path=str(OUT / f"01-keyboard-{tag}.png"))

    ios.fill("#app input", LONG); ios.click("#app button.go"); ios.wait_for_selector(".head"); snap(ios, "01-pick", IPHONE, "ios"); pick(ios); ios.wait_for_selector("text=How to win")
    pg = droid
    pg.fill("#app input", LONG); pg.click("#app button.go")
    pg.wait_for_selector("text=already playing")
    snap(pg, "01-nametaken", ANDROID, "android")
    droid.fill("#app input", "Bo"); droid.click("#app button.go"); droid.wait_for_selector(".head.taken"); snap(droid, "01-pick", ANDROID, "android"); pick(droid)
    for pg, _, _ in both:
        pg.wait_for_selector("text=How to win")
    check("the balance is at the top after joining", ios.inner_text("#have").lower() == "you have $100", ios.inner_text("#have"))
    all_snap("02-joined", False)  # the rules may scroll; the buttons may not
    on_screen("02-joined", ".pair")


def case_trivia():
    both_in()
    act("game", game="trivia")
    for pg, _, _ in both:
        pg.wait_for_selector("text=10 seconds each")
    all_snap("03-rules", False)  # the snowball fight below may scroll; the rules may not
    on_screen("03-rules", "#app .rules p:last-child")

    act("next")
    ios.wait_for_selector(".count"); snap(ios, "04-countdown", [(390, 664), (320, 568)], "ios", True)
    droid.wait_for_selector(".count, .choice"); snap(droid, "04-countdown", [(360, 640)], "android")
    for pg, _, _ in both:
        pg.wait_for_selector(".choice:not([disabled])")
    all_snap("05-question", True)
    check("a time bar shows", ios.locator("#bar").is_visible())
    right = answer_key()
    ios.locator(".choice").nth(right).click()
    ios.wait_for_selector("text=Locked in"); snap(ios, "06-locked", IPHONE, "ios", True)
    droid.context.set_offline(True)
    act("reveal", force=True)
    ios.wait_for_selector("text=Look up!", timeout=3000)
    check("the answer is held back while the big screen reveals it", "Correct" not in text_of(ios) and "+" not in text_of(ios) and ios.locator(".choice.right").count() == 0, repr(text_of(ios)))
    snap(ios, "06b-lookup", [(390, 844), (320, 568)], "ios", True)
    ios.wait_for_selector("text=Correct!", timeout=4000)
    ios.reload()
    ios.wait_for_selector("text=Correct!", timeout=2000)  # no hold after a reload
    snap(ios, "07-right", IPHONE, "ios", True)
    droid.context.set_offline(False)
    t0 = time.time()
    droid.wait_for_selector("text=No answer", timeout=8000)
    check("back online after the reveal, the right screen within 2 s", time.time() - t0 <= 2, f"{time.time() - t0:.2f} s")
    check("no old animation is played late", droid.locator("#app.live").count() == 0)
    snap(droid, "07-noanswer", ANDROID, "android", True)

    act("next")
    for pg, _, _ in both:
        pg.wait_for_selector(".choice:not([disabled])")
    droid.locator(".choice").nth((answer_key() + 1) % 4).click()
    droid.wait_for_selector("text=Locked in"); snap(droid, "06-locked", ANDROID, "android", True)
    ios.wait_for_selector("text=Time's up!"); snap(ios, "08-timesup", IPHONE, "ios", True)
    act("reveal", force=True)
    droid.wait_for_selector("text=Look up!", timeout=3000)
    check("a wrong guess sees nothing of the answer during the hold", CONTENT["trivia"][1]["choices"][CONTENT["trivia"][1]["answer"]] not in droid.locator("#app .choices").all_inner_texts().__str__() and "The answer was" not in text_of(droid), repr(text_of(droid)))
    droid.wait_for_selector("text=Not this time", timeout=4000); snap(droid, "09-wrong", ANDROID, "android", True)
    act("void")
    ios.wait_for_selector("text=Not counted"); snap(ios, "09-notcounted", [(375, 548), (390, 844)], "ios", True)
    act("count")

    act("next")
    droid.wait_for_selector(".choice:not([disabled])")
    act("reveal", force=True)
    droid.wait_for_selector("text=Look up!", timeout=3000)
    act("next")
    droid.wait_for_selector(".count, .choice:not([disabled])", timeout=2000)  # the host moved on: no waiting out the hold
    act("reveal", force=True)
    for _ in range(len(CONTENT["trivia"]) - 4):
        act("next"); act("reveal", force=True)
    act("next")
    ios.wait_for_selector("text=1st place"); droid.wait_for_selector("text=2nd place")
    all_snap("10-gameover", False)
    won_gold("10-gameover")
    on_screen("10-gameover", ".next")


def case_math():
    both_in()
    act("game", game="math")
    for pg, _, _ in both:
        pg.wait_for_selector("text=Starts when the hosts say go")
    all_snap("11-mathrules", False)
    on_screen("11-mathrules", "#app .rules p:last-child")
    act("next")
    for pg, _, _ in both:
        pg.wait_for_selector(".pad")
    all_snap("12-math", True)
    check("no snow behind the math pad", not droid.locator("#snow").is_visible())
    droid.set_viewport_size({"width": 360, "height": 640})
    problems = CONTENT["math"]
    order = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "back", "0", "go"]
    sent = []
    for i, pr in enumerate(problems):  # every tap as fast as the browser will take it
        value = pr["answer"] + (i == 0)
        for d in str(value):
            droid.locator(".pad button").nth(order.index(d)).tap()
        if i < 15 and droid.inner_text("#typed") != str(value):
            check("fast taps show what was typed", False, f"{droid.inner_text('#typed')} for {value}")
        droid.locator(".pad button").nth(11).tap()
        sent.append(value)
    droid.wait_for_selector("text=Finished!"); snap(droid, "13-finished", ANDROID, "android", True)
    for _ in range(30):
        got = next(r for r in api.get("/api/host").json()["players"] if r["name"] == "Bo")["math"]
        if got and got["done"] == 15:
            break
        time.sleep(.2)
    check("fast pad taps register exactly", got == {**got, "done": 15, "right": 14}, str(got))
    for d in str(problems[0]["answer"]):
        ios.locator(".pad button").nth(order.index(d)).tap()
    ios.locator(".pad button").nth(11).tap()
    ios.wait_for_selector("text=1 of 15 done", timeout=60000); snap(ios, "14-mathtimesup", IPHONE, "ios", True)
    time.sleep(3.2)  # the server's grace after time is up
    act("reveal", force=True)
    ios.wait_for_selector("text=2nd place"); droid.wait_for_selector("text=14 of 15 right")
    all_snap("15-mathresult", False)
    won_gold("15-mathresult")
    on_screen("15-mathresult", ".next")


def case_final():
    """The results, a six-answer movie question, and who is told their place."""
    both_in()
    act("game", game="final")
    for pg, _, _ in both:
        pg.wait_for_selector("text=/Results|Champion of the night/")
    all_snap("16-final")
    six = max(CONTENT["movies"], key=lambda c: max(map(len, c["choices"])))  # the longest names, for a picture of six answers
    now = time.time()
    movie = {"game": "movies", "q": 0, "total": len(CONTENT["movies"]), "limit": 30, "phase": "open", "opens_at": now - 3, "now": now, "mine": None,
             "me": {"n": 1, "name": LONG, "title": "the Off-Key"}, "standing": {"place": 4, "score": 900}, "question": {"text": six["text"], "choices": six["choices"]}}
    ios.route("**/api/state**", lambda r: r.fulfill(json=movie))
    ios.wait_for_selector(".choices.six")
    snap(ios, "05b-movie", [(375, 548), (390, 844)], "ios", True)
    ios.unroute("**/api/state**")

    # only the top ten are told their place
    for place in (10, 11):
        for game, math in (("trivia", None), ("final", None), ("math", {"right": 7, "t": 61, "place": place})):
            text = droid.evaluate("""([game, place, race]) => { live = false; drawn = ''; var done = game !== 'trivia';
                s = { game: game, q: 0, total: 15, phase: game === 'final' ? undefined : done ? 'done' : 'revealed', opens_at: 0, gold_round: false, me: { n: 1, name: 'Al', title: 'the Off-Key' }, mine: 0, race: race,
                  standing: { place: place, score: 965 }, question: { text: 'q', choices: ['a', 'b', 'c', 'd'], answer: 1 } };
                draw(); return document.getElementById('app').textContent; }""", [game, place, math])
            told = "10th" in text or "11th" in text
            check(f"{game}: place {place} is {'told' if place == 10 else 'not told'}", told == (place == 10) and ("965" in text or "7 of 15 right" in text), repr(text))
            check(f"{game}: no code showing through", not re.search("false|undefined|null|NaN", text), repr(text))


def case_questions():
    """Every question and math problem at every size."""
    both_in()  # on the join screen the page lays out differently
    for pg, sizes, tag in both:
        for w, h in sizes:
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(60)
            for problem in pg.evaluate(EVERY, [CONTENT, "W" * 20]):
                check(f"every question {tag} {w}x{h}:", False, problem)
    for w, h in ((320, 568), (360, 640), (412, 915)):
        droid.set_viewport_size({"width": w, "height": h})
        droid.wait_for_timeout(60)
        for problem in droid.evaluate(LARGE, [CONTENT, "W" * 20]):
            check(f"large text {w}x{h}:", False, problem)
        droid.screenshot(path=str(OUT / f"17-largetext-{w}x{h}.png"), full_page=True)


def case_auction():
    both_in()
    auction(ios, droid)


def case_blocked():
    # private browsing or blocked storage: the page keeps working for as long as it stays open
    for pg, _, _ in both:
        pg.context.close()
    act("empty")
    ctx = cr.new_context(viewport={"width": 360, "height": 640}, is_mobile=True, has_touch=True)
    ctx.add_init_script("Storage.prototype.setItem = Storage.prototype.getItem = function () { throw new Error('blocked'); };")
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(B)
    pg.fill("#app input", "Private Pat"); pg.click("#app button.go"); pick(pg)
    pg.wait_for_selector("text=How to win", timeout=8000)
    act("game", game="trivia"); act("next")
    pg.wait_for_selector(".choice:not([disabled])")
    pg.locator(".choice").nth(answer_key()).click()
    act("reveal", force=True)
    pg.wait_for_selector("text=Correct!", timeout=8000)
    act("game", game="math"); act("next")
    pg.wait_for_selector(".pad")
    pg.evaluate("() => { window.pads = 0; new MutationObserver(function () { var p = document.querySelector('.pad'); if (p && !p.seen) { p.seen = 1; pads++; } }).observe(document.querySelector('#app'), { childList: true, subtree: true }); document.querySelector('.pad').seen = 1; }")
    pg.locator(".pad button").nth(0).tap(); pg.locator(".pad button").nth(11).tap()
    pg.wait_for_selector("text=2 of 15", timeout=8000)
    pg.wait_for_timeout(2500)
    check("the pad is redrawn once per answer, never again when the server has it", pg.evaluate("pads") == 1, pg.evaluate("pads"))
    ctx.close()


def case_dark():
    act("empty")
    # Android Chrome's forced dark mode
    wk.close()  # two browsers at a time is enough
    dark = p.chromium.launch(args=["--enable-features=WebContentsForceDark"])  # headless ignores the flag, so ask through DevTools too
    pg = dark.new_page(viewport={"width": 360, "height": 640}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    pg.context.new_cdp_session(pg).send("Emulation.setAutoDarkModeOverride", {"enabled": True})
    pg.set_content("<body style='background:#fff'></body>")
    check("(control) forced dark mode is really on", sum(Image.open(io.BytesIO(pg.screenshot())).convert("RGB").getpixel((5, 5))) < 200)
    act("empty")
    pg.goto(B)
    pg.wait_for_selector("text=Join the party")
    for state, step in (("join", None), ("question", "trivia"), ("math", "math")):
        if step:
            if state == "question":
                pg.fill("#app input", "Dee"); pg.click("#app button.go"); pick(pg); pg.wait_for_selector("text=How to win")
            act("game", game=step); act("next")
            pg.wait_for_selector(".choice:not([disabled])" if state == "question" else ".pad")
        pg.wait_for_timeout(200)
        for problem in seen_contrast(pg):
            check(f"forced dark {state}:", False, problem)
        pg.screenshot(path=str(OUT / f"18-dark-{state}.png"))

    def dark_check(state):
        pg.wait_for_timeout(800)  # past the rest after a new price
        for problem in seen_contrast(pg):
            check(f"forced dark {state}:", False, problem)
        pg.screenshot(path=str(OUT / f"18-dark-{state}.png"))

    act("empty")
    pg.goto(B)
    pg.fill("#app input", "Dee"); pg.click("#app button.go"); pick(pg); pg.wait_for_selector("text=How to win")
    eve = api.post("/api/join", json={"name": "Eve", "key": "eve"}).json()["pid"]
    act("game", game="auction"); act("prizes", n=2); act("rules")
    pg.wait_for_selector("text=2 prizes tonight")
    dark_check("auctionrules")
    act("start", n=1)
    pg.wait_for_selector("#foot .bid")
    dark_check("bidding")
    pg.click("#foot .bid")
    pg.wait_for_selector("#hi.win")
    dark_check("winning")
    api.post("/api/bid", json={"pid": eve, "prize": 1, "amount": 60}).raise_for_status()
    pg.wait_for_selector("#hi.out")
    dark_check("outbid")
    pg.wait_for_selector("#hi:not(.out)")
    pg.click("#foot .other")
    dark_check("pad")
    pg.route("**/api/state**", lambda r: r.abort())
    pg.wait_for_selector("#hi >> text=Reconnecting")
    dark_check("reconnecting")
    pg.unroute("**/api/state**")
    act("sell")
    pg.wait_for_selector("text=Sold")
    dark_check("sold")


CASES = {name[5:]: f for name, f in list(globals().items()) if name.startswith("case_")}

try:
    for _ in range(50):
        try:
            api.get("/"); break
        except httpx.TransportError:
            time.sleep(.2)
    with sync_playwright() as p:
        wk, cr = p.webkit.launch(), p.chromium.launch()
        ios, droid = page(wk, 390, 844), page(cr, 412, 915)
        both = ((ios, IPHONE, "ios"), (droid, ANDROID, "android"))
        for pg, _, tag in both:
            pg.wait_for_selector("text=Join the party")
            pg.evaluate("document.fonts.ready.then(function () {})")
        for name in sys.argv[1:] or list(CASES):
            print(f"-- {name}", flush=True)
            CASES[name]()
        check("no page errors", not errors, str(errors[:3]))
finally:
    srv.kill()
print(f"{len(bad)} FAILED" if bad else "all passed", f"({len(list(OUT.glob('*.png')))} pictures)")
sys.exit(bool(bad))
