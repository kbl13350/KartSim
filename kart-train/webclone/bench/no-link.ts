// 禁止 Link（--no-link）: which key presses begin a "Link" drift, and the filter that keeps them from being pressed.
//
// What the game does (client/src/driving, client/src/input/driving-input.ts):
//   - A drift begins when the drift key and a direction are down together: on the press of the drift key while a
//     direction is held, or on the press of a direction while a drift key that has not begun a drift is held.
//   - When a drift ends, the kart's 小喷 (the drift-exit instant boost) waits for 0.5 s
//     (runtime.driftLifecycleB50 > 0). A press of 前进 in that time fires it; nothing else does.
// A Link start is a drift begun while that 小喷 is still waiting and 前进 has stayed down: the driver chains the
// next drift without ever letting go of 前进. Starting the next drift with 前进 released (the ordinary 双喷 / 连喷),
// or after the 小喷 has fired or lapsed, is not one. A press of 前进 on the very tick of the drift keys fires the
// 小喷 first (前进 is dispatched before the directions and the drift key), so that is not one either.
//
// The filter works on keys, not on the game's commands: a file of the keys it lets through replays to the same race
// anywhere (the game's AI 榜, 指法重放) without the filter. It only ever keeps the drift key up:
//   - on a Link start, and
//   - when the drift key would go down with no direction held. That press does nothing by itself, but a direction
//     pressed later would begin a drift behind the filter's back; with it left out, that later tick presses the
//     drift key with the direction, which begins the same drift on the same tick and is checked like any other.
//
// One LinkGuard is used by the training environment (kartrl.ts), by the offline page's AI driver (live-driver.ts) and,
// line for line, by kart-native (src/rl.cpp). They must press the same keys on every tick.
//
// It follows the keys a driver holds from one decision to the next, as a 指法 file writes them. When the environment
// puts a fallen kart back on the road it presses the held keys anew by itself (KartEnv); that is not a key of the
// driver's, is in no file, and the guard does not look at it.

export interface LinkKeys { up: boolean; down: boolean; left: boolean; right: boolean; drift: boolean; boost: boolean; exceed: boolean }

export class LinkGuard {
  /** The keys pressed for the last decision. */
  private held: Partial<LinkKeys> = {};
  /** The held drift key has begun a drift (the game's driftStartedThisHold). */
  private started = false;
  /** Link starts that were pressed, and drift presses the filter left out, since reset(). */
  links = 0; blocked = 0;
  /** Whether the last next() pressed a Link start. */
  linked = false;

  reset(): void { this.held = {}; this.started = false; this.links = 0; this.blocked = 0; this.linked = false; }

  /**
   * The keys to press for the coming decision: `want`, or `want` without the drift key.
   * `waiting`: the kart's 小喷 is waiting (runtime.driftLifecycleB50 > 0) before these keys are pressed.
   * `forbid`: the 禁止 Link switch. Without it nothing is changed and Link starts are only counted.
   */
  next(want: LinkKeys, waiting: boolean, forbid: boolean): LinkKeys {
    const held = this.held;
    // 前进 down before and still down: a fresh press would fire the waiting 小喷 before the drift begins.
    const linking = waiting && want.up && !!held.up;
    let keys = want;
    if (forbid && want.drift && !held.drift) {
      const begins = want.left || want.right;
      if (!begins || linking) {
        keys = { ...want, drift: false };
        if (begins) this.blocked++;
      }
    }
    // The game's drift chord, in the order one tick's keys are dispatched: directions, then the drift key.
    let begins = false;
    if (held.drift && !this.started && ((keys.left && !held.left) || (keys.right && !held.right))) {
      this.started = true; begins = true;
    }
    if (keys.drift && !held.drift) {
      if (keys.left || keys.right) { this.started = true; begins = true; }
    } else if (!keys.drift && held.drift) {
      this.started = false;
    }
    this.linked = begins && linking;
    if (this.linked) this.links++;
    this.held = { up: keys.up, down: keys.down, left: keys.left, right: keys.right, drift: keys.drift, boost: keys.boost, exceed: keys.exceed };
    return keys;
  }
}
