/* Shared by every page. Written in 2017-era JavaScript on purpose: guests bring old phones. */
var KEYNAME = "party-key";
function $(id) { return document.getElementById(id); }
/* el("div.row", "text") or el("div", [children]); text is always plain text, never markup */
function el(tag, body) {
  var bits = tag.split("."), e = document.createElement(bits[0]);
  e.className = bits.slice(1).join(" ");
  (Array.isArray(body) ? body : [body]).forEach(function (b) {
    if (b !== undefined && b !== null && b !== false) e.appendChild(b.nodeType ? b : document.createTextNode(String(b)));
  });
  return e;
}
function fill(node, kids) { node.textContent = ""; kids.forEach(function (k) { if (k) node.appendChild(k); }); }
function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

/* limit: how long to wait for the reply, in ms, when 10 s is too long. The request is dropped then, so it cannot arrive later. */
function call(path, body, limit) {
  var opt = { headers: { "X-Key": store(KEYNAME) || "" }, cache: "no-store" };
  var stop = window.AbortController ? new AbortController() : null;
  if (stop) opt.signal = stop.signal;
  if (body) { opt.method = "POST"; opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  var timer, late = new Promise(function (_, no) { timer = setTimeout(function () { no(new Error("offline")); if (stop) stop.abort(); }, limit || 10000); });
  var reply = fetch(path, opt).then(function (r) {
    return r.json().then(function (j) {
      if (r.ok) return j;
      var e = new Error(typeof j.detail === "string" ? j.detail : "Something went wrong"); e.status = r.status; throw e;
    });
  });
  return Promise.race([reply, late]).then(function (j) { clearTimeout(timer); return j; }, function (e) { clearTimeout(timer); throw e; });
}

/* Server time, so every phone's countdown ends at the same moment. Keeps the reading with the shortest round trip. */
var skew = 0, bestTrip = 1e9;
function serverNow() { return Date.now() / 1000 + skew; }
function sync(now, sent) {
  var got = Date.now() / 1000, trip = got - sent;
  bestTrip += 0.01;
  if (trip >= 0 && trip <= bestTrip) { bestTrip = trip; skew = now + trip / 2 - got; }
}

/* The host code was wrong, or too many wrong ones were tried. */
function refused(e) { return e.status === 401 || e.status === 429; }

/* Asks the server for news every `ms`, and at once when the phone wakes up or gets its signal back. */
function poll(path, ms, show, limit) {
  var timer, busy = 0, count = 0, again = false, fails = 0;
  /* fresh: don't wait for a request that was cut off by sleep or a lost signal */
  function go(fresh) {
    clearTimeout(timer);
    if (busy && fresh !== true) { again = true; return; }
    var mine = busy = ++count;
    var sent = Date.now() / 1000;
    call(path(), null, limit && limit()).then(function (s) { fails = 0; sync(s.now, sent); return s; }, function (e) { if (!refused(e)) fails++; return { error: e }; }).then(function (s) {
      if (mine !== busy) return;
      busy = 0;
      $("offline").hidden = fails < 2;
      timer = setTimeout(go, again ? 0 : ms); again = false;
      if (!s.error || refused(s.error)) show(s);
    });
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) go(true); });
  window.addEventListener("online", function () { go(true); });
  window.addEventListener("pageshow", function (e) { if (e.persisted) go(true); });
  go();
  return go;
}

/* Keep the screen from dimming, on phones that allow it. The browser drops the lock whenever the page is hidden. */
function stayAwake() {
  if (navigator.wakeLock && !document.hidden) navigator.wakeLock.request("screen").catch(function () {});
}
document.addEventListener("visibilitychange", stayAwake);
stayAwake();

