"""Party games and an auction: phones poll this server once a second; a host's phone moves the game along; a laptop shows the big screen.

All state is one dict in memory, written to data/state.json on every change, so a restart picks up where it stopped.
Every handler is `async def` with no awaits inside the state changes, so requests can't interleave (run ONE worker).
"""
import hashlib
import hmac
import io
import ipaddress
import json
import os
import secrets
import shutil
import socket
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Annotated

import segno
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator

from . import auction as au
from .bears import BEARS, GROUPS
from .content import ADDRESS, CONTENT, MINUTES, NAME
from .titles import TITLES

DATA = Path(os.environ.get("PARTY_DATA", "/app/data"))
KEY = os.environ.get("PARTY_KEY", "").strip()
if not KEY or KEY == "change-me":
    raise SystemExit("The party can't start: choose a host code and put it in .env as PARTY_KEY=yourcode.")
STATIC = Path(__file__).parent / "static"
PAGES = hashlib.md5(b"".join(p.read_bytes() for p in sorted(STATIC.glob("*.*"))) + repr((NAME, ADDRESS, MINUTES, CONTENT)).encode()).hexdigest()[:8]  # phones reload when this changes
LEAD = 4.5       # "Get ready", then 3, 2, 1. Every screen asks once a second, so the first moments differ from phone to phone
CLIP_LEAD = 1.0  # a longer "Get ready" before a movie: the clip plays hidden for 5 seconds, until YouTube's title and buttons are gone
AWAY = 25.0      # a phone silent this long no longer holds up the game
LAG = 5.0        # most network delay we forgive when timing an answer
GRACE = 3.0      # answers sent in time may still arrive this long after the limit
LIMIT = {"warmup": 10, "trivia": 10, "movies": 20, "math": 240}  # seconds to answer; a movie clip takes the first 10
QUIZ = ("warmup", "trivia", "movies")
SCORED = ("trivia", "movies", "math")  # warmup is one practice question: played like trivia, worth nothing
START, RIGHT, FAST, MATH, ROUND = 100, 20, 5, 10, (150, 100, 50)  # dollars: to join, a right answer, extra for the fastest three, a math problem, the best three of a round
REST = 0.8       # seconds between one player's snowballs
THROWS = []      # the latest snowballs, oldest first. Never saved: they are gone in seconds
clock = time.time


def fresh_games():
    games = {g: {"q": -1, "phase": "intro", "opens_at": 0, "answers": {}, "void": []} for g in ("warmup", *SCORED)}
    games["math"]["adj"] = {}  # results a host typed in, replacing what the phone sent
    return games


def load():
    for name in ("state.json", "state.bak"):  # the copy before the last change, in case a power cut damaged the newest
        try:
            s = json.loads((DATA / name).read_text())
            s["games"] = {g: s["games"].get(g, new) for g, new in fresh_games().items()}  # a game since dropped is left behind
            s["players"], g = dict(s["players"]), s["games"].get(s["game"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):  # unreadable, or not a saved party
            continue
        for game in QUIZ:  # someone shortened questions.toml: a round already past the new end starts over
            if s["games"][game]["q"] >= len(CONTENT[game]):
                s["games"][game] = fresh_games()[game]
        if g and s["game"] in QUIZ and g["phase"] == "open" and clock() > g["opens_at"] + LIMIT[s["game"]] - 5:
            g["opens_at"] = clock() + LEAD  # the time ran out while nobody could answer: ask it again. With time left it goes on, so answers on their way still count
        s["games"]["math"].setdefault("adj", {})
        au.wake(s.setdefault("auction", au.new()), clock())
        return s
    return {"game": "lobby", "players": {}, "next_n": 1, "games": fresh_games(), "ready": -1, "replay": 0, "auction": au.new()}


def fresh_title(players):
    """A title nobody has; once there are more guests than titles, any of them."""
    taken = {p.get("title") for p in players.values()}
    return secrets.choice([t for t in TITLES if t not in taken] or TITLES)


S = load()
S.setdefault("removed", {})  # taken off by a host; the same name gets its money back by joining again
S.setdefault("fix", {})  # dollars a host added to or took from one player
S.setdefault("spare", {})  # another phone's ID -> the seat it got by giving its name
S.setdefault("closed", False)  # a host closed the door: nobody new can join
S.setdefault("gold", None)  # the round that decided the golden bear
S.setdefault("secret", secrets.token_hex(16))  # behind the cookie that remembers a host's device
for _p in S["players"].values():
    _p.setdefault("title", fresh_title(S["players"]))
for _p in (*S["players"].values(), *S["removed"].values()):
    _p.setdefault("bear", None)  # the head they play as; None until they choose
seen = {pid: clock() for pid in S["players"]}
pages = {}  # an open host page -> when it last asked
added = {}  # player's ID -> the last dollar change: (dollars, when, the page that made it, pages already told)


def seat(pid):
    """Whose seat a phone's ID opens. A phone let in by name has an ID of its own, so a host can shut out that phone alone."""
    return S["spare"].get(pid, pid)


def newer(pid):
    """The IDs given out for this seat since its first, oldest first."""
    return [i for i, to in S["spare"].items() if to == pid]


def used(phone):
    """A tap or a look from a phone. An older one turning up after a newer one was let in means two phones are really in the seat:
    a guest and somebody pretending to be them, perhaps. It stays marked until a host deals with it, whoever closes their page."""
    pid = seat(phone)
    p, later = S["players"].get(pid), newer(pid)
    if p and later and phone in (pid, *later[:-1]) and p.get("ok") != later[-1] and not p.get("two"):
        p["two"] = True
        save()
    return pid


Seat = Annotated[str, Body(embed=True), AfterValidator(used)]


def shut_out(pid):
    """Only the seat's first phone stays."""
    S["spare"] = {i: to for i, to in S["spare"].items() if to != pid}


def swap(a, b):
    """a takes b's place. On Windows a virus scanner or a sync folder can hold a file for a moment: try again."""
    for wait in (.01, .03, .1, None):
        try:
            return a.replace(b)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def save():
    """Every change goes to disk at once. If the disk refuses, the party plays on from memory."""
    now, tmp = DATA / "state.json", DATA / "state.tmp"
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(S))
        if now.exists():
            swap(now, DATA / "state.bak")
        swap(tmp, now)
    except OSError as e:
        print("NOT SAVED:", e, flush=True)


