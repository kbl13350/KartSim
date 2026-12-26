/**
 * The path of the game's page on its origin, with a slash at the end or `/`.
 * A build has the official site at `/` and names the game's path in the game
 * page and in the map editor (tools/add-site.mjs); without that tag, as on
 * the dev server, the game is at `/`.
 */
export function gamePath(): string {
  const path = document.querySelector<HTMLMetaElement>('meta[name="kart-game-path"]')?.content;
  return path?.startsWith("/") ? path : "/";
}