/* ---- the host and admin pages: ask for the code, then keep `show` up to date. Each page defines act(body). */
function hostPage(show) {
  var page = Math.random().toString(36).slice(2, 12);
  /* One number for this tab, kept while it moves between Run, Players and More, so one host isn't counted three times. */
  try { page = sessionStorage.getItem("party-page") || page; sessionStorage.setItem("party-page", page); } catch (e) {}
  var refresh = poll(function () { return "/api/host?page=" + page; }, 1000, function (n) {
    $("start").hidden = !n.error; $("host").hidden = !!n.error;
    if (!n.error) show(n);
  }, function () { return on && on.game === "auction" ? 4000 : 0; });
  $("start").onsubmit = function (e) {
    e.preventDefault(); store(KEYNAME, $("code").value.trim());
    call("/api/host").then(function () { stayAwake(); refresh(); }, function (x) { $("bad").textContent = x.status === 401 ? "That code isn't right." : x.status === 429 ? x.message : "No connection. Try again."; });
  };
  /* A refusal shows beside the button that was tapped (the big button's stays by the bar) and goes when it is tapped itself. */
  document.addEventListener("click", function (e) {
    var err = $("err"), b = e.target.closest("button");
    if (!err || !(b || e.target === err)) return;
    err.textContent = ""; told = {};
    if (!b) return;
    var near = !b.closest(".dock"), r = b.getBoundingClientRect(), low = r.bottom > innerHeight * 0.6;  // no room under a low button: go above it
    err.classList.toggle("near", near);
    err.style.top = !near ? "" : low ? "auto" : r.bottom + 4 + "px";
    err.style.bottom = near && low ? innerHeight - r.top + 4 + "px" : "";
  }, true);
  return refresh;
}
/* The big button at the bottom of Controls and Scores: always the next step of the party. Both pages call moved(n) with every update and
   sent(body) for a tap. After any change it rests, so a double tap or the other host's late tap can't skip something. */
var on = null, restUntil = 0, told = {};
/* confirmSell: set by a page where the host also bids, because "Sell now" sits under their own bid buttons there. */
var confirmSell = false, sellArmed = 0;
/* Where the party is, as the server checks it: game|question|phase, or auction|prize|phase. */
function spot(n) { var a = n.game === "auction" && n.auction; return (a ? [n.game, a.prize, a.phase] : [n.game, n.q, n.phase]).join("|"); }
/* The one change nobody tapped for that leaves every button where it was: a sale has had its time on screen. Nothing rests for it. */
function settles(a, b) { return a.game === "auction" && b.game === "auction" && a.auction.phase === "sold" && b.auction.phase === "between" && a.auction.prize === b.auction.prize && a.auction.sales.length === b.auction.sales.length; }  // an undo is not the clock
function moved(n) {
  if (!on || spot(n) !== spot(on)) sellArmed = 0;
  if (!on || spot(n) !== spot(on) && !settles(on, n)) restUntil = Date.now() + ((n.auction && n.game === "auction" ? n.auction : n).phase === "open" ? 1000 : 3000);
  if (!on) setInterval(dock, 200);
  /* A message goes when the party moves on. The first update after it appears marks where it was said, so "had already moved on" stays readable. */
  var err = $("err");
  if (err.textContent !== told.text) told = { text: err.textContent, at: spot(n) }; else if (spot(n) !== told.at) err.textContent = "";
  on = n; dock();
}
function sent(body) {
  $("err").textContent = ""; restUntil = Math.max(restUntil, Date.now() + 1000); dock();
  if (/^(next|reveal|void|count|rules|start|sell|cancel|finish)$/.test(body.action)) body = Object.assign({ on: spot(on) }, body);  // the moment this tap was meant for
  return call("/api/host/act", body).then(refresh, function (e) { $("err").textContent = e.status ? e.message : "No connection. Try again."; refresh(); });
}
function dock() {
  var s = on, m = $("main"), f = $("force"), last = s.q + 1 >= s.total, soon = s.phase === "open" && serverNow() < s.opens_at, label, body = { action: "next" }, off = false;
  if (s.game === "final") { label = "Results are showing"; off = true; }
  else if (s.game === "auction") {
    var a = s.auction;
    if (a.phase === "setup") { label = "Show the auction rules"; body = { action: "rules" }; off = !a.prizes; }
    else if (a.phase === "open") { label = "Sell now"; body = { action: "sell" }; off = !a.high; }
    else if (a.next) { label = "Start Prize " + a.next; body = { action: "start", n: a.next }; }
    else { label = "Finish the auction"; body = { action: "finish" }; }
  }
  else if (!s.phase || s.phase === "done") {
    var game = s.next_game || "auction";
    label = game === "auction" ? "Go to the auction" : "Release " + GAMES[game];
    body = { action: "game", game: game, on: s.phase ? spot(s) : s.game };
  }
  else if (soon) { label = "Starting…"; off = true; }
  else if (s.phase === "open") { body.action = "reveal"; off = s.waiting > 0; label = off ? "Waiting on " + s.waiting : s.game === "math" ? "Show the results" : "Reveal the answer"; }
  else if (s.game === "math") label = "Start the race";
  else label = s.phase === "intro" ? "Start question 1" : last ? (s.game === "warmup" ? "Finish the warm-up" : "Show the winners") : "Next question";
  var ask = confirmSell && body.action === "sell", armed = ask && Date.now() - sellArmed < 4000;
  m.textContent = armed ? "Tap again to sell" : label; m.disabled = off || Date.now() < restUntil;
  m.onclick = function () {
    if (ask && !armed) { sellArmed = Date.now(); return dock(); }
    if (armed && Date.now() - sellArmed < 500) return;  // one quick double tap is not a yes
    sellArmed = 0; sent(body);
  };
  var show = s.phase === "open" && !soon && s.waiting > 0;
  if (show && f.hidden) twice(f, s.game === "math" ? "End the race now" : "Reveal anyway", { action: "reveal", force: true });
  f.hidden = !show;
}
/* The host's panel: three tabs, the same on every page. The code is remembered, so moving between them never asks again.
   The answer key has no tab, because hosts may be playing; /key still works. */