# ---- money


def math_result(pid):
    """One player's race: the admin's correction if there is one, else what their phone sent."""
    g = S["games"]["math"]
    if pid in g["adj"]:
        return g["adj"][pid]
    a = g["answers"].get(pid)
    return a and {"right": sum(v == p["answer"] for v, p in zip(a["v"], CONTENT["math"])), "done": len(a["v"]), "t": a["t"]}


def counted(game):
    """Questions whose answers may be shown and scored: finished and not thrown out."""
    g = S["games"][game]
    last = g["q"] + (g["phase"] != "open")
    return [q for q in range(last) if q < len(CONTENT[game]) and q not in g["void"]]


def look(p):
    """The picture a player goes by: their head, in gold for whoever won the first round."""
    return "gold/" + p["bear"] if p.get("bear") and p.get("won_gold") else p.get("bear")


def who(p):
    return {"n": p["n"], "name": p["name"], "title": p["title"], "bear": look(p)}


def share_places(rows, key):
    """Number rows already sorted best first. Exact ties share a place."""
    for i, r in enumerate(rows):
        r["place"] = rows[i - 1]["place"] if i and key(rows[i - 1]) == key(r) else i + 1
    return rows


def everyone():
    """Removed players too: what they did still counts, so removing someone moves nobody else's money."""
    return {**S["removed"], **S["players"]}


def right_times(game, q):
    """Who got this question right, and in how many seconds."""
    right = CONTENT[game][q]["answer"]
    return {pid: a["t"] for pid, a in S["games"][game]["answers"].get(str(q), {}).items() if a["c"] == right}


def pay(game, q):
    """What one question pays each player. The fastest three get more, and a tie for third pays all of them."""
    times = right_times(game, q)
    top = sorted(times.values())[:3]
    return {pid: RIGHT + FAST * (t <= top[-1]) for pid, t in times.items()}


def standings(game):
    """Everyone who answered, best first: most right, then least time on right answers (math: finishing time)."""
    people = everyone()
    if game == "math":
        got = {pid: (r["right"], r["t"]) for pid in people if (r := math_result(pid))}
    else:
        answered = set().union(*S["games"][game]["answers"].values())
        right = [right_times(game, q) for q in counted(game)]
        got = {pid: (sum(pid in r for r in right), sum(r.get(pid, 0) for r in right)) for pid in answered}
    rows = [{"pid": pid, **who(people[pid]), "right": n, "t": round(t, 2)} for pid, (n, t) in got.items()]
    rows.sort(key=lambda r: (-r["right"], r["t"], r["n"]))
    return share_places(rows, lambda r: (r["right"], r["t"]))


def over(game):
    """Finished, or cut short: the last question opened was revealed and the hosts have gone on to something else."""
    g = S["games"][game]
    if g["phase"] != "revealed" or S["game"] == game:
        return g["phase"] == "done"
    if S["game"] not in ("lobby", "final"):
        return True
    # the join screen and the final score are something else only once the night has gone further than this round
    return bool(S["auction"]["tried"]) or any(S["games"][other]["q"] >= 0 for other in SCORED if other != game)


def gild():
    """The golden bear goes to whoever won the first round, and exact ties all get it. A round reopened or restarted takes it back."""
    held = S["gold"] if S["gold"] and over(S["gold"]) else None
    game = held or next((g for g in SCORED if over(g) and any(r["right"] for r in standings(g))), None)
    rows = [r for r in standings(game) if r["right"] and r["pid"] in S["players"]] if game else []
    for pid, p in S["players"].items():
        p["won_gold"] = any(r["pid"] == pid and r["place"] == rows[0]["place"] for r in rows)
    if game != S["gold"]:
        S["gold"] = game
        save()


def ranking():
    """Everyone by what they won in the games, whatever they spent, with the prizes they bought. Exact ties share a place."""
    money = paid()
    won = {pid: worth(pid, money) + spent(pid) - START for pid in S["players"]}
    return [{**who(p), "won": won[pid], "place": 1 + sum(w > won[pid] for w in won.values()),
             "prizes": sorted(s["prize"] for s in S["auction"]["sales"] if s["pid"] == pid)}
            for pid, p in sorted(S["players"].items(), key=lambda x: (-won[x[0]], x[1]["n"]))]


def champions(ranks):
    """Whoever is first. Exact ties share the crown; nobody wears it for nothing."""
    first = [r for r in ranks if r["place"] == 1 and r["won"] > 0]
    return {"won": first[0]["won"], "who": [{k: r[k] for k in ("n", "name", "title", "bear")} for r in first]} if first else None


