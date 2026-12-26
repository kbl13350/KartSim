// For ?check=1: plays the exported curves the way the client does (Motion.cs) beside the web client's own scene and
// tells the greatest differences. Billboards and what hangs on them turn with the camera and are left out.
import { Matrix4, Vector3 } from "three";
import { START, between } from "./motion.js";

const value = (bytes, curve, time, out) => {
  const values = new Float32Array(bytes.buffer, bytes.byteOffset + curve.values.at, curve.values.bytes / 4), width = values.length / curve.frames;
  time -= curve.delayMs;
  time = curve.loop ? time - Math.floor(time / curve.periodMs) * curve.periodMs : Math.min(Math.max(time, 0), curve.periodMs);
  const times = new Float32Array(bytes.buffer, bytes.byteOffset + curve.times.at, curve.frames);
  let from = 0, end = curve.frames;
  while (end - from > 1) { const middle = from + end >> 1; if (times[middle] <= time) from = middle; else end = middle; }
  const to = Math.min(from + 1, curve.frames - 1), at = curve.step || to === from ? 0 : (time - times[from]) / (times[to] - times[from]);
  if (width === 16) return between(Array.from(values.subarray(from * 16, from * 16 + 16)), Array.from(values.subarray(to * 16, to * 16 + 16)), at);
  for (let i = 0; i < width; i++) out[i] = values[from * width + i] * (1 - at) + values[to * width + i] * at;
  return out;
};

export async function checkMotion(pack, scene, camera, state, nodes) {
  const store = scene.store, bytes = new Uint8Array(await new Blob(pack.chunks).arrayBuffer()), differences = [], seen = { wrong: 0, asked: 0 };
  const watched = state.map((own, index) => ({ own, index })).filter(({ own }) => own.node !== undefined && (own.moves));
  const facing = own => { for (let at = own.node; at >= 0; at = nodes[at].parent) if (nodes[at].billboard >= 0) return true; return false; };
  scene.reset(START);
  const point = new Vector3(), other = new Vector3();
  // Every picture is played: what runs to and fro turns at most once in a picture of the web client's.
  for (let time = 0, played = 0; time < 200000; time += 97 + time % 1013) {
    for (; played < time; played += 16) scene.update(START + played, camera, 1280, 720);
    scene.update(START + time, camera, 1280, 720);
    const worlds = [], shown = [];
    nodes.forEach((node, at) => {
      const matrix = new Matrix4().fromArray(node.move ? value(bytes, node.move, time, []) : node.matrix);
      worlds[at] = node.parent < 0 ? matrix : worlds[node.parent].clone().multiply(matrix);
      shown[at] = (node.parent < 0 || shown[node.parent]) && (!node.seen || value(bytes, node.seen, time, [])[0] !== 0);
    });
    for (const { own, index } of watched) {
      seen.asked++;
      if (shown[own.node] !== (store.enabled[index] !== 0)) { seen.wrong++; continue; }
      if (!shown[own.node] || facing(own)) continue;
      // Compared at a point one step away in each direction, so that turns count too.
      point.set(1, 1, 1).applyMatrix4(worlds[own.node]);
      other.set(1, 1, 1).applyMatrix4(store.clientWorldMatrix[index]);
      differences.push([point.distanceTo(other), store.source[index].name, time]);
    }
  }
  differences.sort((a, b) => b[0] - a[0]);
  const worst = differences[0] ?? [0];
  return `moving nodes ${watched.length}, compared ${differences.length}, median ${(differences[differences.length >> 1]?.[0] ?? 0).toFixed(4)} m, `
    + `99% ${(differences[Math.floor(differences.length / 100)]?.[0] ?? 0).toFixed(3)} m, worst ${worst[0].toFixed(2)} m (${worst[1]} at ${worst[2]} ms), visibility wrong ${seen.wrong} of ${seen.asked}`;
}
