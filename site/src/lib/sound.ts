// A thermal printer, made in the browser (Web Audio): no sound files.

let enabled = true;
let context: AudioContext | null = null;
let noise: AudioBuffer | null = null;

function ready(): AudioContext | null {
  if (!enabled) return null;
  try {
    const Context = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    context ??= new Context();
    if (context.state === "suspended") void context.resume();
    if (!noise) {
      noise = context.createBuffer(1, context.sampleRate, context.sampleRate);
      const data = noise.getChannelData(0);
      for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
    }
    return context;
  } catch {
    return null;
  }
}

function noiseSource(ctx: AudioContext): AudioBufferSourceNode {
  const source = ctx.createBufferSource();
  source.buffer = noise;
  source.loop = true;
  return source;
}

function crackle(count: number, span: number, loudness: number, low: number, high: number) {
  const ctx = ready();
  if (!ctx) return;
  const start = ctx.currentTime + 0.01;
  for (let i = 0; i < count; i += 1) {
    const t = start + Math.random() * span;
    const source = noiseSource(ctx);
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = low + Math.random() * (high - low);
    filter.Q.value = 1.2 + Math.random() * 2;
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.linearRampToValueAtTime(loudness * (0.5 + Math.random() * 0.5), t + 0.004);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.03 + Math.random() * 0.05);
    source.connect(filter).connect(gain).connect(ctx.destination);
    source.start(t, Math.random() * 0.5);
    source.stop(t + 0.1);
  }
}

export const sound = {
  setEnabled(on: boolean) { enabled = on; },

  /** Browsers allow audio only after a user gesture; call this on the first one. */
  unlock() { ready(); },

  /** Motor hum plus one head "tick" per printed line. */
  print(ms: number, steps: number) {
    const ctx = ready();
    if (!ctx) return;
    const start = ctx.currentTime + 0.02;
    const duration = ms / 1000;
    const end = start + duration;
    const master = ctx.createGain();
    master.gain.value = 0.55;
    master.connect(ctx.destination);

    const motor = ctx.createOscillator();
    motor.type = "sawtooth";
    motor.frequency.setValueAtTime(88, start);
    motor.frequency.linearRampToValueAtTime(96, end);
    const motorFilter = ctx.createBiquadFilter();
    motorFilter.type = "lowpass";
    motorFilter.frequency.value = 380;
    const motorGain = ctx.createGain();
    motorGain.gain.setValueAtTime(0, start);
    motorGain.gain.linearRampToValueAtTime(0.05, start + 0.06);
    motorGain.gain.setValueAtTime(0.05, end - 0.06);
    motorGain.gain.linearRampToValueAtTime(0, end);
    motor.connect(motorFilter).connect(motorGain).connect(master);
    motor.start(start);
    motor.stop(end + 0.05);

    const head = noiseSource(ctx);
    const headFilter = ctx.createBiquadFilter();
    headFilter.type = "bandpass";
    headFilter.frequency.value = 3200;
    headFilter.Q.value = 0.8;
    const headGain = ctx.createGain();
    headGain.gain.setValueAtTime(0.0001, start);
    const step = duration / steps;
    for (let i = 0; i < steps; i += 1) {
      const t = start + i * step;
      headGain.gain.setValueAtTime(0.0001, t);
      headGain.gain.linearRampToValueAtTime(0.16 + Math.random() * 0.1, t + 0.003);
      headGain.gain.exponentialRampToValueAtTime(0.0001, t + Math.min(step * 0.75, 0.028));
    }
    head.connect(headFilter).connect(headGain).connect(master);
    head.start(start);
    head.stop(end + 0.05);
  },

  /** A short paper rip: noise swept downwards, with a crackle. */
  tear() {
    const ctx = ready();
    if (!ctx) return;
    const start = ctx.currentTime + 0.01;
    const rip = noiseSource(ctx);
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.Q.value = 1.4;
    filter.frequency.setValueAtTime(5200, start);
    filter.frequency.exponentialRampToValueAtTime(1300, start + 0.24);
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, start);
    for (let i = 0; i < 9; i += 1) {
      const t = start + i * 0.026;
      gain.gain.linearRampToValueAtTime(0.35 + Math.random() * 0.25, t + 0.006);
      gain.gain.linearRampToValueAtTime(0.08, t + 0.02);
    }
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.3);
    rip.connect(filter).connect(gain).connect(ctx.destination);
    rip.start(start);
    rip.stop(start + 0.32);
  },

  /** The rubber stamp: a low thud and a dry click. */
  stamp() {
    const ctx = ready();
    if (!ctx) return;
    const start = ctx.currentTime + 0.005;
    const thud = ctx.createOscillator();
    thud.type = "sine";
    thud.frequency.setValueAtTime(150, start);
    thud.frequency.exponentialRampToValueAtTime(48, start + 0.14);
    const thudGain = ctx.createGain();
    thudGain.gain.setValueAtTime(0.5, start);
    thudGain.gain.exponentialRampToValueAtTime(0.0001, start + 0.18);
    thud.connect(thudGain).connect(ctx.destination);
    thud.start(start);
    thud.stop(start + 0.2);
    const click = noiseSource(ctx);
    const clickFilter = ctx.createBiquadFilter();
    clickFilter.type = "highpass";
    clickFilter.frequency.value = 1800;
    const clickGain = ctx.createGain();
    clickGain.gain.setValueAtTime(0.25, start);
    clickGain.gain.exponentialRampToValueAtTime(0.0001, start + 0.025);
    click.connect(clickFilter).connect(clickGain).connect(ctx.destination);
    click.start(start);
    click.stop(start + 0.03);
  },

  /** A barcode scanner's two-tone beep, when reading starts. */
  beep() {
    const ctx = ready();
    if (!ctx) return;
    const start = ctx.currentTime + 0.01;
    ([[1760, 0], [2350, 0.075]] as const).forEach(([frequency, offset]) => {
      const tone = ctx.createOscillator();
      tone.type = "square";
      tone.frequency.value = frequency;
      const filter = ctx.createBiquadFilter();
      filter.type = "lowpass";
      filter.frequency.value = 3200;
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(0.0001, start + offset);
      gain.gain.linearRampToValueAtTime(0.07, start + offset + 0.006);
      gain.gain.setValueAtTime(0.07, start + offset + 0.06);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + offset + 0.075);
      tone.connect(filter).connect(gain).connect(ctx.destination);
      tone.start(start + offset);
      tone.stop(start + offset + 0.09);
    });
  },

  /** Crumpling: a burst of dry crackles. */
  crumple() { crackle(16, 0.38, 0.32, 1800, 6200); },
  /** Unfolding: fewer, softer ones. */
  unfold() { crackle(7, 0.45, 0.16, 900, 3200); },
};