def calm():
    """Waiting, with nothing to answer: snowballs may fly."""
    return S["game"] == "lobby" or S["game"] in S["games"] and S["games"][S["game"]]["phase"] in ("intro", "done")


def earnings(game):
    """Dollars one game has paid, by player. Math and the round bonus pay only once the game is over."""
    done = game in SCORED and over(game)
    if game not in SCORED or (game == "math" and not done):
        return {}
    rows = standings(game)
    if game == "math":
        money = Counter({r["pid"]: MATH * r["right"] for r in rows})
    else:
        money = sum((Counter(pay(game, q)) for q in counted(game)), Counter())
    if done:
        for r in rows:
            if r["right"] and r["place"] <= len(ROUND):
                money[r["pid"]] += ROUND[r["place"] - 1]
    return money


def paid():
    """Every game's earnings, worked out once for a whole list of players."""
    return {g: earnings(g) for g in SCORED}


def spent(pid):
    return au.spent(S["auction"], pid)


def worth(pid, money):
    """The real sum, which a thrown-out question can push below zero."""
    return START + sum(m.get(pid, 0) for m in money.values()) + S["fix"].get(pid, 0) - spent(pid)


def bank(pid, money):
    return max(0, worth(pid, money))


def board(money, game=None):
    """With a game: what it paid, in round order. Without: balances, richest first. money: from paid()."""
    if game:
        got, ranked = money.get(game, {}), standings(game)
        rows = [{**who(r), "score": got.get(r["pid"], 0), "right": r["right"], "place": r["place"]} for r in ranked if r["pid"] in S["players"]]
        answered, last = {r["n"] for r in rows}, len(ranked) + 1
        return rows + [{**who(p), "score": 0, "right": 0, "place": last}
                       for p in sorted(S["players"].values(), key=lambda p: p["n"]) if p["n"] not in answered]
    rows = [{**who(p), "score": bank(pid, money)} for pid, p in S["players"].items()]
    rows.sort(key=lambda r: (-r["score"], r["n"]))
    return share_places(rows, lambda r: r["score"])


def race():
    """Math standings, with how many problems each got through. Private IDs stay here."""
    return [{**{k: v for k, v in r.items() if k != "pid"}, "done": math_result(r["pid"])["done"]}
            for r in standings("math") if r["pid"] in S["players"]]


def fastest():
    g = S["games"][S["game"]]
    rows = [{**who(S["players"][pid]), "t": t} for pid, t in right_times(S["game"], g["q"]).items() if pid in S["players"]]
    return sorted(rows, key=lambda r: r["t"])


# ---- who is still answering

def finished(pid):
    g = S["games"][S["game"]]
    if S["game"] == "math":
        return len(g["answers"].get(pid, {"v": []})["v"]) == len(CONTENT["math"])
    return pid in g["answers"].get(str(g["q"]), {})


def time_up():
    return clock() > S["games"][S["game"]]["opens_at"] + LIMIT[S["game"]] + GRACE


def waiting():
    if time_up():
        return []
    now = clock()
    return [p["name"] for pid, p in S["players"].items() if not finished(pid) and now - seen.get(pid, 0) < AWAY]


def auto_reveal():
    """The answer goes up by itself once everyone here is in, or when time runs out. Every screen asks once a second, so this needs no timer."""
    g = S["games"].get(S["game"])
    if g and g["phase"] == "open" and (time_up() or any(map(finished, S["players"])) and not waiting()):
        g["phase"] = "done" if S["game"] == "math" else "revealed"
        save()


# ---- what each screen is told

def settle():
    """A clock that has run out is acted on before anything else is looked at or changed."""
    if au.settle(S["auction"], clock()):
        au.settle(S["auction"], clock())  # a sale nobody saw has had its time on screen too
        save()


def next_game():
    """What the hosts' main button releases: the rounds, then the auction, then the final score."""
    played = [g for g in S["games"] if S["games"][g]["q"] >= 0]
    left = None if S["auction"]["tried"] else next((g for g in (SCORED if played else S["games"]) if g not in played), None)
    if S["game"] == "auction":
        return left or "final"
    if left or S["game"] == "final":
        return left
    g = S["games"].get(S["game"])
    return "auction" if not g or g["phase"] == "done" else None


def auction_view(money):
    """Money and names only: private IDs stay here."""
    a, people = S["auction"], everyone()
    top = au.high(a)
    bidder = lambda b: {"name": people[b["pid"]]["name"], "bear": look(people[b["pid"]]), "amount": b["amount"]}
    return {"prizes": a["prizes"], "phase": a["phase"], "prize": a["prize"], "next": au.upcoming(a), "again": au.again(a),
            "high": {"n": people[a["bids"][-1]["pid"]]["n"], **bidder(a["bids"][-1])} if a["bids"] else None,
            "last": [bidder(b) for b in a["bids"][-5:-1]][::-1],
            "lowest": au.lowest(a), "jumps": [top + j for j in au.jumps(top)], "closes_at": a["closes_at"], "clock": au.clock(len(a["bids"])),
            "room": sum(bank(pid, money) for pid in S["players"]),
            "sales": [{"prize": s["prize"], **who(people[s["pid"]]), "amount": s["amount"]} for s in a["sales"]]}


