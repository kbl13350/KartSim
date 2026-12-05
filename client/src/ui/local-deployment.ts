/**
 * A local deployment: the game opened on the computer that serves it. The AI 训练室 (the training panel of
 * kart-train/) runs on the player's own computer and listens there only, so its entries exist only here.
 * An online deployment never shows them and has no such service.
 */

/** The training panel of kart-train/ (its start script opens the same address). */
export const AI_TRAINING_ROOM_URL = "http://127.0.0.1:8890/";

const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"];

export function isLocalDeployment(
  location: { hostname?: string } | undefined = typeof window === "undefined" ? undefined : window.location,
): boolean {
  return LOCAL_HOSTS.includes(location?.hostname ?? "");
}
