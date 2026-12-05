// How much of the race the viewer draws: which karts get the full presentation, and at what resolution.

/** One race of the game holds eight karts. Up to that many, every kart is drawn in full on every frame. */
export const FULL_DETAIL_KARTS = 8;

/**
 * The detail renderNativeKart() draws one kart with.
 *
 * Up to FULL_DETAIL_KARTS racers it is undefined: every kart gets what the watched kart gets, on screen or not.
 * Outlines, every part of the model, the rider's animation and the booster, tail-lamp and slipstream effects on
 * every frame. Nothing is thinned out because several karts share the race.
 *
 * A larger field (many KSV files merged into one race) keeps the savings the game itself uses for the other
 * karts of a multiplayer race: one outside the view is skipped, a far one loses its outlines and small parts and
 * animates on every second or fourth frame.
 */
export function kartDetail(racers, kart) {
  return racers <= FULL_DETAIL_KARTS ? undefined : kart;
}

/** The game draws at the display's own pixel ratio, up to this many pixels (client application-controls.ts). */
export const GAME_RENDER_PIXELS = 1920 * 1080;
/** The ratio the viewer has always used on a large window; it never goes below this on a sharper display. */
const LARGE_WINDOW_RATIO = 1.5;

/**
 * The renderer's pixel ratio for a viewport of width × height CSS pixels.
 * Where the game would draw at the display's own ratio (the picture fits its pixel budget), so does the viewer:
 * a replay in the panel's window is as sharp as the game on a high-density display. On a larger window the
 * game scales down to its budget; the viewer keeps its 1.5 there rather than going lower.
 */
export function renderPixelRatio(devicePixelRatio, width, height) {
  const display = Math.max(1, Number(devicePixelRatio) || 1);
  const game = Math.sqrt(GAME_RENDER_PIXELS / Math.max(1, width * height));
  return Math.min(display, Math.max(LARGE_WINDOW_RATIO, game));
}