def view():
    """The part every screen shares, and what every game has paid so far. Answers appear here only after the reveal."""
    auto_reveal()
    settle()
    gild()
    game, money = S["game"], paid()
    out = {"now": clock(), "game": game, "joined": len(S["players"]), "next_game": next_game(), "gold_up": not S["gold"]}
    if game in ("auction", "final"):
        out["auction"] = auction_view(money)
    if game == "final":
        out["ranking"] = ranking()
        out["champion"] = champions(out["ranking"])
    if calm():
        out["throws"] = [t for t in THROWS if clock() - t["at"] < 4]
    if game not in S["games"]:
        return out, money
    g = S["games"][game]
    out.update(q=g["q"], phase=g["phase"], opens_at=g["opens_at"], total=len(CONTENT[game]), limit=LIMIT[game], gold_round=game == S["gold"])
    if g["phase"] == "open":
        w = waiting()
        out.update(locked_in=sum(finished(pid) for pid in S["players"]), waiting=len(w))
    if game in QUIZ and g["phase"] in ("open", "revealed"):
        item = CONTENT[game][g["q"]]
        out["question"] = {"text": item["text"], "choices": item["choices"]}
        if g["phase"] == "revealed":
            out["question"]["answer"] = item["answer"]
            out["fastest"] = fastest()[:3]
            out["void"] = g["q"] in g["void"]
            picks = [a["c"] for a in g["answers"].get(str(g["q"]), {}).values()]
            out["picks"] = [picks.count(i) for i in range(len(item["choices"]))]
    return out, money


def big_view():
    """Extra detail for the host and the big screen."""
    out, money = view()
    game = S["game"]
    if game in S["games"]:
        out["waiting_names"] = waiting() if out["phase"] == "open" else []
        out["board"] = board(money, game)
        if game == "math":
            out["race"] = race()
    else:
        out["board"] = board(money)
    return out, money


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(au.Refused)
async def refused(request, e):
    return JSONResponse({"detail": str(e)}, 409)


@app.exception_handler(RequestValidationError)
async def unreadable(request, e):
    """In words a page can show. The default reply repeats what was sent, and NaN or half an emoji can't be sent back."""
    return JSONResponse({"detail": "That number can't be used. Check it and try again."}, 422)


@app.middleware("http")
async def no_store(request, call_next):
    r = await call_next(request)
    path = request.url.path  # the bears are over a hundred pictures that don't change during a party
    if getattr(request.state, "host", False) and request.cookies.get("host") != KNOWN:
        r.set_cookie("host", KNOWN, max_age=7 * 86400, httponly=True, samesite="strict")
        save()  # the secret behind it has to outlast a restart
    r.headers["Cache-Control"] = "max-age=3600" if path.startswith("/static/bears/") else "no-cache" if path.startswith("/static") else "no-store"
    return r


MOST_BYTES = 20000  # the largest real message is a finished math sheet


class SmallMessages:
    """Nothing longer is taken in, whatever size it claims: it is counted as it arrives, so one sent in pieces is caught too."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        body, more = b"", True
        while more:
            part = await receive()
            if part["type"] != "http.request":
                return  # the phone hung up
            body, more = body + part.get("body", b""), part.get("more_body", False)
            if len(body) > MOST_BYTES:
                return await JSONResponse({"detail": "Too big"}, 413)(scope, receive, send)
        held = [{"type": "http.request", "body": body, "more_body": False}]

        async def again():
            return held.pop() if held else await receive()
        await self.app(scope, again, send)


app.add_middleware(SmallMessages)


# different wrong codes allowed in WHILE seconds: GUESSES from one address, ALL from everybody. At 50 every 5 minutes all 10,000
# four-digit codes take 16 hours, however many addresses share the work, and one address alone takes over three days
GUESSES, ALL, WHILE = 10, 50, 300
KNOWN = hmac.new(S["secret"].encode(), KEY.encode(), "sha256").hexdigest()
wrong = {}  # (address, wrong code) -> when it was first tried. A page that keeps sending the same old one counts once


def tunnel():
    """Where Cloudflare's tunnel connects from: its container, by the name compose.tunnel.yml gives it."""
    try:
        return socket.gethostbyname("tunnel")
    except OSError:
        return None


def address(request):
    """Who is asking. Through the tunnel every request comes from the tunnel, and Cloudflare names the real sender in a header.
    Anyone else can type that header (port 8000 is open on the home network), so only the tunnel is believed."""
    peer = request.client.host if request.client else ""
    named = request.headers.get("cf-connecting-ip")
    if named and peer == tunnel():
        peer = named
    try:
        if ipaddress.ip_address(peer).version == 6:  # one home or phone holds a whole block of these
            return str(ipaddress.ip_network(peer + "/64", strict=False))
    except ValueError:
        pass
    return peer


def need_key(request: Request):
    """After too many wrong codes an address is no longer listened to, and after far too many only devices already let in are:
    the guessing slows down, the hosts don't."""
    code, now = request.headers.get("x-key", ""), clock()
    for old in [c for c, at in wrong.items() if now - at > WHILE]:
        del wrong[old]
    known = hmac.compare_digest(request.cookies.get("host", "").encode(), KNOWN.encode())
    tried = (address(request), code)
    if not known and tried not in wrong and (len(wrong) >= ALL or sum(who == tried[0] for who, _ in wrong) >= GUESSES):
        raise HTTPException(429, "Too many wrong codes. Wait five minutes, or use a phone that's already in.")
    if not hmac.compare_digest(code.encode(), KEY.encode()):
        if code:
            wrong.setdefault(tried, now)
        raise HTTPException(401, "Wrong code")
    request.state.host = True


