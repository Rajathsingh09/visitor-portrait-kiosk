// Tiny synthesised sound set (no audio files). Web Audio, one shared context.
import { SOUND_VOLUME } from "./settings";

let ctx = null;
let master = null;

function audio() {
  if (typeof window === "undefined" || SOUND_VOLUME <= 0) return null;
  if (!ctx) {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return null;
    ctx = new Context();
    master = ctx.createGain();
    master.gain.value = SOUND_VOLUME;
    const limiter = ctx.createDynamicsCompressor();
    master.connect(limiter).connect(ctx.destination);
  }
  if (ctx.state === "suspended") ctx.resume();
  return ctx;
}

function tone(freq, { at = 0, dur = 0.12, type = "sine", gain = 0.3, to = null, attack = 0.005 } = {}) {
  const c = audio(); if (!c) return;
  const t = c.currentTime + at;
  const osc = c.createOscillator();
  const g = c.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, t);
  if (to) osc.frequency.exponentialRampToValueAtTime(to, t + dur);
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(gain, t + attack);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  osc.connect(g).connect(master);
  osc.start(t); osc.stop(t + dur + 0.02);
}

function noise({ at = 0, dur = 0.1, gain = 0.25, from = 2000, to = null, q = 0.8, type = "bandpass" } = {}) {
  const c = audio(); if (!c) return;
  const t = c.currentTime + at;
  const length = Math.ceil(c.sampleRate * dur);
  const buffer = c.createBuffer(1, length, c.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < length; i++) data[i] = Math.random() * 2 - 1;
  const src = c.createBufferSource();
  src.buffer = buffer;
  const filter = c.createBiquadFilter();
  filter.type = type; filter.Q.value = q;
  filter.frequency.setValueAtTime(from, t);
  if (to) filter.frequency.exponentialRampToValueAtTime(to, t + dur);
  const g = c.createGain();
  g.gain.setValueAtTime(gain, t);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  src.connect(filter).connect(g).connect(master);
  src.start(t); src.stop(t + dur);
}

export const sound = {
  unlock: () => audio(),
  tap: () => { tone(620, { dur: 0.07, type: "triangle", gain: 0.35 }); },
  toggle: () => { tone(900, { dur: 0.05, type: "square", gain: 0.12 }); tone(1350, { at: 0.03, dur: 0.05, type: "square", gain: 0.08 }); },
  back: () => { tone(560, { dur: 0.08, type: "triangle", gain: 0.3, to: 380 }); },
  tick: () => { tone(1040, { dur: 0.09, type: "sine", gain: 0.4 }); },
  shutter: () => { noise({ dur: 0.06, gain: 0.5, from: 3500, type: "highpass" }); tone(1800, { dur: 0.03, type: "square", gain: 0.12 }); noise({ at: 0.07, dur: 0.05, gain: 0.35, from: 2500, type: "highpass" }); },
  rise: () => { noise({ dur: 0.22, gain: 0.22, from: 400, to: 1800, q: 1.2 }); },
  drop: () => { noise({ dur: 0.2, gain: 0.2, from: 1600, to: 350, q: 1.2 }); },
  pick: () => { tone(660, { dur: 0.08, type: "triangle", gain: 0.3 }); tone(990, { at: 0.06, dur: 0.1, type: "triangle", gain: 0.3 }); },
  keyboard: () => { tone(520, { dur: 0.06, type: "sine", gain: 0.22 }); },
  dim: () => { tone(300, { dur: 0.18, type: "sine", gain: 0.2, to: 220 }); },
  confirm: () => { [523, 659, 784].forEach((f, i) => tone(f, { at: i * 0.07, dur: 0.22, type: "triangle", gain: 0.28 })); },
  done: () => { [784, 988, 1175, 1568].forEach((f, i) => tone(f, { at: i * 0.11, dur: 0.6, type: "sine", gain: 0.3 })); },
  error: () => { tone(330, { dur: 0.16, type: "square", gain: 0.12 }); tone(220, { at: 0.15, dur: 0.24, type: "square", gain: 0.12 }); },
  ready: () => { tone(880, { dur: 0.5, type: "sine", gain: 0.3 }); tone(1320, { at: 0.08, dur: 0.6, type: "sine", gain: 0.22 }); },
  alert: () => { tone(740, { dur: 0.14, type: "triangle", gain: 0.3 }); tone(740, { at: 0.2, dur: 0.14, type: "triangle", gain: 0.3 }); },
};
