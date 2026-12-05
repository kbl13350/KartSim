// The page's clock, made steppable. The game reads the time with performance.now() and advances its physics by
// however many milliseconds passed since the last frame; the driver was trained on steps of exactly 16 ms. While
// held, this clock advances one whole step on a timer so the race follows real time even on a 60 Hz display; the
// game already renders on display frames and simulates on its unlocked message tasks between them. Not held, it is
// the real clock (shifted so that it never jumps).
// Loaded before the game (first import of src/main.ts, see vite.ai.config.ts).

const realNow = performance.now.bind(performance);
const realRequestFrame = window.requestAnimationFrame.bind(window);

let held = false;
let stepMs = 16;
/** The page time while held (whole ms). */
let frozen = 0;
/** Page time minus real time while not held. */
let shift = 0;
let lastFrame = NaN;
let extra = 0;
let onStep: (() => void) | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;
/** Real time at which the next whole step is due. */
let nextStepAt = 0;
/** Display frames and steps since the clock was last taken hold of (the self-test reads them). */
let frames = 0, steps = 0;

function pageNow(): number { return held ? frozen : realNow() + shift; }

function frame(real: number): void {
  if (real === lastFrame) return;  // several callbacks of one display frame
  lastFrame = real;
  if (held) frames++;
}

function scheduleStep(): void {
  if (!held) return;
  timer = setTimeout(() => {
    timer = undefined;
    if (!held) return;
    if (document.visibilityState === "hidden") {
      nextStepAt = realNow() + stepMs;
      scheduleStep();
      return;
    }
    const now = realNow();
    if (now + 0.5 < nextStepAt) { scheduleStep(); return; }
    frozen += stepMs + extra;
    extra = 0;
    steps++;
    onStep?.();
    nextStepAt += stepMs;
    // A late timer catches up with a short next delay, but never jump two steps into one game frame.
    if (nextStepAt < now) nextStepAt = now + 1;
    scheduleStep();
  }, Math.max(0, nextStepAt - realNow()));
}

performance.now = pageNow;
window.requestAnimationFrame = callback => realRequestFrame(real => { frame(real); callback(pageNow()); });

export const clock = {
  get held(): boolean { return held; },
  get frames(): number { return frames; },
  get steps(): number { return steps; },
  /** From now on the page time moves in whole steps. step() runs after every step. */
  hold(ms: number, step?: () => void, nowMs?: number): void {
    stepMs = ms; onStep = step;
    if (held) return;
    frozen = Math.trunc(nowMs ?? pageNow());
    held = true; lastFrame = NaN; extra = 0; frames = 0; steps = 0;
    nextStepAt = realNow() + stepMs;
    scheduleStep();
  },
  /** Back to real time, continuing from the held time. */
  release(): void {
    if (!held) return;
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
    shift = frozen - realNow();
    held = false; onStep = undefined;
  },
  /** Lengthen the next step by this many ms, once (to land a step on a given instant). */
  stretchNext(ms: number): void { extra = ms; },
};