# ---- phones

BLANK = "\u115f\u1160\u2800\u3164\uffa0\u034f\U0001d159"  # letters and marks that show as nothing
GLUE = "\u200d" + "".join(map(chr, range(0xfe00, 0xfe10)))  # hold an emoji like a family or a red heart together, and show as nothing between letters


def tidy(name):
    """The name as it will be shown: nothing invisible, no pile of accents climbing out of its line, and never blank."""
    name = name[:200].encode("utf-8", "ignore").decode()  # half an emoji can't be sent back out as JSON
    kept = ""
    for c in unicodedata.normalize("NFC", name):
        before = [unicodedata.category(x) for x in kept[-2:]]
        if c in GLUE:
            drop = not before or before[-1][0] not in "SM"  # only after a symbol
        else:
            drop = c in BLANK or unicodedata.category(c) in ("Cc", "Cf", "Co") and not c.isspace() or unicodedata.category(c) == "Mn" and before == ["Mn", "Mn"]
        kept += "" if drop else c
    name = " ".join(kept.split())[:20].strip("\u200d ")
    # a letter, number, mark of punctuation or symbol: accents and unassigned characters alone show nothing. New emoji are unassigned to an older Python
    if not any(unicodedata.category(c)[0] in "LNPS" or "\U0001f000" <= c <= "\U0001faff" for c in name):
        raise HTTPException(422, "Type a name first")
    return name


def same(a, b):
    """One name typed two ways: "Grandma" comes back as "grand ma" or "Grandma!"."""
    a, b = (("".join(c for c in name if c.isalnum()) or name).casefold() for name in (a, b))
    return a == b


@app.post("/api/join")
async def join(name: str = Body(), key: str = Body("", max_length=40), was: str = Body(""), me: bool = Body(False)):
    """key: made up by the phone for this one join, so sending it again after a lost reply isn't taken for a second Ann.
    was: the ID this phone already has. me: the guest was asked "Is that you?" and said yes."""
    name = tidy(name)
    named = [(pid, p) for group in ("players", "removed") for pid, p in S[group].items() if same(p["name"], name)]
    own = seat(was)
    if own in S["players"]:  # fixing a typo, from the lobby
        if any(pid != own for pid, _ in named):  # a removed player's name too: it is how they get their money back
            raise HTTPException(409, f"Someone is already playing as {name}. Add a last initial.")
        S["players"][own]["name"] = name
        save()
        return {"pid": was}
    if S["closed"] and not any(pid in S["players"] for pid, _ in named):  # nobody new, and nobody a host removed
        raise HTTPException(409, "The hosts have closed the door to new players. Already playing? Type the same name as before. If not, ask a host.")
    for pid, p in named[:1]:  # whoever is playing comes before whoever was removed
        mine = pid == own or bool(key) and p.get("key") == key
        if pid in S["players"] and clock() - seen.get(pid, 0) < AWAY and not mine:
            raise HTTPException(409, f"Someone is already playing as {p['name']}. Add a last initial. If that's you, close the other phone's page and try again in 30 seconds.")
        if p.get("kept") and not mine:
            door = "open the door and " if S["closed"] else ""
            raise HTTPException(409, f"The hosts kept {p['name']} for another phone. Add a last initial. If that's you, ask a host to {door}remove {p['name']}, then join again. The money stays.")
        if not (mine or me):
            return {"ask": p["name"], "title": p["title"], "bear": look(p)}
        if holder(p.get("bear"), but=pid):
            p["bear"] = None  # someone chose it while they were away
        if not mine:  # after a removal too: the first phone's ID is never handed to another
            S["spare"][(new := secrets.token_urlsafe(12))] = pid
        else:
            new = pid
        S["players"][pid] = p
        S["removed"].pop(pid, None)
        seen[pid] = clock()
        save()
        return {"pid": new}
    pid = secrets.token_urlsafe(12)
    S["players"][pid] = {"n": S["next_n"], "name": name, "key": key, "title": fresh_title(S["players"]), "bear": None}
    S["next_n"] += 1
    seen[pid] = clock()
    save()
    return {"pid": pid}


def holder(bear, but=None):
    """The player who has this head, if it isn't `but`."""
    return next((p for pid, p in S["players"].items() if bear and p["bear"] == bear and pid != but), None)


@app.get("/api/bears")
async def bears():
    return GROUPS


@app.post("/api/bear")
async def bear(pid: Seat, bear: str = Body()):
    """One head each: first tap wins, and choosing another gives the old one back."""
    if pid not in S["players"]:
        raise HTTPException(404, "Join first")
    if bear not in BEARS:
        raise HTTPException(422, "Pick one from the list")
    if other := holder(bear, but=pid):
        raise HTTPException(409, f"{other['name']} just took {BEARS[bear]}. Pick another.")
    S["players"][pid]["bear"] = bear
    save()
    return {"ok": True}


@app.post("/api/throw")
async def throw(pid: Seat, n: int = Body()):
    """A snowball at player n. Everyone's can be in the air at once; one player's come at least REST apart."""
    if pid not in S["players"]:
        raise HTTPException(404, "Join first")
    if not calm():
        raise HTTPException(409, "No snowballs during a game.")
    now, me = clock(), S["players"][pid]["n"]
    if n == me or all(p["n"] != n for p in S["players"].values()):
        raise HTTPException(409, "Pick someone else.")
    if any(t["from"] == me and now - t["at"] < REST for t in THROWS):
        raise HTTPException(429, "Still packing the next one.")
    THROWS.append({"id": f"{now:.3f}-{me}", "from": me, "to": n, "at": now})
    del THROWS[:-60]
    seen[pid] = now
    return {"ok": True}


