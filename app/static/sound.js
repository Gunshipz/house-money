/* Big screen sounds, all synthesised with Web Audio.
   sound.start()                 call from the click that opens the big screen
   sound.play(name)              'join' 'tick' 'lock' 'reveal' 'win' 'bid' 'once' 'twice' 'sold' 'splat'; true if it played
   sound.on                      false to mute
   sound.render(name, ctx, when) schedules one sound on any context (tests) */
var sound = (function () {
  var SCALE = [523.25, 587.33, 659.25, 783.99, 880, 1046.5, 1174.66, 1318.51]; /* C pentatonic */
  var GAP = { join: 0.125, lock: 0.06, splat: 0.08 }; /* seconds; faster repeats are dropped */
  var live = null, last = {};
  var api = { on: true, note: 0 };

  /* One compressor and reverb per context. */
  function bus(ctx) {
    if (ctx.partyBus) return ctx.partyBus;
    var input = ctx.createGain(), comp = ctx.createDynamicsCompressor(), out = ctx.createGain();
    var verb = ctx.createConvolver(), wet = ctx.createGain();
    comp.threshold.value = -14;
    comp.knee.value = 8;
    comp.ratio.value = 12;
    comp.attack.value = 0.003;
    comp.release.value = 0.25;
    out.gain.value = 0.8;
    wet.gain.value = 0.17;
    verb.buffer = room(ctx, 1.6);
    input.connect(comp);
    input.connect(verb);
    verb.connect(wet);
    wet.connect(comp);
    comp.connect(out);
    out.connect(ctx.destination);
    ctx.partyBus = { input: input };
    return ctx.partyBus;
  }

  /* Seeded noise, so renders repeat. */
  function noiseBuffer(ctx, seconds, seed, shape) {
    var n = Math.floor(seconds * ctx.sampleRate), buf = ctx.createBuffer(2, n, ctx.sampleRate);
    for (var c = 0; c < 2; c++) {
      var d = buf.getChannelData(c), s = seed + c * 977, low = 0;
      for (var i = 0; i < n; i++) {
        s = (s * 16807) % 2147483647;
        var white = s / 1073741823.5 - 1;
        low += shape(i / ctx.sampleRate, white, low);
        d[i] = low;
      }
    }
    return buf;
  }

  /* Impulse response: decaying noise that gets darker as it goes. */
  function room(ctx, seconds) {
    return noiseBuffer(ctx, seconds, 4711, function (t, white, low) {
      var target = t < 0.012 ? 0 : white * Math.exp(-t / 0.32);
      return (target - low) * (0.6 * Math.exp(-t / 0.6) + 0.12);
    });
  }

  /* One decaying sine. */
  function partial(ctx, freq, when, amp, attack, tau) {
    var osc = ctx.createOscillator(), g = ctx.createGain();
    osc.frequency.value = freq;
    g.gain.setValueAtTime(0, when);
    g.gain.linearRampToValueAtTime(amp, when + attack);
    g.gain.setTargetAtTime(0, when + attack, tau);
    osc.connect(g);
    g.connect(bus(ctx).input);
    osc.start(when);
    osc.stop(when + attack + tau * 7);
    return osc;
  }

  /* Filtered noise: the clapper's felt, the woodblock's edge, the breath. */
  function hiss(ctx, when, length, freqFrom, freqTo, q, points) {
    var src = ctx.createBufferSource(), band = ctx.createBiquadFilter(), g = ctx.createGain();
    src.buffer = noiseBuffer(ctx, length, 99, function (t, white, low) { return white - low; });
    band.type = 'bandpass';
    band.Q.value = q;
    band.frequency.setValueAtTime(freqFrom, when);
    band.frequency.exponentialRampToValueAtTime(freqTo, when + length);
    g.gain.setValueAtTime(0, when);
    for (var i = 0; i < points.length; i++) g.gain.linearRampToValueAtTime(points[i][1], when + points[i][0]);
    src.connect(band);
    band.connect(g);
    g.connect(bus(ctx).input);
    src.start(when);
  }

  /* A handbell: [frequency ratio, level, decay share]. The upper ones are inharmonic and die first. */
  var BELL = [
    [0.5, 0.1, 0.8], [1, 1, 1], [1.0015, 0.16, 0.9], [2.01, 0.1, 0.55], [3.0, 0.36, 0.42],
    [4.17, 0.09, 0.2], [5.43, 0.08, 0.12], [6.8, 0.035, 0.07]
  ];

  function bell(ctx, freq, when, amp, ring) {
    for (var i = 0; i < BELL.length; i++) {
      var f = freq * BELL[i][0];
      if (f < 9000) partial(ctx, f, when, amp * BELL[i][1], 0.004, ring * BELL[i][2]);
    }
    hiss(ctx, when, 0.02, 2600, 2000, 1.2, [[0.002, amp * 0.25], [0.02, 0]]);
  }

  /* wood on wood */
  function knock(ctx, t) {
    partial(ctx, 230, t, 0.42, 0.002, 0.03);
    partial(ctx, 610, t, 0.18, 0.001, 0.018);
    hiss(ctx, t, 0.03, 1200, 900, 2, [[0.001, 0.25], [0.03, 0]]);
  }

  var SOUNDS = {
    join: function (ctx, t) {
      var f = api.note;
      while (f === api.note) f = SCALE[Math.floor(Math.random() * SCALE.length)];
      api.note = f;
      bell(ctx, f, t, 0.15, 0.38);
    },
    tick: function (ctx, t) {
      partial(ctx, 880, t, 0.32, 0.002, 0.022);
      partial(ctx, 2150, t, 0.11, 0.001, 0.009);
      hiss(ctx, t, 0.025, 1800, 1500, 3, [[0.001, 0.19], [0.025, 0]]);
    },
    lock: function (ctx, t) {
      var f = 620 * (0.94 + 0.12 * Math.random()); /* so a pile of them does not add up */
      var o = partial(ctx, f, t, 0.065, 0.003, 0.014);
      o.frequency.setValueAtTime(f, t);
      o.frequency.exponentialRampToValueAtTime(f * 0.66, t + 0.05);
    },
    /* the auction: a blip up for a bid, one knock of the block, two, then the gavel and a chord */
    bid: function (ctx, t) {
      bell(ctx, 783.99, t, 0.12, 0.16);
      bell(ctx, 1174.66, t + 0.07, 0.14, 0.2);
    },
    once: function (ctx, t) { knock(ctx, t); },
    twice: function (ctx, t) { knock(ctx, t); knock(ctx, t + 0.2); },
    sold: function (ctx, t) {
      knock(ctx, t);
      [392, 523.25, 659.25, 783.99].forEach(function (f, i) { bell(ctx, f, t + 0.16 + i * 0.004, 0.17, 0.45); });
    },
    /* a snowball landing: a low thud and a puff. Quiet, because a dozen can come in a few seconds */
    splat: function (ctx, t) {
      var o = partial(ctx, 170, t, 0.16, 0.003, 0.03);
      o.frequency.setValueAtTime(170, t);
      o.frequency.exponentialRampToValueAtTime(70, t + 0.1);
      hiss(ctx, t, 0.1, 1500, 500, 0.8, [[0.004, 0.13], [0.03, 0.05], [0.1, 0]]);
    },
    reveal: function (ctx, t) {
      /* breath in, a tiny hold, then the chord exactly at 0.9 s */
      hiss(ctx, t, 0.88, 350, 1500, 1.8, [[0.35, 0.02], [0.74, 0.075], [0.87, 0]]);
      var swell = ctx.createGain(), sus = ctx.createOscillator();
      sus.frequency.value = 392;
      swell.gain.setValueAtTime(0, t);
      swell.gain.linearRampToValueAtTime(0.045, t + 0.74);
      swell.gain.linearRampToValueAtTime(0, t + 0.87);
      sus.connect(swell);
      swell.connect(bus(ctx).input);
      sus.start(t);
      sus.stop(t + 0.9);
      var hit = t + 0.894; /* the compressor adds 6 ms */
      bell(ctx, 261.63, hit, 0.17, 0.4);
      [523.25, 659.25, 783.99, 1046.5].forEach(function (f, i) {
        bell(ctx, f, hit + i * 0.004, 0.19 - i * 0.015, 0.42);
      });
    },
    win: function (ctx, t) {
      /* [seconds, level, ring, notes...] */
      [
        [0.00, 0.12, 0.22, 783.99, 523.25], [0.22, 0.1, 0.2, 659.25], [0.44, 0.11, 0.2, 880],
        [0.66, 0.13, 0.32, 783.99, 659.25],
        [1.12, 0.1, 0.2, 587.33], [1.34, 0.11, 0.2, 783.99], [1.56, 0.12, 0.24, 1046.5],
        [1.78, 0.12, 0.3, 880, 587.33], [2.22, 0.13, 0.28, 1174.66, 783.99],
        [2.70, 0.19, 0.6, 261.63, 523.25, 659.25, 783.99, 1046.5],
        [3.05, 0.06, 0.3, 1318.51], [3.22, 0.055, 0.3, 1567.98], [3.39, 0.05, 0.35, 2093]
      ].forEach(function (s) {
        for (var i = 3; i < s.length; i++) bell(ctx, s[i], t + s[0] + (i - 3) * 0.012, s[1], s[2]);
      });
    }
  };

  api.render = function (name, ctx, when) {
    SOUNDS[name](ctx, when || 0);
  };

  api.start = function () {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!live && Ctx) live = new Ctx();
      if (live && live.state !== 'running') {
        var resumed = live.resume();
        if (resumed) resumed.catch(function () {});
      }
    } catch (e) { /* no sound; the game goes on */ }
  };

  api.play = function (name) {
    try {
      /* Nothing is queued on a sleeping context: it would all burst out later. */
      if (!api.on || !live || live.state !== 'running' || !SOUNDS.hasOwnProperty(name)) return false;
      var now = live.currentTime;
      if (GAP[name] && now - last[name] < GAP[name]) return false;
      last[name] = now;
      api.render(name, live, now + 0.01);
      return true;
    } catch (e) {
      return false;
    }
  };

  return api;
})();
