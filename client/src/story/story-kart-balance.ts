/**
 * Story-only restoration for the captured G3, R4 and PRO generations.
 *
 * Original-era measurements at the higher speed channel used by the story
 * footage: G3 ~200 km/h flat, R4 ~206-208, PRO ~209-212. The modern CN
 * capture stored in vehicle-physics is lower (G3 ~191, R4 ~194, PRO ~196 in
 * the flat harness), so fixed old karts cannot keep up with original-speed
 * story recordings. Restore those three generations only while racing a
 * story mission; garage and multiplayer specifications remain untouched.
 * SR and newer already sit at the later normal-channel pace and are left as is.
 */
export const STORY_G3_IDS: readonly number[] = Object.freeze([3, 8, 13, 18, 23, 100]);
export const STORY_R4_IDS: readonly number[] = Object.freeze([
  4, 9, 14, 19, 24, 31, 55, 112, 116, 118, 119, 120, 121, 124, 130, 134, 141,
]);
/** PRO karts fixed by story missions (including the two themed PRO karts and the pirate ship). */
export const STORY_PRO_IDS: readonly number[] = Object.freeze([5, 10, 15, 20, 25, 38, 40, 64]);

interface StoryKartSpec {
  dragFactor: number;
  forwardAccel: number;
  startForwardAccelItem: number;
  startForwardAccelSpeed: number;
}
interface LegacyTuning { drag: number; accel: number; start: number }
const TUNING: ReadonlyMap<number, LegacyTuning> = new Map([
  ...STORY_G3_IDS.map((id): [number, LegacyTuning] => [id, { drag: -0.05, accel: 180, start: 280 }]),
  ...STORY_R4_IDS.map((id): [number, LegacyTuning] => [id, { drag: -0.075, accel: 180, start: 380 }]),
  ...STORY_PRO_IDS.map((id): [number, LegacyTuning] => [id, { drag: -0.09, accel: 200, start: 450 }]),
]);

export function restoreStoryKart<T extends StoryKartSpec>(itemId: number, spec: T): T {
  const tuning = TUNING.get(itemId);
  if (!tuning) return spec;
  const f = Math.fround;
  return {
    ...spec,
    dragFactor: f(spec.dragFactor + tuning.drag),
    forwardAccel: f(spec.forwardAccel + tuning.accel),
    startForwardAccelItem: f(spec.startForwardAccelItem + tuning.start),
    startForwardAccelSpeed: f(spec.startForwardAccelSpeed + tuning.start),
  };
}