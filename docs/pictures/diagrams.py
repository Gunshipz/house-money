"""Draws the three flow diagrams in the README: the evening, how a question pays, and the auction.

    python docs/pictures/diagrams.py

Writes evening.png, question.png and auction.png to docs/screenshots/. The numbers are typed in below: when a rule changes in
app/static/common.js, change it here too. Needs Playwright with Chromium, as the browser tests do.
"""
import html
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parents[2]
FONT = (ROOT / "app/static/art/figtree.woff2").as_uri()
LAKE, WATER, ICE, SNOW, INK, GOLD = "#073b5c", "#52d6d3", "#c8e3e3", "#f0f8f7", "#0c1c2b", "#ffc53d"  # style.css


def box(x, y, w, h, title, lines=(), fill=SNOW, big=20):
    ink = SNOW if fill == LAKE else INK
    ty = y + (h - big - len(lines) * 20) / 2 + big - 3
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{INK}" stroke-width="2.5"/>'
    for i, (text, size, weight) in enumerate([(title, big, 800)] + [(t, 15.5, 500) for t in lines]):
        out += f'<text x="{x + w / 2}" y="{ty + (22 + (i - 1) * 20 if i else 0)}" text-anchor="middle" font-size="{size}" font-weight="{weight}" fill="{ink}">{html.escape(text)}</text>'
    return out


def arrow(*points, label="", at=(0, 0), anchor="middle"):
    line = " ".join(f"{x},{y}" for x, y in points)
    return (f'<polyline points="{line}" fill="none" stroke="{INK}" stroke-width="2.5" marker-end="url(#a)"/>'
            f'<text x="{at[0]}" y="{at[1]}" text-anchor="{anchor}" font-size="15.5" font-weight="800" fill="{LAKE}">{html.escape(label)}</text>')


def evening():
    steps = [("Join", ["name and a bear", "$100 to start"], GOLD), ("Trivia", ["20 questions", "winner's bear turns gold"], SNOW), ("Guess the Movie", ["name it from 10 seconds"], SNOW),
             ("Math Race", ["15 problems", "4 minutes"], SNOW), ("Auction", ["bid on phones", "for real prizes"], LAKE), ("Champion", ["won the most", "in the games"], GOLD)]
    w, gap, top = 184, 30, 20
    xs = [10 + i * (w + gap) for i in range(6)]
    mid = [x + w / 2 for x in xs]
    out = "".join(box(x, top, w, 96, *s) for x, s in zip(xs, steps))
    out += "".join(arrow((xs[i] + w, 68), (xs[i + 1] - 2, 68)) for i in range(5))
    out += box(xs[1], 186, xs[3] + w - xs[1], 64, "Each player's Bear Bucks", ["the balance is always on their phone"], WATER)
    out += "".join(arrow((m, 116), (m, 184), label="+ $", at=(m + 10, 156), anchor="start") for m in mid[1:4])
    out += arrow((mid[0], 116), (mid[0], 218), (xs[1] - 2, 218))
    out += arrow((xs[3] + w, 218), (mid[4], 218), (mid[4], 118), label="pays for bids", at=(mid[4] + 10, 180), anchor="start")
    return 1284, 270, out


def question():
    out = box(10, 20, 200, 92, "Question opens", ["10 seconds", "one tap, locked in"])
    out += arrow((210, 66), (278, 66)) + box(280, 20, 200, 92, "Right answer?", ["everyone finds out", "at once"], LAKE)
    out += arrow((480, 66), (578, 66), label="yes", at=(528, 56)) + box(580, 20, 190, 92, "+ $20", ["however long", "it took"], GOLD, 28)
    out += arrow((770, 66), (888, 66), label="fastest 3", at=(828, 56)) + box(890, 20, 180, 92, "+ $5 more", ["each"], GOLD)
    out += arrow((380, 112), (380, 176), label="no", at=(392, 150), anchor="start") + box(280, 178, 200, 76, "$0", (), ICE)
    out += arrow((675, 112), (675, 176), label="after the last question", at=(687, 150), anchor="start")
    out += box(580, 178, 490, 76, "Round bonus: $150, $100, $50", ["to the three with the most right. Speed only breaks a tie."], GOLD)
    return 1080, 274, out


def auction():
    out = box(10, 40, 210, 92, "Show the prize", ["hold it up for real,", "then tap Start"], LAKE)
    out += arrow((220, 86), (288, 86)) + box(290, 40, 210, 92, "Phones light up", ["20 seconds for", "the first bid"])
    out += arrow((500, 86), (568, 86), label="bid", at=(533, 76)) + box(570, 40, 210, 92, "Can they pay it?", ["and is it higher", "than the last bid?"], LAKE)
    out += arrow((780, 86), (868, 86), label="yes", at=(823, 76)) + box(870, 40, 210, 92, "New high bidder", ["name goes up big,", "clock back to 8 seconds"], GOLD)
    out += arrow((675, 40), (675, 14), (430, 14), (430, 38), label="no: the phone says why", at=(687, 24), anchor="start")
    out += arrow((915, 132), (915, 156), (395, 156), (395, 134), label="someone bids again", at=(650, 176))
    out += arrow((1010, 132), (1010, 222), label="nobody bids", at=(1000, 192), anchor="end") + box(870, 224, 210, 92, "Going once,", ["going twice, on the", "big screen and phones"])
    out += arrow((870, 270), (782, 270), label="time up", at=(827, 260)) + box(570, 224, 210, 92, "Sold", ["the clock decides,", "or a host taps Sell now"], GOLD, 28)
    out += arrow((570, 270), (502, 270)) + box(290, 224, 210, 92, "Winner pays", ["and comes to get", "the prize"], WATER)
    out += arrow((290, 270), (115, 270), (115, 134), label="next prize", at=(127, 206), anchor="start")
    return 1090, 336, out


with sync_playwright() as p:
    browser = p.chromium.launch()
    for draw in (evening, question, auction):
        w, h, body = draw()
        page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2)
        page.goto(ROOT.as_uri())  # a file page may load the font
        page.set_content(f"""<style>@font-face{{font-family:Fig;src:url({FONT});font-weight:300 900}}body{{margin:0;background:{SNOW}}}svg{{display:block;font-family:Fig,Arial,sans-serif}}</style>
            <svg width="{w}" height="{h}"><defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="{INK}"/></marker></defs>{body}</svg>""")
        page.evaluate("document.fonts.load('800 20px Fig').then(() => document.fonts.ready)")
        print(draw.__name__, "font loaded:", page.evaluate("document.fonts.check('800 20px Fig')"))
        page.screenshot(path=str(ROOT / f"docs/screenshots/{draw.__name__}.png"))
    browser.close()