@app.post("/api/title")
async def title(pid: Seat):
    if pid not in S["players"]:
        raise HTTPException(404, "Join first")
    S["players"][pid]["title"] = fresh_title(S["players"])
    save()
    return {"ok": True}


@app.get("/api/state")
async def state(pid: str = ""):
    pid = used(pid)
    (out, money), me = view(), S["players"].get(pid)
    # key and ok would each open the door to another phone's ID
    out["me"], out["pages"] = me and {**{k: v for k, v in me.items() if k not in ("key", "ok")}, "bear": look(me)}, PAGES
    if not me:
        return out
    out["golden"] = me["won_gold"]
    if calm():
        out["crowd"] = [who(p) for p in sorted(S["players"].values(), key=lambda p: p["n"])]
    seen[pid] = clock()
    out["shared"] = bool(me.get("two"))
    out["bank"] = bank(pid, money)
    out["won"] = [{"prize": s["prize"], "amount": s["amount"]} for s in S["auction"]["sales"] if s["pid"] == pid]
    game = S["game"]
    if game in S["games"]:
        a = S["games"][game]["answers"]
        if game == "math":
            out["mine"] = a.get(pid, {"v": []})["v"]
            if out["phase"] == "open":
                out["problems"] = [{"text": x["text"]} for x in CONTENT["math"]]
            if out["phase"] == "done":
                out["race"] = next((r for r in race() if r["n"] == me["n"]), None)
        else:
            m = a.get(str(out["q"]), {}).get(pid)
            out["mine"] = m and m["c"]
            if m and out["phase"] == "revealed":
                out["earned"] = 0 if out["void"] or game not in SCORED else pay(game, out["q"]).get(pid, 0)
    if out.get("phase") != "open":
        out["taken"] = {p["bear"]: p["name"] for other, p in S["players"].items() if other != pid and p["bear"]}
        rows = board(money, game if game in S["games"] else None)
        out["standing"] = next(r for r in rows if r["n"] == me["n"])
    return out


def answer_time(g, t):
    """The phone's own stopwatch, held within what the server saw."""
    server = clock() - g["opens_at"]
    if t != t:  # not a number: JSON allows sending it, but not sending it back
        t = server
    return round(min(max(t, server - LAG, 0), max(server, 0)), 2)


def open_game(pid, game):
    if pid not in S["players"]:
        raise HTTPException(404, "Join first")
    g = S["games"][game]
    if S["game"] != game or g["phase"] != "open" or clock() < g["opens_at"] - 0.5:
        raise HTTPException(409, "This question isn't open")
    if time_up():
        raise HTTPException(409, "Time's up")
    seen[pid] = clock()
    return g


@app.post("/api/answer")
async def answer(pid: Seat, game: str = Body(), q: int = Body(), choice: int = Body(ge=0, le=5), t: float = Body()):
    if game not in QUIZ:
        raise HTTPException(422, "Unknown game")
    g = open_game(pid, game)
    if q != g["q"]:
        raise HTTPException(409, "That question is over")
    g["answers"].setdefault(str(q), {}).setdefault(pid, {"c": choice, "t": answer_time(g, t)})
    save()
    return {"ok": True}


@app.post("/api/math")
async def math(pid: Seat, answers: list[int] = Body(max_length=len(CONTENT["math"])), t: float = Body()):
    g = open_game(pid, "math")
    held = g["answers"].get(pid, {"v": []})["v"]
    if len(answers) > len(held):  # what was sent before is locked: only the new ones are taken
        g["answers"][pid] = {"v": held + answers[len(held):], "t": answer_time(g, t)}
        save()
    return {"ok": True}


@app.post("/api/bid")
async def bid(pid: Seat, prize: int = Body(strict=True, ge=0, le=99999), amount: int = Body(strict=True, ge=0, le=99999)):
    settle()
    if pid not in S["players"]:
        raise HTTPException(404, "Join first")
    seen[pid] = clock()
    au.bid(S["auction"], pid, prize, amount, bank(pid, paid()), clock(), lambda other: everyone()[other]["name"])
    save()
    return {"ok": True}


# ---- the hosts' controls

@app.get("/api/host")
async def host(request: Request, page: str = Query("", max_length=20)):
    """page: made up by each open host page, so the hosts can see how many there are."""
    need_key(request)
    out, money = big_view()
    balances = {r["n"]: r for r in board(money)}
    now = clock()
    if page:
        pages[page] = now
    for old in [p for p, at in pages.items() if now - at > 10]:
        del pages[old]
    out["pages_open"], out["closed"] = len(pages), S["closed"]
    out["players"] = [{**balances[p["n"]], "away": now - seen.get(pid, 0) >= AWAY, "shared": bool(S["players"][pid].get("two")), "scores": {g: money[g].get(pid, 0) for g in SCORED}, "math": math_result(pid)}
                      for pid, p in S["players"].items()]
    if S["game"] in QUIZ and out["phase"] == "revealed":
        answered = S["games"][S["game"]]["answers"].get(str(out["q"]), {})
        out["no_answer"] = [p["name"] for pid, p in S["players"].items() if pid not in answered]
        out["picked"] = [[p["name"] for pid, p in S["players"].items() if pid in answered and answered[pid]["c"] == i]
                         for i in range(len(CONTENT[S["game"]][out["q"]]["choices"]))]
    out["math_done"] = S["games"]["math"]["phase"] == "done"
    out["screen_on"] = now - seen.get("tv", 0) < 10
    if S["game"] in QUIZ:
        g, items = S["games"][S["game"]], CONTENT[S["game"]]
        if "question" in out:
            out["question"] = {**out["question"], "answer": items[g["q"]]["answer"]}
            out["fastest"] = fastest()
        if S["game"] == "movies":
            out["clip_ready"] = S["ready"] == clip_q()
    if S["game"] == "math":
        out["problems"] = CONTENT["math"]
    return out


