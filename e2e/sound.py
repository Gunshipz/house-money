"""Renders every sound in app/static/sound.js offline (nothing is played aloud) and checks it.

    python e2e/sound.py        writes e2e/out/sound/<name>.wav, exit code 1 on any failure
"""
import testfiles  # noqa: F401, I001  (first: the tests' own questions)
import base64
import sys
import wave
from pathlib import Path

import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "e2e" / "out" / "sound"
RATE = 44100
LENGTHS = {"join": 2.0, "tick": 0.3, "lock": 0.5, "reveal": 2.6, "win": 5.2, "bid": 1.6, "once": 1.0, "twice": 1.2, "sold": 3.0, "splat": 0.5}

RENDER = """async ([calls, seconds, rate]) => {
  var ctx = new OfflineAudioContext(2, Math.ceil(seconds * rate), rate);
  calls.forEach(c => sound.render(c[0], ctx, c[1]));
  var buf = await ctx.startRendering();
  var l = buf.getChannelData(0), r = buf.getChannelData(1);
  var pcm = new Float32Array(l.length * 2);
  for (var i = 0; i < l.length; i++) { pcm[2 * i] = l[i]; pcm[2 * i + 1] = r[i]; }
  var bytes = new Uint8Array(pcm.buffer), s = '';
  for (var j = 0; j < bytes.length; j += 32768) s += String.fromCharCode.apply(null, bytes.subarray(j, j + 32768));
  return btoa(s);
}"""

fails = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


def render(page, calls, seconds):
    raw = page.evaluate(RENDER, [calls, seconds, RATE])
    return np.frombuffer(base64.b64decode(raw), dtype=np.float32).reshape(-1, 2)


def save(name, a):
    with wave.open(str(OUT / (name + ".wav")), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


def envelope(a, ms=10):
    n = RATE * ms // 1000
    m = a.mean(axis=1)[: len(a) // n * n].reshape(-1, n)
    return np.sqrt((m ** 2).mean(axis=1))


def page_with(browser, before=None):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if before:
        page.add_init_script(before)
    page.goto("about:blank")
    page.evaluate((ROOT / "app" / "static" / "sound.js").read_text(encoding="utf-8")
                  if (ROOT / "app" / "static" / "sound.js").exists() else "0")
    return page, errors


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
        page, errors = page_with(browser)
        if not page.evaluate("typeof sound === 'object' && !!sound.render"):
            check(False, "app/static/sound.js defines sound.render")
            return

        got = {}
        for name, secs in LENGTHS.items():
            a = got[name] = render(page, [[name, 0]], secs)
            save(name, a)
            env = envelope(a)
            peak = np.abs(a).max()
            audible = np.nonzero(env > env.max() * 0.01)[0]
            spec = np.abs(np.fft.rfft(a.mean(axis=1))) ** 2
            freq = np.fft.rfftfreq(len(a), 1 / RATE)
            high = spec[freq > 5000].sum() / (spec.sum() or 1)
            print("      %s: peak %.3f, rings %.2f s, energy above 5 kHz %.2f%%"
                  % (name, peak, (audible[-1] + 1) * 0.01 if len(audible) else 0, 100 * high))
            check(peak > 0.01, name + " is not silent")
            check(peak < 0.9, name + " peak under 0.9")
            check(env[-3:].max() < env.max() * 0.06, name + " has died away by the end of its length")
            check(high < 0.08, name + " is not harsh (under 8% of energy above 5 kHz)")

        env = envelope(got["reveal"])
        onset = (np.argmax(np.diff(env, prepend=0)) + 0.5) * 0.01
        check(abs(onset - 0.9) <= 0.06, "reveal loudest onset at %.3f s (want 0.9)" % onset)
        check(env[:85].max() < env.max() * 0.3, "reveal suspense is much quieter than the chord")
        check(np.abs(got["lock"]).max() < 0.5 * np.abs(got["join"]).max(), "lock is much quieter than join")

        rng = np.random.default_rng(1)
        joins = [["join", float(t)] for t in np.sort(rng.uniform(0, 5, 40))]
        mix = render(page, joins, 7)
        save("join_x40", mix)
        check(np.abs(mix).max() < 0.95, "40 joins in 5 s peak %.3f (under 0.95)" % np.abs(mix).max())
        locks = render(page, [["lock", float(t)] for t in np.sort(rng.uniform(0, 3, 40))], 4)
        check(np.abs(locks).max() < 0.3, "40 locks in 3 s stay gentle, peak %.3f" % np.abs(locks).max())

        check(np.abs(got["splat"]).max() < 0.7 * np.abs(got["sold"]).max(), "splat is quieter than the gavel")
        splats = render(page, [["splat", float(t)] for t in np.sort(rng.uniform(0, 5, 12))], 6)
        save("splat_x12", splats)
        check(np.abs(splats).max() < 0.4, "12 splats in 5 s stay soft, peak %.3f" % np.abs(splats).max())

        notes = page.evaluate("""() => { var c = new OfflineAudioContext(2, 100, 44100), out = [];
          for (var i = 0; i < 40; i++) { sound.render('join', c, 0); out.push(sound.note); } return out; }""")
        scale = {523.25, 587.33, 659.25, 783.99, 880.0, 1046.5, 1174.66, 1318.51}
        check(set(notes) <= scale and all(x != y for x, y in zip(notes, notes[1:])),
              "join notes stay in C pentatonic and never repeat back to back")

        check(page.evaluate("sound.play('join')") is False, "play before start() is quiet")
        page.evaluate("sound.start(); sound.start()")
        page.wait_for_timeout(200)
        burst = page.evaluate("[...Array(20)].map(() => sound.play('join'))")
        check(burst.count(True) == 1, "a burst of 20 joins plays one (%d)" % burst.count(True))
        check(page.evaluate("sound.play('reveal')") is True, "play('reveal') plays after start()")
        check(page.evaluate("sound.play('nope')") is False, "unknown name is quiet")
        check(page.evaluate("sound.on = false; sound.play('win')") is False, "sound.on = false is quiet")
        check(not errors, "no page errors %s" % errors)

        for label, js in [
            ("no AudioContext", "window.AudioContext = window.webkitAudioContext = undefined;"),
            ("AudioContext that throws", "window.AudioContext = function () { throw new Error('blocked'); };"),
            ("suspended AudioContext", "window.AudioContext = function () { this.state = 'suspended';"
                                       " this.resume = function () { return Promise.reject(new Error('no')); }; };"),
        ]:
            other, errs = page_with(browser, js)
            quiet = other.evaluate("sound.start(); ['join','tick','lock','reveal','win','bid','once','twice','sold','splat','x'].map(n => sound.play(n))")
            other.wait_for_timeout(100)
            check(not any(quiet) and not errs, label + ": start() and play() are quiet %s" % errs)
        browser.close()


main()
print("%d failed" % len(fails))
sys.exit(1 if fails else 0)
