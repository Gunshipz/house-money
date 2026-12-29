"""A short party on the real server with nothing switched off: the answer goes up by itself, and the hosts only press Next.
One browser phone, the host's page and the big screen, plus 12 simulated guests. Needs Playwright: python e2e/auto.py [--short]
--short plays 3 trivia questions, not all 15: about a minute."""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time

import httpx
from playwright.sync_api import sync_playwright

from bears import pick

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "e2e" / "out" / "auto"
OUT.mkdir(parents=True, exist_ok=True)
B, KEY = "http://127.0.0.1:8841", "1225"
srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8841", "--log-level", "warning"], cwd=ROOT,
                       env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": tempfile.mkdtemp()}, creationflags=0x08000000 if os.name == "nt" else 0)
api = httpx.Client(base_url=B, headers={"X-Key": KEY})
bad, errors, stop = [], [], threading.Event()


def check(what, ok, more=""):
    print("  ok  " if ok else "FAIL  ", what, "" if ok else more, flush=True)
    if not ok:
        bad.append(what)


def host():
    return api.get("/api/host").json()


def until(test, secs):
    end = time.time() + secs
    while time.time() < end:
        if test():
            return True
        time.sleep(.1)
    return False


def guest(i, key):
    """Answers each question 1 to 4 seconds after it opens, right two times in three."""
    with httpx.Client(base_url=B) as c:
        pid = c.post("/api/join", json={"name": f"Guest {i}"}).json()["pid"]
        done = None
        while not stop.is_set():
            s = c.get("/api/state", params={"pid": pid}).json()
            at = s.get("opens_at")
            if s.get("phase") == "open" and done != at and s["now"] > at + 1 + i % 4:
                done = at
                if s["game"] == "math":
                    c.post("/api/math", json={"pid": pid, "answers": [p["answer"] for p in key["math"]], "t": s["now"] - at})
                else:
                    c.post("/api/answer", json={"pid": pid, "game": s["game"], "q": s["q"], "choice": (key[s["game"]][s["q"]]["answer"] + (i % 3 == 0)) % len(key[s["game"]][s["q"]]["choices"]), "t": s["now"] - at})
            time.sleep(.5)


try:
    time.sleep(2)
    key = api.get("/api/key").json()
    with sync_playwright() as p:
        wk, cr = p.webkit.launch(), p.chromium.launch()

        def page(browser, path, **kw):
            pg = browser.new_context(**kw).new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script("""window.__count = []; setInterval(function () {
                var e = document.querySelector('#app.count .secs, #app .count'), n = e ? e.textContent.trim() : '', c = window.__count;
                if (!c.length || c[c.length - 1][0] !== n) c.push([n, performance.now()]); }, 20)""")
            pg.goto(B + path)
            return pg

        ann, desk, tv = page(wk, "/", **p.devices["iPhone 13"]), page(wk, "/host", **p.devices["iPhone 13"]), page(cr, "/screen", viewport={"width": 1366, "height": 768})
        for pg in (desk, tv):
            pg.fill("#code", KEY); pg.click("#begin" if pg is tv else "#start button")
        ann.fill("#app input", "Ann"); ann.click("button.go"); pick(ann)
        for i in range(12):
            threading.Thread(target=guest, args=(i, key), daemon=True).start()
        check("everyone joins", until(lambda: len(host()["players"]) == 13, 15), str(len(host()["players"])))

        def press():
            """The hosts' one big button, once it is live."""
            desk.wait_for_function("() => !document.getElementById('main').disabled", timeout=8000)
            was = (host()["game"], host().get("q"), host().get("phase"))
            desk.click("#main")
            until(lambda: (host()["game"], host().get("q"), host().get("phase")) != was, 5)

        def question(n, sleepy=False):
            press()
            s = host()
            check(f"{s['game']} {n + 1}: open", s["phase"] == "open" and s["q"] == n, str((s["game"], s["q"], s["phase"])))
            t0 = time.time()
            ann.wait_for_selector(".choice:not([disabled])", timeout=9000)
            count = time.time() - t0
            if n == 0:
                ann.screenshot(path=str(OUT / f"{s['game']}-phone.png")); tv.screenshot(path=str(OUT / f"{s['game']}-tv.png")); desk.screenshot(path=str(OUT / f"{s['game']}-host.png"))
            if not sleepy:
                ann.locator(".choice").first.click()
            up = until(lambda: host()["phase"] == "revealed", 20 if s["game"] == "movies" else 15)
            took = time.time() - t0 - count
            check(f"{s['game']} {n + 1}: the answer goes up by itself after {took:.1f} s", up and (took > 11 if sleepy else took < 8))
            tv.wait_for_function("() => /fastest|nobody|no one/i.test(document.body.textContent)", timeout=5000)
            ann.wait_for_selector("text=/Correct|Not this time|No answer/i", timeout=8000)
            if n == 0:
                desk.wait_for_timeout(600); desk.screenshot(path=str(OUT / f"{s['game']}-host-pay.png"))

        press(); check("the warm-up rules", host()["game"] == "warmup" and host()["phase"] == "intro")
        question(0); press(); check("warm-up done", host()["phase"] == "done")
        press(); check("the trivia rules", host()["game"] == "trivia" and host()["phase"] == "intro")
        ann.wait_for_selector("text=20 questions, 10 seconds each"); ann.wait_for_selector("text=Once you tap an answer, it's locked. No changing it.")
        total = 3 if "--short" in sys.argv else 15
        for n in range(total):
            question(n, sleepy=n == 1)
        if total == 20:
            press(); check("trivia ends after 15", host()["phase"] == "done", str(host()["q"])); tv.wait_for_timeout(1500); tv.screenshot(path=str(OUT / "trivia-winners.png"))
        press() if total == 20 else api.post("/api/host/act", json={"action": "game", "game": "movies"}); time.sleep(1.5); check("the movie rules", host()["game"] == "movies"); question(0)
        api.post("/api/host/act", json={"action": "game", "game": "math"}); desk.wait_for_selector("#main:text-is('Start the race')", timeout=8000); press()
        ann.wait_for_selector("text=1 of 15 ·", timeout=9000); ann.screenshot(path=str(OUT / "math-phone.png"))
        for q in key["math"]:
            for d in str(q["answer"]):
                ann.click(f".pad button:text-is('{d}')")
            ann.click(".pad .go")
        check("the race ends by itself when everyone is done", until(lambda: host()["phase"] == "done", 10))
        ann.wait_for_selector("text=15 of 15 right", timeout=8000); ann.screenshot(path=str(OUT / "math-result.png")); tv.wait_for_timeout(1000); tv.screenshot(path=str(OUT / "math-winners.png"))
        for name, pg in (("phone", ann), ("big screen", tv)):
            seen = pg.evaluate("window.__count")
            held = [(a[0], round((b[1] - a[1]) / 1000, 2)) for a, b in zip(seen, seen[1:]) if re.fullmatch("[0-9]+", a[0])]
            check(f"{name}: every count is 3, 2, 1, movies too", [n for n, _ in held] == ["3", "2", "1"] * (len(held) // 3) and len(held) == 3 * (total + 3), str(held))
            check(f"{name}: each number stays up one second ({min(t for _, t in held)} to {max(t for _, t in held)} s)", all(.8 <= t <= 1.2 for _, t in held))
        check(f"no script errors {errors}", not errors)
finally:
    stop.set(); srv.kill()
print("FAILED: " + "; ".join(bad) if bad else "all passed")
sys.exit(bool(bad))