@app.post("/api/host/act")
async def act(request: Request, action: str = Body(), game: str = Body(""), n: int | None = Body(None, strict=True, ge=0, le=99999),
              force: bool = Body(False), on: str = Body("")):
    """on: game|q|phase (in the auction: auction|prize|phase) as the host saw it, so a tap meant for one can't land on the next."""
    need_key(request)
    settle()
    g, a = S["games"].get(S["game"]), S["auction"]
    here = f"{S['game']}|{g['q']}|{g['phase']}" if g else f"auction|{a['prize']}|{a['phase']}" if S["game"] == "auction" else S["game"]
    # A sale or a pass leaves the screen by itself, and the host's page hears up to a second late: starting or finishing means the same
    # before and after. An undone sale leaves no sale behind, so a tap that saw it sold is still refused.
    shown = f"auction|{a['prize']}|{'sold' if a['prize'] in au.sold(a) else 'passed'}"
    late = action in ("start", "finish") and a["phase"] == "between" and on == shown
    if on and on != here and not late:
        raise HTTPException(409, "The game had already moved on, so nothing changed.")
    if a["tried"] and (action in ("restart", "void", "count") or action == "game" and game in S["games"]):
        raise HTTPException(409, "Clear the auction first.")
    if action in ("rules", "start", "sell", "cancel", "finish") and S["game"] != "auction":
        raise HTTPException(409, "Open the auction first.")
    if a["phase"] == "open" and (action == "finish" or action == "game" and game != "auction"):
        raise HTTPException(409, "Bidding is still open.")
    if action in ("restart", "reset", "empty", "clear"):  # a wrong tap can be undone by hand
        try:
            shutil.copy(DATA / "state.json", DATA / f"before-{action}-{int(clock())}.json")
        except OSError:
            pass
    if action == "game":
        if game not in (*S["games"], "lobby", "auction", "final"):
            raise HTTPException(422, "Unknown game")
        S["game"] = game
    elif action == "next":
        if not g or g["phase"] in ("open", "done"):
            raise HTTPException(409, "Reveal this one first")
        if S["game"] in QUIZ and g["q"] + 1 >= len(CONTENT[S["game"]]):
            g["phase"] = "done"
        else:
            g.update(q=g["q"] + 1, phase="open", opens_at=clock() + LEAD + CLIP_LEAD * (S["game"] == "movies"))
    elif action == "reveal":
        if not g or g["phase"] != "open":
            raise HTTPException(409, "Nothing to reveal")
        if (w := waiting()) and not force:
            raise HTTPException(409, "Still answering: " + ", ".join(w))
        g["phase"] = "done" if S["game"] == "math" else "revealed"
    elif action in ("void", "count"):  # two words, not a switch: two hosts tapping together must not undo each other
        if not g or g["phase"] != "revealed":
            raise HTTPException(409, "Reveal it first")
        g["void"] = [q for q in g["void"] if q != g["q"]] + [g["q"]] * (action == "void")
    elif action == "replay":
        S["replay"] += 1
    elif action == "kick":
        for pid in [pid for pid, p in S["players"].items() if p["n"] == n]:
            S["removed"][pid] = S["players"].pop(pid)
            for mark in ("kept", "two", "ok"):
                S["removed"][pid].pop(mark, None)
            shut_out(pid)
            if a["phase"] == "open" and a["bids"] and a["bids"][-1]["pid"] == pid:
                au.cancel(a, clock())  # nobody pays
    elif action == "keep":
        for pid in [pid for pid, p in S["players"].items() if p["n"] == n]:
            shut_out(pid)
            S["players"][pid].pop("two", None)
            S["players"][pid]["kept"] = True  # and nobody else gets in by knowing the name
    elif action == "dismiss":  # both phones are the guest's own: say no more until another is let in
        for pid in [pid for pid, p in S["players"].items() if p["n"] == n and newer(pid)]:
            S["players"][pid].pop("two", None)
            S["players"][pid]["ok"] = newer(pid)[-1]
    elif action in ("close", "open"):  # the door: two words, like void and count
        S["closed"] = action == "close"
    elif action == "restart":
        game = game or S["game"]
        if game not in S["games"]:
            raise HTTPException(409, "Pick a game first")
        S["games"][game] = fresh_games()[game]
    elif action in ("reset", "empty"):
        S.update(game="lobby", games=fresh_games(), fix={}, auction=au.new())
        if action == "empty":
            S["players"], S["removed"], S["spare"], S["closed"] = {}, {}, {}, False
    elif action == "prizes":
        au.set_prizes(a, n)
    elif action == "rules":
        au.show_rules(a)
    elif action == "start":
        # once a prize has started the rounds are locked, so an open one could never be finished and paid
        if not a["tried"] and (busy := next((x for x in SCORED if S["games"][x]["phase"] == "open"), None)):
            last = f"Reveal the last {'movie' if busy == 'movies' else busy} question first."
            raise HTTPException(409, "Finish the math race first." if busy == "math" else last)
        au.start(a, n, clock())
    elif action == "sell":
        au.sell(a, clock())
    elif action == "cancel":
        au.cancel(a, clock())
    elif action == "undo":
        au.undo(a, n)
    elif action == "clear":
        S["auction"] = au.new()
    elif action == "finish":
        S["game"] = "final"
    else:
        raise HTTPException(422, "Unknown action")
    save()
    return {"ok": True}


