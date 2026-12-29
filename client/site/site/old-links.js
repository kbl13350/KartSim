// The game used to be the page at "/". Links, bookmarks and tabs from then still have to reach it.
(() => {
  const { pathname, search, hash } = location;
  // A web server that answers every unknown path with this page would show it under /play/ too.
  if (pathname === "/play" || pathname === "/play/") return location.replace("/play/index.html" + search + hash);
  if (pathname !== "/" && pathname !== "/index.html") return;
  const params = new URLSearchParams(search);
  if (["testmap", "ghost-debug"].some((name) => params.has(name))) return location.replace("/play/" + search + hash);
  // Installed on the home screen, "/" was the game.
  if (!document.referrer && !hash && !params.has("lang") &&
      (navigator.standalone || matchMedia("(display-mode: standalone)").matches || matchMedia("(display-mode: fullscreen)").matches))
    return location.replace("/play/" + search);
  // A tab with the game of that time reloads itself when the page at "/" names another script than its own, and leaves this mark.
  try {
    const marks = Object.keys(sessionStorage).filter((key) => key.startsWith("kart-frontend-reload:") && key.endsWith("/site/site.js"));
    if (!marks.length || performance.getEntriesByType("navigation")[0]?.type !== "reload") return;
    marks.forEach((key) => sessionStorage.removeItem(key));
    location.replace("/play/");
  } catch { /* no storage: nothing to follow */ }
})();
