"""Takes the README's pictures of the game: a throwaway server, eleven made-up players and made-up questions, about a minute.

    python docs/pictures/screens.py

Writes to docs/screenshots/. Needs Playwright with Chromium.
"""
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parents[2]
OUT, PORT, KEY = ROOT / "docs/screenshots", 8841, "picture"
SETUP = f"""import app.content as c, uvicorn
c.ADDRESS = "https://party.example.com"
import app.main as m
m.auto_reveal = lambda: None
m.LEAD = .2
m.CONTENT["warmup"] = [{{"text": "How many paws does a bear have?", "choices": ["Two", "Four", "Six", "Eight"], "answer": 1}}]
m.CONTENT["trivia"] = [{{"text": "Made up", "choices": ["a", "b", "c", "d"], "answer": 0}}] * 20
uvicorn.run(m.app, port={PORT}, log_level="warning")"""
PLAYERS = [("Juniper", "pilot"), ("Beckett", "yeti"), ("Hazel", "cowboy"), ("Otto", "monk"), ("Wren", "shark"), ("Milo", "disco"), ("Clara", "queen"), ("Jasper", "dj"),
           ("Ivy", "unicorn"), ("Theo", "viking"), ("Nell", "chef")]
R = random.Random(4)

server = subprocess.Popen([sys.executable, "-c", SETUP], cwd=ROOT, env={**os.environ, "PARTY_KEY": KEY, "PARTY_DATA": tempfile.mkdtemp()},
                          creationflags=0x08000000 if os.name == "nt" else 0)
api = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", headers={"X-Key": KEY})
pids = {}


def post(path, **body):
    r = api.post(path, json=body)
    assert r.status_code == 200, f"{path} {body} {r.text}"
    return r.json()


def act(action, **more):
    post("/api/host/act", action=action, **more)


def everyone_answers(game, q, right):
    """Juniper is always right and first; the others are right with the chance given."""
    act("next")
    time.sleep(1.7 if game == "warmup" else .3)
    for i, (name, _) in enumerate(PLAYERS):
        good = i == 0 or R.random() < right
        answer = 1 if game == "warmup" else 0
        post("/api/answer", pid=pids[name], game=game, q=q, choice=answer if good else (answer + R.randint(1, 3)) % 4, t=60)  # the server takes the real time when that is less
        time.sleep(.45 * (game == "warmup"))


def sell(prize, *bids):
    """bids: (name, amount), the last one wins"""
    act("start", n=prize)
    for name, amount in bids:
        post("/api/bid", pid=pids[name], prize=prize, amount=amount)
        time.sleep(.2)


def sold():
    act("sell")
    while api.get("/api/host").json()["auction"]["phase"] != "between":
        time.sleep(.3)


try:
    for _ in range(60):
        try:
            api.get("/api/state")
            break
        except httpx.TransportError:
            time.sleep(.25)
    with sync_playwright() as p:
        browser = p.chromium.launch()

        def window(w, h, path, touch=False):
            page = browser.new_context(viewport={"width": w, "height": h}, has_touch=touch).new_page()
            page.goto(f"http://127.0.0.1:{PORT}{path}")
            return page

        def snap(page, name, wait=4000):
            page.wait_for_timeout(wait)  # the page asks once a second, then things fly in
            page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88)

        tv, host, phone = window(1544, 880, "/screen"), window(450, 930, "/host"), window(450, 930, "/", True)
        tv.fill("#code", KEY); tv.click("#begin")
        host.fill("#code", KEY); host.click("#enter")
        phone.fill("#app input", PLAYERS[0][0]); phone.get_by_role("button", name="Join the party").click()
        phone.wait_for_selector(".head")
        snap(phone, "phone-bears", 1500)
        phone.locator(".head:not([disabled])").first.click(); phone.get_by_role("button", name="That's me").click()
        pids[PLAYERS[0][0]] = phone.evaluate("pid")
        for name, bear in PLAYERS[1:]:
            pids[name] = post("/api/join", name=name, me=True)["pid"]
            post("/api/bear", pid=pids[name], bear=bear)
        tv.wait_for_timeout(4000)
        numbers = {x["name"]: x["n"] for x in api.get("/api/host").json()["players"]}
        for thrower, target in (("Beckett", "Clara"), ("Otto", "Hazel"), ("Milo", "Juniper"), ("Ivy", "Wren"), ("Theo", "Otto"), ("Nell", "Jasper")):
            post("/api/throw", pid=pids[thrower], n=numbers[target])
        tv.wait_for_function("document.querySelectorAll('#air .ball').length >= 4")
        snap(tv, "screen-lobby", 250)

        act("game", game="warmup"); act("next")
        snap(phone, "phone-question", 1500)
        act("restart", game="warmup")
        everyone_answers("warmup", 0, .6); act("reveal", force=True)
        snap(tv, "screen-answer", 6000)

        act("next"); act("game", game="trivia")
        for q in range(20):
            everyone_answers("trivia", q, .3 + .4 * (q % 3 > 0)); act("reveal", force=True)
        act("next"); act("game", game="auction"); act("prizes", n=6); act("rules")
        sell(1, ("Hazel", 40), ("Wren", 120)); sold()
        sell(2, ("Jasper", 50), ("Hazel", 60), ("Milo", 70), ("Beckett", 80), ("Otto", 90))
        tv.wait_for_timeout(1800)
        for page, name in ((tv, "screen-auction"), (phone, "phone-bid"), (host, "host-auction")):
            snap(page, name, 0)
        sold()
        for prize, name in ((3, "Juniper"), (4, "Clara"), (5, "Theo"), (6, "Beckett")):
            sell(prize, (name, 150)); sold()
        act("finish")
        snap(tv, "screen-champion", 9000)
        browser.close()
finally:
    server.kill()