function navBar(here) {
  return el("nav.nav.noprint", [["host", "Run"], ["admin", "Players"], ["admin#more", "More"]].map(function (p) {
    var a = el("a" + (p[0] === here ? ".here" : ""), p[1]);
    a.href = "/" + p[0];
    return a;
  }));
}
/* Buttons that lose something need a second tap within 4 seconds. only: asks for it only while this is true. */
function twice(b, label, body, only) {
  b.textContent = label; b.armed = 0;
  b.onclick = function () {
    if (b.armed && Date.now() - b.armed < 500) return;  // one quick double tap is not a yes
    if (b.armed || (only && !only())) { b.armed = 0; b.textContent = label; act(body); return; }
    b.armed = Date.now(); b.textContent = "Tap again to confirm";
    setTimeout(function () { if (b.armed) { b.armed = 0; b.textContent = label; } }, 4000);
  };
  return b;
}
/* Redraws one section only when what it shows has changed, so taps never land on a button that was just replaced. */
var partKeys = {};
function part(id, key, make) { key = JSON.stringify(key); if (partKeys[id] !== key) { partKeys[id] = key; fill($(id), make()); } }

/* The head a player chose, or nothing. "gold/shark" is the shark in gold. big: the large picture, for when it fills a screen. The name always stands beside it, so it needs no words of its own. */
function bear(id, cls, big) {
  if (!id) return null;
  var i = el("img.bear" + (cls ? "." + cls : ""));
  i.alt = ""; i.src = "/static/bears/" + (big ? "big/" : "") + id + ".png";
  return i;
}

