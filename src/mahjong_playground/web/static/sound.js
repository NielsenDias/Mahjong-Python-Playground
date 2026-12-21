"use strict";

// Synthesised sound effects for the table (#70). Everything is generated with WebAudio
// oscillators and noise, so there are no audio files and no licences to track.
const Sound = (() => {
  let ctx = null;
  let master = null;
  let muted = localStorage.getItem("mjp.sound.muted") === "1";
  let volume = Number(localStorage.getItem("mjp.sound.volume") ?? "0.5");
  if (!(volume >= 0 && volume <= 1)) volume = 0.5;
  let lastAt = 0;
  const THROTTLE_MS = 120;
  const PRIORITY = new Set(["win", "roundEnd", "yourTurn"]);

  // Browsers only allow audio after a user gesture; create the context on the first one.
  function unlock() {
    if (ctx) {
      if (ctx.state === "suspended") ctx.resume();
      return;
    }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    ctx = new AC();
    master = ctx.createGain();
    master.gain.value = muted ? 0 : volume;
    master.connect(ctx.destination);
  }
  for (const ev of ["pointerdown", "keydown"]) window.addEventListener(ev, unlock, { capture: true });

  function tone(freq, start, dur, { type = "sine", gain = 0.3, slide = 0 } = {}) {
    const t = ctx.currentTime + start;
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = type;
    o.frequency.setValueAtTime(freq, t);
    if (slide) o.frequency.exponentialRampToValueAtTime(freq * slide, t + dur);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(gain, t + 0.008);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g).connect(master);
    o.start(t);
    o.stop(t + dur + 0.02);
  }

  function noise(start, dur, { freq = 2400, q = 1.2, gain = 0.4 } = {}) {
    const t = ctx.currentTime + start;
    const n = Math.max(1, Math.floor(ctx.sampleRate * dur));
    const buf = ctx.createBuffer(1, n, ctx.sampleRate);
    const d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n) ** 3;
    const src = ctx.createBufferSource();
    src.buffer = buf;
    const f = ctx.createBiquadFilter();
    f.type = "bandpass";
    f.frequency.value = freq;
    f.Q.value = q;
    const g = ctx.createGain();
    g.gain.value = gain;
    src.connect(f).connect(g).connect(master);
    src.start(t);
  }

  const PATCHES = {
    // a tile clacking onto the table
    discard: () => {
      noise(0, 0.05, { freq: 2600, q: 1.5, gain: 0.5 });
      tone(170, 0, 0.07, { gain: 0.25, slide: 0.7 });
    },
    // chi / pon / kan: two quick clacks and a short call
    call: () => {
      noise(0, 0.04, { freq: 2200, gain: 0.4 });
      noise(0.07, 0.04, { freq: 2600, gain: 0.4 });
      tone(520, 0.02, 0.14, { type: "triangle", gain: 0.18, slide: 1.25 });
    },
    // riichi: stick placed, then a rising chime
    riichi: () => {
      noise(0, 0.05, { freq: 1400, gain: 0.4 });
      [660, 880, 1320].forEach((f, i) => tone(f, 0.05 + i * 0.07, 0.35, { gain: 0.16 }));
    },
    win: () => {
      [523, 659, 784, 1047].forEach((f, i) => tone(f, i * 0.09, 0.6, { type: "triangle", gain: 0.22 }));
      tone(1568, 0.36, 0.8, { gain: 0.08 });
    },
    roundEnd: () => {
      tone(587, 0, 0.35, { type: "triangle", gain: 0.18 });
      tone(440, 0.18, 0.5, { type: "triangle", gain: 0.18 });
    },
    yourTurn: () => {
      tone(988, 0, 0.25, { gain: 0.14 });
      tone(1480, 0.06, 0.3, { gain: 0.06 });
    },
  };

  /** Play a named effect. `fast` = bots are moving quickly, keep only the big moments. */
  function play(name, fast = false) {
    if (muted || !ctx || ctx.state !== "running" || !PATCHES[name]) return;
    if (fast && !PRIORITY.has(name)) return;
    const now = performance.now();
    if (now - lastAt < THROTTLE_MS && !PRIORITY.has(name)) return;
    lastAt = now;
    PATCHES[name]();
  }

  function setMuted(m) {
    muted = !!m;
    localStorage.setItem("mjp.sound.muted", muted ? "1" : "0");
    if (master) master.gain.value = muted ? 0 : volume;
  }

  function setVolume(x) {
    volume = Math.max(0, Math.min(1, Number(x)));
    localStorage.setItem("mjp.sound.volume", String(volume));
    if (master) master.gain.value = muted ? 0 : volume;
  }

  return { play, setMuted, setVolume, get muted() { return muted; }, get volume() { return volume; } };
})();