@app.post("/api/host/edit")
async def edit(request: Request, n: int = Body(), name: str = Body(), money: int = Body(0, strict=True, ge=-99999, le=99999),
               right: int | None = Body(None, ge=0, le=len(CONTENT["math"])), t: float | None = Body(None, ge=0, le=3600), page: str = Body("", max_length=20)):
    """Correct one player. money is dollars to add to the balance, so a question revealed meanwhile isn't lost; right and t replace the math result.
    page: made up by each open Players page. Two hosts fixing one complaint add it once: the second is told, and saving again adds it anyway."""
    need_key(request)
    settle()
    pid = next((pid for pid, p in S["players"].items() if p["n"] == n), None)
    if not pid:
        raise HTTPException(404, "That player was removed")
    name = tidy(name)
    if any(same(p["name"], name) for other, p in everyone().items() if other != pid):
        if any(same(p["name"], name) for p in S["removed"].values()):
            raise HTTPException(409, f"You removed {name} earlier. They get that name and their money back by joining again.")
        raise HTTPException(409, f"Someone else is already playing as {name}")
    if (right is None) != (t is None):
        raise HTTPException(422, "Math needs both the number right and the time")
    if right is not None and S["games"]["math"]["phase"] != "done":
        raise HTTPException(409, "Finish the math race first")
    if right is not None and S["auction"]["tried"]:
        raise HTTPException(409, "Clear the auction first.")
    last = added.get(pid)
    if money and last and money == last[0] and clock() - last[1] < 10 and page != last[2] and page not in last[3]:
        last[3].add(page)
        raise HTTPException(409, "Already added on another phone. To add it a second time, tap Save again.")
    player, a = S["players"][pid], S["auction"]
    math, before = S["games"]["math"], worth(pid, paid())
    kept = math["adj"]
    if right is not None:
        math["adj"] = {**kept, pid: {"right": right, "done": len(CONTENT["math"]), "t": t}}
    now = worth(pid, paid())  # with the new math result, before the dollars
    held = au.high(a) if a["phase"] == "open" and a["bids"] and a["bids"][-1]["pid"] == pid else 0
    if now + money < min(before, held):  # only what takes money away: a rename or top-up is fine for someone already short
        math["adj"] = kept
        if held:
            raise HTTPException(409, f"{player['name']} is bidding ${held:,}, so no more than ${before - held:,} can come off.")
        raise HTTPException(409, f"A balance can't go below zero. {player['name']} has ${max(0, before)}.")
    player["name"] = name
    short = -min(0, before) if money > 0 else 0  # they show $0, so all of a top-up has to show; before, so a math cut saved with it stays
    S["fix"][pid] = S["fix"].get(pid, 0) + money + short
    if money:
        added[pid] = (money, clock(), page, set())
    save()
    return {"ok": True}


@app.get("/api/key")
async def answer_key(request: Request):
    need_key(request)
    return CONTENT


# ---- big screen

def clip_q():
    """The clip the big screen should have loaded: the one playing, or the next one once this is revealed."""
    g = S["games"]["movies"]
    return min(g["q"] + (g["phase"] != "open"), len(CONTENT["movies"]) - 1)


@app.get("/api/tv")
async def tv(request: Request):
    need_key(request)
    seen["tv"] = clock()
    out, _ = big_view()
    if S["game"] == "movies":
        m = CONTENT["movies"][clip_q()]
        out["clip"] = {"q": clip_q(), "video": m["video"], "start": m["start"], "end": m["end"], "replay": S["replay"]}
    return out


@app.post("/api/tv/ready")
async def tv_ready(request: Request, q: int = Body(embed=True)):
    need_key(request)
    S["ready"] = q
    return {"ok": True}


# ---- pages

def page(path, file):
    app.get(path)(lambda: FileResponse(STATIC / file))


def join_address(request):
    """What guests type. Not set in party.toml: whatever this page was opened with."""
    return ADDRESS or f"{request.url.scheme}://{request.url.netloc}"


@app.get("/party.js")
async def party(request: Request):
    count = {g: len(CONTENT[g]) for g in ("trivia", "movies")}
    site = join_address(request).split("://")[1]
    values = {"PARTY": NAME, "SITE": site, "MINUTES": MINUTES, "COUNT": count}
    return Response("".join(f"var {k} = {json.dumps(v)};\n" for k, v in values.items()), media_type="text/javascript")


@app.get("/qr.svg")
async def qr(request: Request):
    out = io.BytesIO()
    segno.make(join_address(request), error="m").save(out, kind="svg", scale=10, border=2)
    return Response(out.getvalue(), media_type="image/svg+xml")


page("/", "index.html")
page("/host", "host.html")
page("/screen", "screen.html")
page("/key", "key.html")
page("/admin", "admin.html")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
