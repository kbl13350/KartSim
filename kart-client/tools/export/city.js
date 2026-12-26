// Files of the game as they are, for tools/city.py:  ?list=track_kartcity/xt_minimap.png,…
import { exportEach } from "./load.js";

exportEach(async ({ library }, item) => {
  const file = library.files.find(entry => entry.virtualPath.toLowerCase() === item);
  if (!file) throw Error(`the game has no ${item}`);
  return file.bytes();
});
