// What the characters and the flying pets have in common: toon parts, some of them skinned, and clips of their bones.
import { BufferAttribute, BufferGeometry } from "three";
import { Pack } from "./pack.js";

export const skeleton = source => source.bones.map((bone, at) => ({ parent: at && bone.enabled ? bone.parentIndex : -1, still: at > 0 && !bone.enabled }));

/** A node's mesh with the corners of its triangles in the original's order, which the outline counts by, and what holds it. */
export function toonPart(pack, node) {
  const source = node.geometry.value, skinned = !!source.bones, known = new Map(), indices = [];
  const positions = [], normals = [], uvs = [], holds = [], weights = [];
  const faces = skinned ? source.triangles.map(one => ({ corners: one.wedgeIndices, points: one.positionIndices, winding: one.winding,
    adjacentFaceIndices: one.adjacentTriangleIndices, outlineOpenEdge: one.unknown13 })) : source.faces.map(one => ({ ...one, corners: one.texcoordIndices, points: one.positionIndices }));
  for (const { corners, points } of faces) corners.forEach((corner, at) => {
    const key = `${points[at]}|${corner}`;
    if (!known.has(key)) {
      known.set(key, known.size);
      const uv = skinned ? source.wedges[corner] : source.texcoords[corner];
      const vertex = skinned ? source.vertices[uv.skinVertexIndex] : { position: source.positions[points[at]], normal: source.normals[uv.normalIndex] };
      positions.push(...vertex.position); normals.push(...vertex.normal); uvs.push(uv.u, uv.v);
      const single = vertex.bone1 === 65535;
      holds.push(vertex.bone0, single || vertex.bone1 >= source.bones?.length ? 0 : vertex.bone1); weights.push(single ? 1 : vertex.weight0, single ? 0 : vertex.weight1);
    }
    indices.push(known.get(key));
  });
  const geometry = new BufferGeometry().setIndex(indices);
  for (const [name, values, size] of [["position", positions, 3], ["normal", normals, 3], ["uv", uvs, 2]]) geometry.setAttribute(name, new BufferAttribute(new Float32Array(values), size));
  return { mesh: pack.mesh(node.name || "rider", Pack.toon({ name: node.name, geometry }, { faces })),
    ...skinned && { bones: pack.blob(new Uint32Array(holds)), weights: pack.blob(new Float32Array(weights)),
      binds: pack.blob(new Float32Array(source.bones.flatMap(({ inverseBind: m }) => [m[0], m[4], m[8], 0, m[1], m[5], m[9], 0, m[2], m[6], m[10], 0, m[3], m[7], m[11], 1]))) } };
}

/** The keys of all bones and of the faces that go with them. `first`: only where they begin. */
export function motionClip(pack, name, clip, first = false) {
  const base = clip.rootChannel.value.base, tracks = clip.channels.map(channel => channel.value);
  for (const track of tracks) if (track.base.phase !== 0 || track.base.frequency !== 1 || track.base.cycleMode !== base.cycleMode) throw Error(`${name}: its channels do not run together`);
  if (base.phase !== 0 || base.frequency !== 1 || base.cycleMode === 1) throw Error(`${name}: a clock of its own`);
  const view = record => new DataView(record.buffer, record.byteOffset), counts = [], keys = [];
  const records = track => (track?.value.records ?? []).slice(0, first ? 1 : undefined);
  for (const track of tracks) {
    const position = records(track.position), rotation = records(track.rotation);
    counts.push(position.length, rotation.length);
    for (const record of position) keys.push(view(record).getUint32(0, true), ...[4, 8, 12].map(at => view(record).getFloat32(at, true)));
    for (const record of rotation) keys.push(view(record).getUint32(0, true), ...[8, 12, 16, 4].map(at => view(record).getFloat32(at, true)));
  }
  const root = clip.rootChannel.value.keys.value.records.map(view);
  return { name, loop: base.cycleMode === 0, span: clip.header[2], counts, keys: pack.blob(new Float32Array(keys)),
    faceTimes: root.map(key => key.getUint32(0, true)), faces: root.map(key => clip.map[key.getInt32(4, true)]) };
}
