"""People trying to break the party from the API, against throwaway local servers. No browsers.

    python e2e/attacks.py                  every case (about four minutes)
    python e2e/attacks.py lobby seat guess only those cases

A FAIL is a hole that was made to happen. "info" lines are measurements, mostly of things that are a judgment call.
Uses ports 8950 to 8959. Takeover cases shorten the 25 s silence to a few seconds. Every case starts its own server with its own empty data folder; server errors are kept and counted."""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import asyncio
import hmac
import http.client
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT, KEY = Path(__file__).parent.parent, "1225"
NOWIN = 0x08000000 if os.name == "nt" else 0
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT))
bad = []


def check(what, ok, detail=""):
    print("  ok  " if ok else "  FAIL", what, "" if ok else detail, flush=True)
    if not ok:
        bad.append(what)


def info(*words):
    print("  info", *words, flush=True)


class Server:
    """The real app, unchanged unless `tweak` says so."""
    n = 0

    def __init__(self, tweak="", data=None, key=KEY):
        self.port = 8950 + Server.n % 10
        Server.n += 1
        self.data = Path(data or tempfile.mkdtemp())
        self.log = self.data / f"server-{Server.n}.log"
        self.B = f"http://127.0.0.1:{self.port}"
        self.proc = subprocess.Popen(
            [sys.executable, "-c", f"import app.main as m, uvicorn\n{tweak}\nuvicorn.run(m.app, port={self.port}, log_level='warning', access_log=False, timeout_keep_alive=120)"],
            cwd=ROOT, env={**os.environ, "PARTY_KEY": key, "PARTY_DATA": str(self.data)}, stdout=self.log.open("w"), stderr=subprocess.STDOUT, creationflags=NOWIN)
        self.c = httpx.Client(base_url=self.B, headers={"X-Key": key}, timeout=60)
        for _ in range(100):
            try:
                self.c.get("/api/bears")
                return
            except httpx.TransportError:
                time.sleep(.1)
        raise SystemExit("server did not start:\n" + self.log.read_text())

    def stop(self):
        self.proc.terminate()
        self.proc.wait()
        self.c.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        errors = self.log.read_text(errors="replace")
        self.stop()
        if "Traceback" in errors:
            check("no server errors", False, errors[-1500:])

    def post(self, path, **body):
        return self.c.post(path, json=body)

    def join(self, name, **kw):
        return self.post("/api/join", name=name, **kw).json()["pid"]

    def state(self, pid=""):
        return self.c.get("/api/state", params={"pid": pid}).json()

    def host(self):
        return self.c.get("/api/host").json()

    def act(self, action, **kw):
        r = self.post("/api/host/act", action=action, **kw)
        assert r.status_code == 200, (action, r.text)

    def reveal(self):
        if self.state()["phase"] == "open":
            self.act("reveal", force=True)

    def opened(self, game):
        """Open this game's next question and wait out the countdown."""
        self.act("game", game=game)
        self.act("next")
        s = self.state()
        time.sleep(max(0, s["opens_at"] - s["now"]) + .05)
        return self.state()

    def answer(self, pid, choice, t=1.0, game="trivia", q=None):
        return self.post("/api/answer", pid=pid, game=game, q=self.state()["q"] if q is None else q, choice=choice, t=t)

    def bank(self, pid):
        return self.state(pid)["bank"]

    def auction(self, prizes=5):
        self.act("game", game="auction")
        self.act("prizes", n=prizes)
        self.act("rules")

    def bid(self, pid, amount, prize=1):
        return self.post("/api/bid", pid=pid, prize=prize, amount=amount)


def right(game, q=0):
    from app.content import CONTENT
    return CONTENT[game][q]["answer"]


def sheet():
    """The right answers to the whole math race."""
    from app.content import CONTENT
    return [q["answer"] for q in CONTENT["math"]]


def ms(s, path, pid=None, times=15):
    """Median milliseconds and reply size in KB."""
    took = []
    for _ in range(times):
        t = time.perf_counter()
        r = s.c.get(path, params={"pid": pid} if pid else None)
        took.append((time.perf_counter() - t) * 1000)
    return f"{sorted(took)[times // 2]:.0f} ms {len(r.content) / 1024:.1f} KB"



def case_lobby():
    """A lobby filled with made-up players."""
    from app.bears import BEARS
    with Server("m.LEAD = 1; m.LIMIT.update(math=240)") as s:
        real = {f"Real{i}": s.join(f"Real{i}") for i in range(11)}
        for pid, b in zip(real.values(), BEARS):
            s.post("/api/bear", pid=pid, bear=b)
        first = next(iter(real.values()))
        fakes, made, start = [], 0, time.time()
        for total in (0, 60, 500):
            while made < total:
                fakes.append(s.join(f"Fake{made}"))
                made += 1
            info(f"{total} fakes: phone /api/state {ms(s, '/api/state', first)} | /api/host {ms(s, '/api/host')} | /api/tv {ms(s, '/api/tv')}"
                 f" | state.json {(s.data / 'state.json').stat().st_size / 1024:.0f} KB")
        info(f"500 joins from one script, one at a time, took {time.time() - start:.0f} s")
        info(f"no limit set: {s.state()['joined']} joined")
        free = [b for b in list(BEARS)[11:]]
        for pid, b in zip(fakes, free):
            s.post("/api/bear", pid=pid, bear=b)
        late = s.join("Latecomer")
        left = [b for b in BEARS if b not in s.state(late)["taken"]]
        info(f"with no limit, bears left for a late guest after the fakes took them: {len(left)} of {len(BEARS)}")

        # clearing: the admin page is Edit, Remove, Tap again for each one
        t = time.time()
        for p in s.host()["players"]:
            if p["name"].startswith("Fake"):
                s.act("kick", n=p["n"])
        info(f"removing 500 fakes one call each took {time.time() - t:.0f} s of server time; by hand it is 3 taps each, so 180 taps for 60")
        keep = s.state(first)
        check("real players keep seat, money and bear while fakes are removed", keep["me"]["name"] == "Real0" and keep["bank"] == 100 and keep["me"]["bear"], keep["me"])
        back = s.post("/api/join", name="Fake0", me=True).json()
        info("door open: a removed fake comes straight back:", "pid" in back)
        s.act("close")
        for p in s.host()["players"]:
            if p["name"] == "Fake0":
                s.act("kick", n=p["n"])
        check("door closed: a removed fake stays out", s.post("/api/join", name="Fake0", me=True).status_code == 409)
        check("door closed: no new fake", s.post("/api/join", name="Fresh").status_code == 409)
        check("door closed: a real player can still get back in", "closed the door" not in s.post("/api/join", name="Real1").text)
        s.act("empty")
        check("'Start over with nobody joined' also removes the real players", s.state(first)["me"] is None)


