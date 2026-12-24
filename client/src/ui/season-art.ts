import art from "./season-art.json";

// Release dates use Beijing time. The exported end is the first millisecond
// after the final displayed second, including the 05:59:59 boundary.
function active({ from, until }: { from: number; until: number }, now: number): boolean {
  return (!from || from <= now) && (!until || now < until);
}

export function loadingArt(now: number, width = 1600): string {
  const row = art.loading.find((entry) => active(entry, now))!;
  return width >= 1920 ? row.large : width <= 1400 ? row.small : row.normal;
}

export function lobbyIllustrations(now: number) {
  return art.promotions.filter((entry) => entry.weight > 0 && active(entry, now)).map((entry) => entry.name);
}

export function lobbyAnnouncement(now: number) {
  return art.popup.find((entry) => active(entry, now));
}

export function startupIllustration(now: number) {
  return loadingArt(now).startsWith("2026판다_")
    ? "/ui/loading/panda-1600.png"
    : "/ui/loading/race-loading-1600.png";
}
