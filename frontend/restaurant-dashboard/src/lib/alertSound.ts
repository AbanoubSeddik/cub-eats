// Missed-order alert sounds, synthesized with the Web Audio API — no binary
// audio assets to ship, cache or license (see CLAUDE.md's "Missed-order
// escalation" section).
//
// Browsers refuse to start audio until the page has had a user gesture
// (autoplay policy). A single shared AudioContext is created lazily and
// `unlockAudio()` must be called from inside a click/tap/keydown handler to
// move it to "running"; until then every play*() call is a silent no-op and
// the dashboard shows its "Enable sound alerts" warning banner instead.

let ctx: AudioContext | null = null;

function getContext(): AudioContext | null {
  if (ctx) return ctx;
  const Ctor: typeof AudioContext | undefined =
    window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  ctx = new Ctor();
  return ctx;
}

/** True once the browser will actually let us make sound. */
export function isAudioRunning(): boolean {
  return ctx?.state === "running";
}

/** Subscribe to the context's running/suspended changes (e.g. the OS
 *  suspending audio, or a gesture resuming it). Returns an unsubscribe. */
export function onAudioStateChange(listener: () => void): () => void {
  const context = getContext();
  if (!context) return () => {};
  context.addEventListener("statechange", listener);
  return () => context.removeEventListener("statechange", listener);
}

/** Call from a user-gesture handler. Resolves true if audio is now running. */
export async function unlockAudio(): Promise<boolean> {
  const context = getContext();
  if (!context) return false;
  if (context.state !== "running") {
    try {
      await context.resume();
    } catch {
      return false;
    }
  }
  return context.state === "running";
}

function tone(context: AudioContext, { freq, start, duration, type, peak }: {
  freq: number;
  start: number;
  duration: number;
  type: OscillatorType;
  peak: number;
}) {
  const osc = context.createOscillator();
  const gain = context.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, start);
  // Short attack/release ramps — an instant on/off clicks audibly.
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(peak, start + 0.01);
  gain.gain.setValueAtTime(peak, start + duration - 0.03);
  gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  osc.connect(gain).connect(context.destination);
  osc.start(start);
  osc.stop(start + duration + 0.02);
}

/** Soft two-note "ding-dong" for every new order — noticeable, not alarming. */
export function playNewOrderChime() {
  if (!ctx || ctx.state !== "running") return;
  const t = ctx.currentTime;
  tone(ctx, { freq: 784, start: t, duration: 0.22, type: "sine", peak: 0.25 });
  tone(ctx, { freq: 1175, start: t + 0.2, duration: 0.35, type: "sine", peak: 0.25 });
}

/** One ~1s burst of a loud, harsh two-tone alarm (square wave, alternating
 *  pitch — deliberately unpleasant so it cuts through a noisy kitchen).
 *  The caller repeats it on an interval while any order is overdue. */
export function playOverdueAlarmBurst() {
  if (!ctx || ctx.state !== "running") return;
  const t = ctx.currentTime;
  for (let i = 0; i < 6; i++) {
    tone(ctx, { freq: i % 2 === 0 ? 1046 : 784, start: t + i * 0.16, duration: 0.14, type: "square", peak: 0.5 });
  }
}
