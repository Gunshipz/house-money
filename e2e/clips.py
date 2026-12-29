"""Plays every movie clip through the real /screen page of a running party, with only the server's replies faked.
It reads your questions.toml, and shows which videos can't be embedded or won't play their ten seconds.

    python e2e/clips.py [--base http://127.0.0.1:8000] [--only 3,7] [--cdp 9378]

Five at a time in headless Chrome, about a minute for 20. Saves what the room sees to e2e/out/clips/NN-<title>.png
(five frames across the ten seconds). Look at those: this can't tell whether a clip gives the movie away.
YouTube holds back automated browsers: a clip that starts past 60 s may never load here and still play to the end in ordinary
Safari or Chrome. For those, start Chrome yourself (no window opens) and give its port with --cdp:
chrome --headless=new --remote-debugging-port=9378 --user-data-dir=<empty folder> --autoplay-policy=no-user-gesture-required
       --user-agent="<an ordinary Chrome's>"
"""
import argparse
import asyncio
import io
import json
import re
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from app.content import CONTENT  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--only", default="")
ap.add_argument("--cdp", type=int, help="port of a Chrome that is already running")
args = ap.parse_args()
OUT = HERE / "out" / "clips"


async def play(browser, i, m):
    state = {"opens": 0, "ready": 0}
    ctx = await browser.new_context(viewport={"width": 960, "height": 540})
    page = await ctx.new_page()

    async def tv(route):
        opened = state["opens"] > 0
        await route.fulfill(json={
            "now": time.time(), "game": "movies", "joined": 0, "q": i if opened else i - 1, "phase": "open" if opened else "intro",
            "opens_at": state["opens"], "total": len(CONTENT["movies"]), "locked_in": 0, "waiting": 0, "waiting_names": [], "board": [],
            "question": {"text": m["text"], "choices": m["choices"]},
            "clip": {"q": i, "video": m["video"], "start": m["start"], "end": m["end"], "replay": 0}})

    async def ready(route):
        state["ready"] = time.time()
        await route.fulfill(json={"ok": True})

    await page.route("**/api/tv", tv)
    await page.route("**/api/tv/ready", ready)
    t0 = time.time()
    frames, problem, sound = [], "", None
    try:
        await page.goto(args.base + "/screen")
        await page.click("#begin")
        while not state["ready"] and time.time() - t0 < 20 and await page.evaluate("!clip || clip.state !== 'failed'"):
            await asyncio.sleep(0.2)
        if not state["ready"]:
            problem = "never loaded: past 60 s this only proves something in an ordinary browser"
        else:
            state["opens"] = time.time() + 5.5
            await page.wait_for_function("clip.shown", timeout=12000)
            late = time.time() - state["opens"]
            for _ in range(5):
                frames.append(Image.open(io.BytesIO(await page.screenshot(type="jpeg"))).convert("RGB"))
                sound = sound or await page.evaluate("!player.isMuted() && player.getVolume() === 100 && player.getPlayerState() === 1")
                await asyncio.sleep(1.8)
            await page.wait_for_function("clip.state === 'played'", timeout=8000)
            if late > 1.5:
                problem = f"started {late:.1f} s late"
            elif not sound:
                problem = "played without sound"
    except Exception as e:
        problem = problem or str(e).splitlines()[0]
    await ctx.close()
    if frames:
        sheet = Image.new("RGB", (480 * len(frames), 270))
        for k, f in enumerate(frames):
            sheet.paste(f.resize((480, 270)), (480 * k, 0))
        sheet.save(OUT / f"{i + 1:02d}-{re.sub('[^a-z0-9]+', '-', m['title'].lower())}.png")
    print(f"{'FAIL' if problem else '  ok'} {i + 1:2d} {m['title']}: loaded in {(state['ready'] or t0) - t0:.1f} s {problem}", flush=True)
    return not problem


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    only = {int(x) - 1 for x in args.only.split(",") if x}
    gate = asyncio.Semaphore(5)
    async with async_playwright() as p:
        b = await (p.chromium.connect_over_cdp(f"http://127.0.0.1:{args.cdp}") if args.cdp else p.chromium.launch(channel="chrome", headless=True))

        async def one(i, m):
            async with gate:
                return await play(b, i, m)
        res = await asyncio.gather(*(one(i, m) for i, m in enumerate(CONTENT["movies"]) if not only or i in only))
        await b.close()
    print(f"{sum(res)} of {len(res)} clips play")
    sys.exit(not all(res))


asyncio.run(main())