def case_reveal():
    """What fakes do to the auto-reveal."""
    with Server("m.LEAD = 1") as s:
        real = [s.join(f"Real{i}") for i in range(3)]
        fakes = [s.join(f"Fake{i}") for i in range(60)]
        time.sleep(26)
        for keeps_polling in (False, True):
            s.opened("math")
            if keeps_polling:
                for f in fakes:
                    s.state(f)
            for pid in real:
                s.post("/api/math", pid=pid, answers=[0] * 15, t=1)
            h = s.host()
            info(f"math race, 3 real finished, 60 fakes {'polling' if keeps_polling else 'silent'}: phase {h['phase']}, host button waits on {h.get('waiting', 0)}")
            if not keeps_polling:
                check("race ends when every real player is done (silent fakes)", h["phase"] == "done", h["phase"])
            else:
                info("no limit set: polling fakes hold the race until the host forces it or time is up")
            s.reveal()
            s.act("restart", game="math")
        answered = s.join("Quiet0")  # a fake that answers takes round places from real players, and removal does not give them back
        s.opened("trivia")
        s.answer(answered, right("trivia"), t=0)
        s.reveal()
        info("a fake that answered right was paid", f"${s.bank(answered) - 100}")



SHORT = "m.LEAD = 1; m.AWAY = 3"  # the same rules with a 3 s silence instead of 25, so takeovers don't take all night


def take(s, name, **kw):
    """Another phone says it is `name`, whose phone has been quiet long enough."""
    time.sleep(3.3)
    return s.post("/api/join", name=name, me=True, **kw).json().get("pid")


def case_seat():
    """Take a sibling's seat while their phone is locked."""
    with Server("m.LEAD = 1") as s:
        owner = s.join("Tessa", key="tessas-own-key")
        r = s.post("/api/join", name="tessa", me=True)
        check("an active seat cannot be taken", r.status_code == 409, r.text)
        time.sleep(26)
        thief = s.post("/api/join", name="tessa", me=True).json().get("pid")
        check("after 26 s the second phone gets an ID of its own", thief and thief != owner, thief)
        s.state(owner)  # the warning needs both phones to have asked for news
        check("both phones are told", s.state(thief)["shared"] and s.state(owner)["shared"] and s.host()["players"][0]["shared"])
        s.act("keep", n=1)
        check("keep the first phone: the second is out", s.state(thief)["me"] is None and s.state(owner)["me"]["name"] == "Tessa")
        for path, body in (("bear", {"bear": "shark"}), ("title", {}), ("throw", {"n": 1}), ("bid", {"prize": 1, "amount": 10}),
                           ("answer", {"game": "trivia", "q": 0, "choice": 0, "t": 1}), ("math", {"answers": [1], "t": 1})):
            r = s.post("/api/" + path, pid=thief, **body)
            check(f"the shut-out ID cannot use /api/{path}", r.status_code in (404, 409), r.status_code)
        time.sleep(26)
        r = s.post("/api/join", name="tessa", me=True)
        check("a kept name is refused to another phone", r.status_code == 409, r.text)
        s.act("kick", n=1)
        check("after removal the kept name can join again", s.post("/api/join", name="Tessa", me=True).status_code == 200)