/* PARTY, SITE, MINUTES and COUNT come from /party.js: party.toml, and how many questions there are. */
var LETTERS = "ABCDEF";
var GAMES = { warmup: "Warm-up", trivia: "Trivia", movies: "Guess the Movie", math: "Math Race", auction: "The Auction" };
/* "$1,115". The money is called Bear Bucks. */
function money(n) { return "$" + n.toLocaleString("en-US"); }
/* The rules people see, word for word from "Rules people see" in the design. The numbers live in the server; if one changes, its line changes. */
var LENGTH = "Plan on about " + MINUTES + " minutes: three rounds of games, then the auction.";
var GOLDEN = "Win the first round and your bear turns to solid gold for the rest of the night.";  // in the lobby too, until someone has won it: s.gold_up
/* How to win, on every waiting page, between the games too. */
// Every list of rules people see also goes into RUN in tests/test_rules_shown.py, or nothing tests it.
var SCORING = [
  ["$100 to start.", " Everyone gets it, whenever they join. It's play money, only good for tonight's prizes."],
  ["Get it right first.", " A right answer is $20, however long it took. A wrong answer is $0."],
  ["Then be fast.", " The three fastest right answers on each question get $5 more."],
  ["Math race:", " $10 for each problem you get right."],
  ["Go for the gold.", " " + GOLDEN],
  ["Win the round.", " The most right in each round gets $150, then $100, then $50. Time only breaks ties."],
  ["Spend it at the end.", " Every dollar goes toward prizes in the auction."],
  ["Play fair.", " No looking things up and no calling out answers."],
  ["Keep this page open.", " If your phone locks or dies, open the page again and type the same name. Your money is still there."]
];
/* Shown before each game, on the phones and on the big screen. */
var LOCK = "Once you tap an answer, it's locked. No changing it.";
var QUIZ_PAY = ["A right answer is $20. The three fastest get $5 more.", LOCK, "Most right at the end gets $150, then $100, then $50."];
var RULES = {
  warmup: ["One practice question. It pays nothing.", LOCK, "Then look up: the answer is on the big screen."],
  trivia: [COUNT.trivia + (COUNT.trivia === 1 ? " question" : " questions") + ", 10 seconds each."].concat(QUIZ_PAY),
  movies: [COUNT.movies + " famous " + (COUNT.movies === 1 ? "scene" : "scenes") + ", 10 seconds each. Name the movie.", "You can answer during the clip and for 10 seconds after."].concat(QUIZ_PAY),
  math: ["15 multiplication problems in 4 minutes. Everyone gets the same ones.", "$10 for each one you get right. A wrong answer costs nothing.",
    "Once you tap Next, that answer is locked. You can't go back.", "Most right gets $150, then $100, then $50. Time breaks ties."]
};
/* Shown before Prize 1. */
function auctionRules(count) {
  return [count === 1 ? "There is 1 prize tonight. You'll see it in the room before we bid on it."
      : "There are " + count + " prizes tonight. You'll see each one in the room before we bid on it. Plan on a little over a minute a prize.",
    "The highest bid when the clock runs out wins, and only the winner pays. You can win as many as you can pay for.",
    "No take backs. Once you tap Bid, it counts and you can't undo it.",
    "You can't bid more than you have, and you can't give your money to someone else.",
    "The first bid is $10 or more. Raises get bigger as the price climbs.",
    "You get 20 seconds to start the bidding. After that, every bid puts the clock back to 8 seconds.",
    "Only bids on your phone count. Calling one out doesn't.",
    "If nobody bids, we move on. That prize can come back later.",
    "Money you don't spend is worth nothing after the last prize."];
}
/* 0, 1 "Going once" (half the clock left) or 2 "Going twice" (a quarter). a is the auction the server sends. */
function going(a) {
  var left = a.closes_at - serverNow();
  return a.phase !== "open" ? 0 : left <= a.clock / 4 ? 2 : left <= a.clock / 2 ? 1 : 0;
}
var TEAM = "One phone per person. No phone? Team up with someone who has one.";
function timeLeft(s) { return s.opens_at + s.limit - serverNow(); }
/* Results show hundredths, because cash rides on them; a running clock passes digits = 1. */
function secs(t, digits) {
  var d = digits || 2, s = (t % 60).toFixed(d);
  return t < 60 ? s + " s" : Math.floor(t / 60) + ":" + (t % 60 < 10 ? "0" : "") + s;
}
function nth(n) { var t = n % 100; return n + (t > 10 && t < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th"); }