def case_holes():
    """Ways past the second-phone ID and the keep button."""
    with Server(SHORT) as s:
        owner = s.join("Tessa", key="tessas-own-key")
        spare = take(s, "Tessa")
        key = s.state(spare)["me"].get("key")
        check("a second phone is not told the first phone's join key", not key, "/api/state?pid=<second ID> shows me.key")
        if key:
            got = s.post("/api/join", name="Tessa", key=key).json().get("pid")
            check("that key does not fetch the first phone's secret ID", got != owner, "POST /api/join {name, key} returned the owner's own ID, with no 25 s wait")
            s.act("keep", n=1)
            got = s.post("/api/join", name="Tessa", key=key).json().get("pid")
            check("'Keep the first phone' survives it", got != owner or s.state(got)["me"] is None, "the thief is back on the owner's ID; no button can tell them apart")

    with Server(SHORT) as s:
        owner = s.join("Tessa")
        spare = take(s, "Tessa")
        s.act("kick", n=1)
        check("remove shuts out the second ID", s.state(spare)["me"] is None)
        got = s.post("/api/join", name="Tessa", me=True).json().get("pid")  # the troublemaker is quicker than the owner
        check("first to retype a removed name does not get the old secret ID", got != owner, "they get the owner's own ID")
        mine = s.state(owner)["shared"]  # the owner's phone, still open, asks for news
        check("and the hosts and both phones can still tell", got != owner and mine and s.state(got)["shared"] and s.host()["players"][0]["shared"],
              "owner's page and the troublemaker's use one ID: no warning, no keep button")

    with Server(SHORT) as s:
        owner = s.join("Tessa")
        s.auction()
        spare = take(s, "Tessa")  # a script that never asks for /api/state
        s.act("start", n=1)
        r = s.bid(spare, 100)
        seen = s.state(owner)
        check("a second ID that only sends taps is still noticed", r.status_code != 200 or seen["shared"], "bid taken; owner's page and hosts show no warning")
        s.act("sell")

    with Server(SHORT) as s:
        owner = s.join("Tessa")
        spare = take(s, "Tessa")
        s.state(spare)
        time.sleep(3.3)
        told = s.state(owner)["shared"], s.host()["players"][0]["shared"]
        check("thief closes the page before the owner looks again: owner and hosts are still told", all(told), told)
        s.act("dismiss", n=1)
        check("'Both are theirs' clears it and it stays cleared", not s.state(owner)["shared"] and not s.host()["players"][0]["shared"])

    with Server(SHORT) as s:
        s.join("Tessa")
        spare = take(s, "Tessa")
        data = s.data
    with Server(SHORT, data=data) as t:
        check("a second ID still works after a restart", t.state(spare)["me"] is not None)
        t.act("kick", n=1)
        data = t.data
    with Server(SHORT, data=data) as t:
        check("a removed second ID stays dead after a restart", t.state(spare)["me"] is None)
        t.post("/api/join", name="Tessa", me=True)
        check("and after the name rejoins", t.state(spare)["me"] is None)
        spare2 = take(t, "Tessa")
        t.act("empty")
        t.join("Tessa")
        check("'Start over' kills second IDs", t.state(spare2)["me"] is None)

    with Server(SHORT) as s:
        s.join("Tessa")
        take(s, "Tessa")
        s.act("close")
        s.act("keep", n=1)
        time.sleep(3.3)
        said = s.post("/api/join", name="Tessa", me=True).json().get("detail", "")
        check("with the door closed, the kept message says to open it first", "open the door" in said, said)
        s.act("open")
        s.act("kick", n=1)
        r = s.post("/api/join", name="Tessa", me=True)
        check("and following it works", r.status_code == 200, r.text)

    with Server("m.AWAY = 0.2") as s:
        for i in range(11):
            s.join(f"P{i}")
        start = time.time()
        for _ in range(20):
            time.sleep(.25)
            for i in range(11):
                s.post("/api/join", name=f"P{i}", me=True)
        saved = json.loads((s.data / "state.json").read_text())
        info(f"220 takeovers: {len(saved['spare'])} spare IDs, state.json {(s.data / 'state.json').stat().st_size / 1024:.0f} KB, /api/host {ms(s, '/api/host')}."
             f" At the real 25 s silence that is at most {11 * 3600 // 25:,} an hour for 11 seats")



async def fire(port, request, count, conns, statuses):
    """Keep-alive requests over raw sockets, so the client is not what gets measured."""
    async def one():
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        for _ in range(count // conns):
            writer.write(request)
            head = await reader.readuntil(b"\r\n\r\n")
            size = int(head.lower().split(b"content-length:")[1].split(b"\r\n")[0])
            await reader.readexactly(size)
            statuses[head[9:12]] = statuses.get(head[9:12], 0) + 1
        writer.close()
    await asyncio.gather(*(one() for _ in range(conns)))


def cookie_for(code):
    """The formula is in app/main.py. The GitHub repository is private, so this takes someone who has seen the source."""
    return hmac.new(code.encode(), b"this device has typed the host code", "sha256").hexdigest()


def case_guess():
    """Guessing the host code past the limit."""
    paths = [("get", "/api/host"), ("get", "/api/key"), ("get", "/api/tv"), ("post", "/api/tv/ready"), ("post", "/api/host/act"), ("post", "/api/host/edit")]
    body = {"/api/tv/ready": {"q": 0}, "/api/host/act": {"action": "replay"}, "/api/host/edit": {"n": 1, "name": "x"}}
    look = lambda s, code, path="/api/host", how="get", **headers: httpx.request(how, s.B + path, json=body.get(path), headers={"X-Key": code, **headers}).status_code
    with Server("m.WHILE = 30", key="8642") as s:
        host = httpx.Client(base_url=s.B, headers={"X-Key": "8642"})
        check("a host signs in and is remembered", host.get("/api/host").status_code == 200 and "host" in host.cookies)
        got = [look(s, f"{i:04d}") for i in range(12)]
        check("10 wrong codes, then refused", got == [401] * 10 + [429] * 2, got)
        for how, path in paths:
            check(f"{path}: the right code from a stranger looks like any other while limited", look(s, "8642", path, how) == 429)
        check("a remembered host is untouched", host.get("/api/host").status_code == 200)
        for what, code, headers in (("spaces round the code", "  8642  ", {}), ("a long code", "8642" + "0" * 5000, {}), ("the page parameter", "8642", {}),
                                    ("a made-up cookie", "8642", {"Cookie": "host=1"}), ("two cookies", "8642", {"Cookie": "host=; host=x"})):
            c = http.client.HTTPConnection("127.0.0.1", s.port)  # httpx will not send spaces round a header
            c.request("GET", "/api/host?page=abc" if what == "the page parameter" else "/api/host", headers={"X-Key": code, **headers})
            r = c.getresponse().status
            c.close()
            check(f"no way past with {what}", r == 429, r)
        for i in range(20):
            r = look(s, "8642", **{"CF-Connecting-IP": f"203.0.113.{i}"})
            if r != 429:
                break
        check("a made-up sender address is not believed when it isn't from the tunnel", r == 429, r)
        with httpx.Client(base_url=s.B) as c:
            start, found = time.time(), None
            for i in range(10000):
                code = f"{i:04d}"
                if c.get("/api/host", headers={"X-Key": code, "Cookie": "host=" + cookie_for(code)}).status_code == 200:
                    found = code
                    break
        check("a cookie worked out from the guess does not get round the limit", not found,
              f"found {found} after {int(found or 0) + 1} tries in {time.time() - start:.0f} s while the limit was in force")
        time.sleep(31)
        check("the limit ends after its window", look(s, "8642") == 200)
    with Server() as s:
        seen, t = {}, time.time()
        for i in range(300):
            r = look(s, f"x{i}")
            seen[r] = seen.get(r, 0) + 1
        check("300 different guesses: only 10 are ever tested", seen == {401: 10, 429: 290}, seen)
    s = Server()
    host = httpx.Client(base_url=s.B, headers={"X-Key": KEY})
    host.get("/api/host")
    data, old = s.data, dict(host.cookies)
    s.stop()
    with Server(data=data, key="86420975") as t:
        host = httpx.Client(base_url=t.B, headers={"X-Key": "86420975"}, cookies=old)
        host.get("/api/host")
        for i in range(10):
            look(t, f"y{i}")
        r = host.get("/api/host").status_code
        check("after the code is changed, a host who signs in again is remembered again", r == 200,
              f"{r}: the old cookie is never replaced, so this phone counts as a stranger for 7 days")


def case_addresses():
    """One stranger's wrong codes against another address. The server is told this machine is the tunnel."""
    with Server("m.tunnel = lambda: '127.0.0.1'") as s:
        look = lambda code, ip: httpx.get(s.B + "/api/host", headers={"X-Key": code, "CF-Connecting-IP": ip}).status_code
        got = [look(f"{i:04d}", "203.0.113.9") for i in range(12)]
        check("one address gets 10 guesses", got == [401] * 10 + [429] * 2, got)
        check("a host's new device elsewhere still gets in", look(KEY, "198.51.100.7") == 200)
        got = [look(f"{i:04d}", f"203.0.113.{100 + i // 10}") for i in range(10, 60)]
        check("all addresses together get 50", got == [401] * 40 + [429] * 10, (got.count(401), got.count(429)))
        info("with 5 addresses guessing, a device that has never signed in gets:", look(KEY, "198.51.100.8"))


def case_newcode():
    """The only way to lock out someone who read the code."""
    s = Server()
    pid = s.join("Ann")
    mine = s.c.get("/api/host?page=second").json()["pages_open"]
    for path in ("/api/host", "/api/key", "/api/tv"):  # the answers page, the big screen, or a script
        s.c.get(path)
    now = s.c.get("/api/host?page=second").json()["pages_open"]
    info(f"not counted: /key, /screen and a script using the code leave the count at {now} (was {mine})")
    check("another host page is counted", s.c.get("/api/host?page=other").json()["pages_open"] == 2)
    counts = [s.c.get(f"/api/host?page=tab{i}").json()["pages_open"] for i in range(3)]
    info("moving from Run to Players to More makes a new page each time and the old one still counts for 10 s:", counts)
    r = s.post("/api/host/act", action="empty")  # what an intruder with the code can do
    kept = list(s.data.glob("before-empty-*.json"))
    info("intruder with the code emptied the game:", r.status_code, "| backup left in data/:", bool(kept), "| no page shows who did it")
    s.stop()
    (s.data / "state.json").write_text(kept[0].read_text())
    with Server(data=s.data, key="86420975") as t:
        check("after a restart with a new code the old one is refused", t.c.get("/api/host", headers={"X-Key": KEY}).status_code == 401)
        check("the new code works and the backup restores everyone", t.host()["joined"] == 1 and t.state(pid)["me"]["name"] == "Ann")



def case_secrets():
    """What reaches a phone."""
    from app.content import CONTENT
    with Server("m.LEAD = 2") as s:
        for path in ("/api/host", "/api/tv", "/api/key"):
            check(f"{path} without the code", httpx.get(s.B + path).status_code == 401)
        files = ["/", "/host", "/admin", "/key", "/screen"] + ["/static/" + p.name for p in (ROOT / "app" / "static").glob("*.*")]
        served = "".join(httpx.get(s.B + f).text for f in files)
        words = [x["text"] for g in CONTENT.values() for x in g]
        check("no question or math problem is inside any page or script", not [w for w in words if w in served], [w for w in words if w in served][:3])
        ann, bob = s.join("Ann"), s.join("Bob")
        seen_by_ann = []

        def look():
            out = s.state(ann)
            seen_by_ann.append(json.dumps(out))
            return out

        for game in ("trivia", "movies"):
            s.act("game", game=game)
            s.act("next")
            early = look()
            wait = early["opens_at"] - early["now"]
            if "question" in early and wait > 0:
                info(f"{game}: the question and choices reach phones {wait:.1f} s before it opens (hidden by the page, readable with browser tools)")
            check(f"{game}: no answer or clip before the reveal", "answer" not in early.get("question", {}) and "clip" not in early and "picks" not in early, early)
            time.sleep(max(0, wait) + .05)
            q = early["q"]
            s.answer(ann, right(game, q), game=game)
            s.answer(bob, (right(game, q) + 1) % 4, game=game)
            strip = lambda o: {k: v for k, v in o.items() if k not in ("now", "me", "mine")}
            a, b = strip(look()), strip(s.state(bob))
            if a["phase"] == "open":
                check(f"{game}: a right and a wrong answerer are told the same thing until the reveal", a == b, set(map(str, a.items())) ^ set(map(str, b.items())))
            tv = s.c.get("/api/tv").json()
            check(f"{game}: the big screen has no answer while open", tv["phase"] != "open" or "answer" not in tv["question"])
        s.opened("math")
        check("math: phones get the problems without answers", all(set(p) == {"text"} for p in look()["problems"]))
        s.reveal()
        s.auction()
        s.act("start", n=1)
        s.bid(bob, 10)
        s.post("/api/throw", pid=bob, n=1)
        look()
        s.act("cancel")
        s.act("finish")
        look()
        check("another player's ID is in none of a phone's replies", not [r for r in seen_by_ann if bob in r])
        time.sleep(26)
        got = s.post("/api/join", name="Bob", me=True).json()
        check("a phone cannot ask for another player's ID by name", got.get("pid") != bob, "POST /api/join {name, me: true} returns it once they are quiet for 25 s")



def case_clock():
    """A lie about how long the answer took."""
    with Server("m.LEAD = 1") as s:
        names = ["A", "B", "C", "Cheat"]
        ids = {n: s.join(n) for n in names}
        s.opened("trivia")
        opens = s.state()["opens_at"]
        for n, at, t in (("A", 1, 1), ("B", 2, 2), ("C", 3, 3), ("Cheat", 4.9, 0)):
            time.sleep(max(0, opens + at - s.state()["now"]))
            s.answer(ids[n], right("trivia"), t=t)
        board = {r["name"]: r["score"] for r in s.host()["board"]}
        times = {r["name"]: r["t"] for r in s.host()["fastest"]}
        info("answered at 1, 2, 3 and 4.9 s, the last claiming 0:", times, "paid this question (plus round bonus on reveal):", board)
        info(f"a judgment call (LAG): answering 4.9 s in and claiming 0 is saved as {times['Cheat']} s, up to 5.00 s gained")
        s.act("next")
        s2 = s.state()
        time.sleep(s2["opens_at"] - s2["now"] + 9)
        s.answer(ids["Cheat"], right("trivia", 1), t=0)
        saved = json.loads((s.data / "state.json").read_text())["games"]["trivia"]["answers"]["1"][ids["Cheat"]]["t"]
        check("the gain is never more than 5 s", 3.9 <= saved <= 4.3, saved)
        info(f"answered 9 s in claiming 0: saved as {saved} s")
    with Server("m.LEAD = 1") as s:
        honest, cheat = s.join("Honest"), s.join("Cheat")
        s.opened("math")
        answers = sheet()
        time.sleep(6)
        s.post("/api/math", pid=honest, answers=answers, t=2)
        s.post("/api/math", pid=cheat, answers=answers, t=0)
        s.reveal()
        race = {r["name"]: r["t"] for r in s.host()["race"]}
        info("math: a finisher at 6 s claiming 0 beats an honest 2 s:", race, "->", {r["name"]: r["score"] for r in s.host()["board"]})


def case_stale():
    """Closed questions, other games, twice, and math tricks."""
    with Server("m.LEAD = 1") as s:
        ann, bob = s.join("Ann"), s.join("Bob")
        s.opened("trivia")
        for what, kw in (("another game", {"game": "movies", "q": 0}), ("an unknown game", {"game": "golf", "q": 0}), ("the next question", {"q": 1}), ("question -1", {"q": -1})):
            r = s.answer(ann, 0, **kw)
            check(f"an answer for {what} is refused", r.status_code in (409, 422), r.text)
        s.answer(ann, 0)
        s.answer(ann, 1)
        check("sent twice, the first answer stands", s.state(ann)["mine"] == 0)
        s.reveal()
        check("an answer after the reveal is refused", s.answer(bob, 0, q=0).status_code == 409)
        s.opened("math")
        s.post("/api/math", pid=ann, answers=[1] * len(sheet()), t=0)
        s.post("/api/math", pid=ann, answers=sheet(), t=0)
        check("a sent math sheet cannot be replaced", s.state(ann)["mine"] == [1] * len(sheet()))
        s.post("/api/math", pid=bob, answers=[right("math", 0)], t=5)
        s.reveal()
        rows = s.host()["race"]
        check("all-wrong and fast does not beat one right and slow", rows[0]["name"] == "Bob", rows)
        check("a sheet after the race is refused", s.post("/api/math", pid=bob, answers=[1, 2], t=1).status_code == 409)



def case_bids():
    """Nonsense bids, two kids bidding each other up, everything on prize 1."""
    with Server() as s:
        ann, bob, cy = s.join("Ann"), s.join("Bob"), s.join("Cy")
        s.auction()
        s.act("start", n=1)
        refused = []
        for body in ({"amount": -10}, {"amount": 0}, {"amount": 10.5}, {"amount": "10"}, {"amount": 10 ** 10}, {"amount": True}, {"amount": 1e9},
                     {"amount": 101}, {"amount": 10, "prize": 2}, {"amount": 10, "prize": 0}, {"amount": 10, "pid": "nobody"}, {"amount": 10, "pid": ""}):
            r = s.c.post("/api/bid", json={"pid": ann, "prize": 1, **body})
            refused.append((body, r.status_code))
        check("nonsense bids are refused", all(400 <= c < 500 for _, c in refused), [x for x in refused if not 400 <= x[1] < 500])
        check("and no balance or bid moved", s.host()["auction"]["high"] is None and s.bank(ann) == 100)
        amount, n = 10, 0
        while s.bid((ann, bob)[n % 2], amount).status_code == 200:
            n += 1
            amount = s.state(ann)["auction"]["lowest"]
        a = s.state()["auction"]
        info(f"two kids with $100: {n} bids end at ${a['high']['amount']}, clock {a['clock']} s")
        s.act("cancel")
        check("a host's cancel costs nobody", s.bank(ann) == 100 and s.bank(bob) == 100)
        check("the cancelled prize can be run again", 1 in s.state()["auction"]["again"])
        kid = next(p["n"] for p in s.host()["players"] if p["name"] == "Bob")
        s.act("start", n=1)
        s.bid(bob, 100)
        s.act("kick", n=kid)
        check("removing the high bidder cancels the bidding, nobody pays", s.state()["auction"]["phase"] == "between")
        s.act("close")
        r = s.post("/api/join", name="Bob", me=True)
        check("door closed, a removed troublemaker stays out", r.status_code == 409, r.text)
        check("and cannot use their old ID", s.bid(bob, 100).status_code == 404)
        s.act("open")
        s.act("start", n=1)
        s.bid(cy, 100)
        s.act("sell")
        s.act("undo", n=1)
        check("everything on prize 1, then undo: money back and prize free", s.bank(cy) == 100 and 1 in s.state()["auction"]["again"])


def case_twins():
    """Two tabs as one person, all taps at once."""
    with Server("m.LEAD = 1") as s:
        ann, bob = s.join("Ann"), s.join("Bob")
        with ThreadPoolExecutor(20) as pool:
            joins = list(pool.map(lambda i: s.post("/api/join", name="Zed", key=f"phone{i}").status_code, range(20)))
            check("20 phones joining as one new name at once make one seat", joins.count(200) == 1 and s.state()["joined"] == 3, joins)
            s.opened("trivia")
            list(pool.map(lambda i: s.answer(ann, i % 4, q=0), range(20)))
            check("20 answers at once make one", sum(json.loads((s.data / "state.json").read_text())["games"]["trivia"]["answers"]["0"].keys() == {ann} for _ in [0]) == 1)
            s.reveal()
            s.auction()
            money = s.bank(ann)  # with the round's bonus, which is paid once the round is left
            s.act("start", n=1)
            codes = list(pool.map(lambda i: s.bid(ann, 10).status_code, range(20)))
            s.act("sell")
            check("20 identical bids make one sale", len(s.state()["auction"]["sales"]) == 1 and s.bank(ann) == money - 10, (codes, s.bank(ann)))
        assert bob
    with Server("m.LEAD = 1; m.AWAY = 1") as s:
        ann = s.join("Ann")
        time.sleep(1.2)
        two = s.join("Ann", me=True)
        with ThreadPoolExecutor(20) as pool:
            s.opened("trivia")
            codes = list(pool.map(lambda i: s.answer((ann, two)[i % 2], i % 4, q=0).status_code, range(20)))
            saved = json.loads((s.data / "state.json").read_text())["games"]["trivia"]["answers"]["0"]
            check("answers from two IDs at once make one, for the seat", list(saved) == [ann], (list(saved), codes))
            s.reveal()
            s.opened("math")
            list(pool.map(lambda i: s.post("/api/math", pid=(ann, two)[i % 2], answers=[i] * (1 + i % 3), t=1), range(20)))
            check("math from two IDs makes one sheet, never longer than sent", len(s.state(two)["mine"]) <= 3, s.state(two)["mine"])
            s.reveal()
            s.auction()
            money = s.bank(ann)
            s.act("start", n=1)
            list(pool.map(lambda i: s.bid((ann, two)[i % 2], 10), range(20)))
            r = s.bid(two, s.state(ann)["auction"]["lowest"])
            check("a seat cannot outbid itself with its other ID", r.status_code == 409, r.text)
            s.act("sell")
            check("bids from two IDs make one sale", len(s.state()["auction"]["sales"]) == 1 and s.bank(ann) == money - 10, s.bank(ann))



def case_rejoin():
    """Leave and come back 50 times."""
    with Server("m.AWAY = 0") as s:
        pid = s.join("Ann", key="k")
        s.join("Bob")
        s.post("/api/bear", pid=pid, bear="shark")
        n = s.state(pid)["me"]["n"]
        for i in range(50):
            if i % 2:
                s.act("kick", n=n)
            pid = s.join("ann" if i % 3 else " Ann ", me=True)  # whichever ID the seat has now
        saved = json.loads((s.data / "state.json").read_text())
        me = s.state(pid)
        check("50 times out and back: one seat, $100, same bear and number", len(saved["players"]) == 2 and not saved["removed"] and me["bank"] == 100
              and me["me"]["bear"] == "shark" and me["me"]["n"] == n, (len(saved["players"]), saved["removed"], me["me"]))
        tv = s.c.get("/api/tv").json()
        check("no leftovers on the big screen", [r["name"] for r in tv["board"]].count("Ann") + [r["name"] for r in tv["board"]].count("ann") == 1 and len(tv["board"]) == 2, tv["board"])


NAMES = {
    "blank: spaces": "   ", "only zero-width spaces": "\u200b\u200b", "only a Hangul filler": "\u3164", "only a braille blank": "\u2800",
    "only a right-to-left override": "\u202e", "only a NUL": "\x00", "emoji only": "\U0001F4A9" * 25, "20 wide letters": "W" * 40,
    "right-to-left": "\u05d0\u05d1\u05d2 \u05d3\u05d4", "override then text": "\u202eevil", "stacked accents": "Z" + "\u0301" * 30,
    "only tag characters": "\U000e0041\U000e0042", "only a supplementary variation selector": "\U000e0100", "only a Khmer inherent vowel": "\u17b4",
    "only a Mongolian variation selector": "\u180b", "only an unassigned invisible": "\u2065", "only an invisible times": "\u2062",
    "HTML": "<img src=x onerror=alert(1)>", "Host": "Host", "Everyone": "Everyone", "Sold": "Sold",
}


def case_names():
    """Odd names and look-alikes."""
    with Server() as s:
        for what, name in NAMES.items():
            r = s.post("/api/join", name=name)
            said = r.json().get("detail") or ("taken as " + ascii(s.state(r.json()["pid"])["me"]["name"]))
            info(f"{what}: {r.status_code} {said}")
            if what.startswith(("blank", "only")):
                check(f"a name that shows nothing is refused ({what})", r.status_code == 422, "accepted: a seat with no visible name")
        r = s.post("/api/join", name="Host")
        info("409 for a taken name:", r.status_code, r.json().get("detail"))
        check("the 409 says what to do", r.status_code == 409 and "last initial" in r.text, r.text)
        check("the 422 for a blank name says what to do", "Type a name" in s.post("/api/join", name=" ").text)
        r = s.post("/api/join", name="Ann", key="k" * 41)
        info("422 for a bad field:", r.json().get("detail"))
        s.post("/api/join", name="Ann")
        for twin in ("Ann\u200b", "\u202eAnn", "An\u200dn", "Jos\u00e9", "Jose\u0301"):
            s.post("/api/join", name=twin)
        for what, twin in (("a supplementary variation selector", "Ann\U000e0100"), ("a Khmer inherent vowel", "Ann\u17b4"), ("an unassigned invisible", "Ann\u2065")):
            r = s.post("/api/join", name=twin)
            check(f"'Ann' plus {what} is not a second Ann", r.status_code != 200 or "ask" in r.json(), "accepted as a new player that reads exactly 'Ann'")
        names = [p["name"] for p in s.host()["players"]]
        check("zero-width and typed-another-way twins are one player", names.count("Jos\u00e9") == 1 and "Ann\u200b" not in names and "Jose\u0301" not in names, ascii(names))
        for twin in ("\u0410nn", "Ann.", "A nn", "\uff21\uff4e\uff4e"):
            info("a second player (200) or taken as Ann (409):", ascii(twin), s.post("/api/join", name=twin).status_code)
        rows = s.host()["players"]
        check("hosts can tell them apart by title and number", len({p["title"] for p in rows}) == len(rows) and len({p["n"] for p in rows}) == len(rows))



HOSTILE = [
    ("broken JSON", b"{\"name\":"), ("not JSON", b"hello"), ("empty", b""), ("a list", b"[1,2]"), ("null", b"null"), ("a string", b"\"x\""),
    ("deep nesting", b"[" * 100000 + b"]" * 100000), ("deep nesting inside a field", b"{\"name\":" + b"[" * 100000 + b"]" * 100000 + b"}"),
    ("a number of 5,000 digits", b"{\"n\":" + b"9" * 5000 + b"}"), ("bytes that are not UTF-8", b"{\"name\":\"\xff\xfe\"}"),
]
GOOD = {
    "/api/join": {"name": "Junk", "key": "k", "was": "", "me": True}, "/api/bear": {"pid": None, "bear": "shark"},
    "/api/throw": {"pid": None, "n": 1}, "/api/title": {"pid": None}, "/api/answer": {"pid": None, "game": "trivia", "q": 0, "choice": 0, "t": 1},
    "/api/math": {"pid": None, "answers": [1], "t": 1}, "/api/bid": {"pid": None, "prize": 1, "amount": 10},
    "/api/host/act": {"action": "replay", "game": "", "n": 1, "force": False, "on": ""}, "/api/host/edit": {"n": 1, "name": "Ann", "money": 0, "right": 1, "t": 1},
    "/api/tv/ready": {"q": 0},
}
WRONG = ["null", "true", "-1", "1.5", "1e308", "-1e308", "NaN", "Infinity", "1" + "0" * 4000, "\"\"", "\"abc\"", "\"NaN\"", "\"\\ud800\"", "\"\\u0000\"",
         "\"" + "A" * 100000 + "\"", "[]", "[1e308]", "[" + "1" + "0" * 4000 + "]", "[null]", "{}"]


def case_junk():
    """Wrong things sent to every POST endpoint."""
    with Server("m.LEAD = 1") as s:
        ann = s.join("Ann")
        failed, sent = [], 0

        def throw_at(path, what, raw):
            nonlocal sent
            sent += 1
            try:
                r = s.c.post(path, content=raw, headers={"Content-Type": "application/json"})
                if r.status_code >= 500:
                    failed.append(f"{path} {what} -> {r.status_code}")
            except httpx.HTTPError as e:
                failed.append(f"{path} {what} -> {e!r}")

        for phase in ("lobby", "trivia", "math", "auction"):
            if phase in ("trivia", "math"):
                s.opened(phase)
            elif phase == "auction":
                for g in ("trivia", "math"):
                    s.act("game", game=g)
                    s.reveal()
                s.auction()
                s.act("start", n=1)
            for path, good in GOOD.items():
                for what, raw in HOSTILE:
                    throw_at(path, what, raw)
                for field in good:
                    for w in WRONG:
                        body = {k: (ann if v is None else v) for k, v in good.items() if k != field}
                        raw = json.dumps(body)[:-1] + (", " if body else "") + f"\"{field}\": {w}}}"
                        throw_at(path, f"{field}={w[:20]} ({phase})", raw.encode())
        check(f"{sent} junk requests, none answered with a 500", not failed, sorted({f.split(' (')[0] for f in failed})[:12])
        for what, raw in (("deep nesting under the limit", b"[" * 9000 + b"]" * 9000), ("deep nesting in a field", b"{\"pid\":" + b"[" * 9000 + b"]" * 9000 + b"}")):
            for path in GOOD:
                throw_at(path, what, raw)
        check("and still none with a 500 after nesting under the size limit", not failed, failed[:6])
        for q in ("page=" + "x" * 100, "page=%ff", "page=a&page=b"):
            check(f"/api/host?{q[:12]} is no 500", s.c.get("/api/host?" + q).status_code < 500)
        big = b'{"name": "' + b"x " * 2_000_000 + b'"}'
        for what, content in (("a 4 MB message is turned away", big), ("the same sent in pieces (no size stated) is turned away", iter([big[i:i + 65536] for i in range(0, len(big), 65536)]))):
            try:
                code = s.c.post("/api/join", content=content, headers={"Content-Type": "application/json"}).status_code
            except httpx.TransportError:
                code = "hung up"
            check(what, code in (413, "hung up"), f"{code}: read in full")
        for q in ("x" * 60000, "%ff%fe", "a&pid=b"):
            r = s.c.get("/api/state?pid=" + q)
            check(f"/api/state?pid={q[:8]}... answers", r.status_code < 500, r.status_code)
        check("the game still answers afterwards", s.state(ann)["me"] is not None)
        info(f"state.json after the junk: {(s.data / 'state.json').stat().st_size / 1024:.0f} KB")
        data = s.data
    with Server(data=data) as t:
        check("and loads again after a restart", t.c.get("/api/host").status_code == 200)


def flood(port, kind, seconds, pid):
    """Runs as its own process, so its work does not slow the phone being measured. Raw sockets: it sends as fast as the server answers."""
    def post(path, body):
        return b"POST %s HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (path, len(body)) + body

    async def go():
        loops = 4 if kind in ("huge", "objects", "pieces") else 50
        big = {"huge": json.dumps({"name": "x " * 5_000_000}).encode(), "objects": b"[" + b"{}," * 3_300_000 + b"{}]", "pieces": b"[" + b"{}," * 3_300_000 + b"{}]"}.get(kind)
        fixed = {"state": b"GET /api/state HTTP/1.1\r\nHost: x\r\n\r\n", "throw": post(b"/api/throw", json.dumps({"pid": pid, "n": 1}).encode())}.get(kind)
        if kind == "pieces":
            fixed = b"POST /api/join HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\n0\r\n\r\n" % (len(big), big)
        elif big:
            fixed = post(b"/api/join", big)
        stop, done = time.time() + seconds, 0

        async def one(i):
            nonlocal done
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            k = 0
            while time.time() < stop:
                k += 1
                try:
                    writer.write(fixed or post(b"/api/join", b'{"name": "F%d-%d"}' % (i, k)))
                    await writer.drain()
                    head = await reader.readuntil(b"\r\n\r\n")
                    await reader.readexactly(int(head.lower().split(b"content-length:")[1].split(b"\r\n")[0]))
                except (OSError, asyncio.IncompleteReadError):  # the server hung up on a refused message
                    reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    continue
                done += 1
            writer.close()
        await asyncio.gather(*(one(i) for i in range(loops)))
        print(done)
    asyncio.run(go())


def case_flood():
    """One client flooding while a normal phone asks for news."""
    with Server() as s:
        ann = s.join("Ann")
        bob = s.join("Bob")

        def measure(label, kind=None, seconds=12):
            other = kind and subprocess.Popen([sys.executable, __file__, "_flood", str(s.port), kind, str(seconds), bob], stdout=subprocess.PIPE, text=True, creationflags=NOWIN)
            time.sleep(1.5 if kind else 0)
            took, end = [], time.time() + seconds - 3
            while time.time() < end:
                t = time.perf_counter()
                s.state(ann)
                took.append((time.perf_counter() - t) * 1000)
                time.sleep(.2)
            sent = int(other.communicate()[0] or 0) if other else 0
            took.sort()
            p95 = took[int(len(took) * .95)]
            size = (s.data / "state.json").stat().st_size / 1024
            info(f"{label}: phone p95 {p95:.0f} ms, worst {took[-1]:.0f} ms" + (f"; flood sent {sent / seconds * 60:,.0f} requests a minute" if kind else "")
                 + f"; {s.state()['joined']} players, state.json {size:.0f} KB")
            if kind:
                check(f"phone stays under 1 s during {label}", p95 < 1000, f"p95 {p95:.0f} ms")

        measure("no flood")
        measure("50 loops of /api/state", "state")
        measure("50 loops of snowballs", "throw")
        measure("4 loops of 10 MB names", "huge")
        measure("4 loops of 10 MB of small objects", "objects")
        measure("4 loops of 10 MB sent in pieces", "pieces")
        measure("50 loops of new joins", "join")
        measure("after the join flood, no flood")
        measure("a full minute more of new joins", "join", 60)
        info(f"then each real phone's lobby reply, once a second: {ms(s, '/api/state', ann, 5)}; the big screen's: {ms(s, '/api/tv', times=5)}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["_flood"]:
        flood(int(sys.argv[2]), sys.argv[3], float(sys.argv[4]), sys.argv[5])
        sys.exit()
    cases = {k[5:]: v for k, v in globals().items() if k.startswith("case_")}
    for name in sys.argv[1:] or cases:
        print(f"{name}: {cases[name].__doc__}", flush=True)
        try:
            cases[name]()
        except Exception as e:  # one broken case must not hide the others
            import traceback
            check(f"case {name} ran to the end", False, traceback.format_exc()[-1500:])
    print(f"{len(bad)} failed", flush=True)
    sys.exit(1 if bad else 0)
