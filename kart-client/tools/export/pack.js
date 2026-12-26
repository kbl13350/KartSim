// Collects meshes, materials and textures from three.js objects into one pack: a JSON document plus one binary blob.
// Everything stays in the web game's frame (right-handed, y up); the Unity side mirrors it.
import { DataTexture, Matrix3, Vector3 } from "three";
import { decodeCompressedTexture } from "@game/generated/formats.js";

export class Pack {
  chunks = []; size = 0; textures = []; materials = []; meshes = []; warnings = new Set();
  #textureIds = new Map(); #materialIds = new Map(); #paints;

  /** `paints`: for a texture's uuid the same texture in the two test paints (load.js inPaints). */
  constructor(paints = new Map()) { this.#paints = paints; }

  blob(typed) {
    const bytes = new Uint8Array(typed.buffer, typed.byteOffset, typed.byteLength).slice();
    const at = this.size, padding = (4 - bytes.length % 4) % 4;
    this.chunks.push(bytes, new Uint8Array(padding)); this.size += bytes.length + padding;
    return { at, bytes: bytes.length };
  }

  static pixels(texture) {
    if (texture.isCompressedTexture) decodeCompressedTexture(texture, { extensions: { has: () => false } });
    const image = texture.isCompressedTexture ? texture.mipmaps[0] : texture.image;
    let pixels = image?.data;
    if (!pixels) {
      const canvas = new OffscreenCanvas(image.width, image.height), context = canvas.getContext("2d", { willReadFrequently: true });
      context.drawImage(image, 0, 0); pixels = context.getImageData(0, 0, image.width, image.height).data;
    }
    if (pixels.length !== image.width * image.height * 4)
      throw Error(`texture ${texture.name}: ${pixels.length} bytes for ${image.width}x${image.height}`);
    // Only .jpg pictures have flipY set, and those are ImageBitmaps, which WebGL never turns over.
    return { image, pixels };
  }

  /** How much of the first and the second paint colour is in each pixel (red and green), or nothing if there is none. */
  #weights(texture, pixels) {
    const painted = this.#paints.get(texture.uuid)?.map(other => Pack.pixels(other).pixels);
    if (!painted) return undefined;
    const weights = new Uint8Array(pixels.length);
    let any = false;
    for (let at = 0; at < pixels.length; at += 4) {
      weights[at + 3] = 255;
      for (let which = 0; which < 2; which++) {
        const weight = painted[which][at + 1] - pixels[at + 1];
        if (weight > 2) { weights[at + which] = weight; any = true; }
      }
    }
    return any ? weights : undefined;
  }

  /**
   * The smaller pictures a DDS file brings along, if they are not simply smaller: the night tracks were painted dark in the
   * large picture only, so from some metres on the web client shows them by day.
   */
  static levels(texture) {
    if (!texture.isCompressedTexture || texture.generateMipmaps || texture.mipmaps.length < 2 || [1003, 1006].includes(texture.minFilter)) return [];
    const [large, ...levels] = texture.mipmaps;
    // How far (0 to 255) the smaller picture's pixels are from the mean of those that they stand for.
    const distance = ({ data, width, height }) => {
      const across = large.width / width, down = large.height / height;
      let sum = 0;
      for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) for (let c = 0; c < 4; c++) {
        let mean = 0;
        for (let v = 0; v < down; v++) for (let u = 0; u < across; u++) mean += large.data[((y * down + v) * large.width + x * across + u) * 4 + c];
        sum += Math.abs(mean / (across * down) - data[(y * width + x) * 4 + c]);
      }
      return sum / (width * height * 4);
    };
    return levels.slice(0, 4).some(level => distance(level) > 6) ? levels : [];
  }

  texture(texture) {
    if (!texture) return -1;
    if (this.#textureIds.has(texture.uuid)) return this.#textureIds.get(texture.uuid);
    const { image, pixels } = Pack.pixels(texture), weights = this.#weights(texture, pixels);
    const id = this.textures.length;
    // three's wrapping constants: 1000 repeat, 1001 clamp, 1002 mirror. Its filter 1003 is nearest.
    const wrap = value => value === 1000 ? 0 : value === 1002 ? 2 : 1;
    this.textures.push({ name: texture.name ?? "", width: image.width, height: image.height, wrapU: wrap(texture.wrapS), wrapV: wrap(texture.wrapT),
      point: texture.magFilter === 1003, mips: texture.minFilter !== 1003 && texture.minFilter !== 1006 && (texture.generateMipmaps || texture.mipmaps.length > 1),
      levels: Pack.levels(texture).map(({ width, height, data }) => ({ width, height, data: this.blob(new Uint8Array(data.buffer, data.byteOffset, data.length)) })),
      data: this.blob(new Uint8Array(pixels.buffer, pixels.byteOffset, pixels.length)), paint: weights ? this.blob(weights) : { at: 0, bytes: 0 } });
    this.#textureIds.set(texture.uuid, id);
    return id;
  }

  material(material, environment, sky = false) {
    const key = `${material.uuid}|${sky}`;
    if (this.#materialIds.has(key)) return this.#materialIds.get(key);
    const u = material.uniforms, toon = u.toonEnv !== undefined, value = name => u[name]?.value;
    const id = this.materials.length;
    const color = value("materialColor"), uv = value("uvOffsetScale");
    this.materials.push({
      name: material.name, toon, texture: this.texture(value("baseMap")),
      environment: toon ? this.texture(environment) : -1,
      projection: toon ? value("normalProjectionEnabled") : 0,
      normalUv: toon ? value("normalUvOffset").toArray() : [0, 0],
      textureEnabled: value("textureEnabled") ?? 1, lighting: value("lightingEnabled") ?? 0, textureOperation: value("textureOperation") ?? 1,
      textureAlpha: value("textureAlpha") ?? 1, currentAlpha: value("currentAlpha") ?? 1, lightFactor: value("lightFactor") ?? 1,
      color: color ? color.toArray() : [1, 1, 1, 1],
      alphaTest: value("alphaTestEnabled"), alphaFunction: value("alphaFunction"), alphaReference: value("alphaReference"),
      uvAnimated: value("uvControllerEnabled") ?? 0, uv: uv ? uv.toArray() : [0, 0, 1, 1], uvRotation: value("uvRotation") ?? 0, uvSpeed: [0, 0],
      // three's own constants: blending 0 none / 5 custom, blend factors 200.., depth functions 0.., side 0 front / 1 back / 2 both.
      blend: material.transparent && material.blending !== 0, source: material.blendSrc, destination: material.blendDst,
      depthWrite: material.depthWrite, depthTest: material.depthTest, depthFunction: material.depthFunc, side: material.side, sky,
    });
    this.#materialIds.set(key, id);
    return id;
  }

  /** The vertices in use, compacted. `matrix` bakes a transform into them. Scenery meshes draw a range of a shared buffer. */
  static geometry(mesh, matrix) {
    const g = mesh.geometry, position = g.attributes.position, normal = g.attributes.normal, uv = g.attributes.uv, color = g.attributes.primaryColor;
    const index = g.index?.array, total = index ? index.length : position.count;
    const start = g.drawRange.start, count = Math.min(g.drawRange.count, total - start), remap = new Map();
    const out = { positions: [], normals: [], uvs: [], colors: [], indices: [] };
    const p = new Vector3(), n = new Vector3(), rotation = matrix ? new Matrix3().getNormalMatrix(matrix) : undefined;
    // Some roads have broken points (NaN). WebGL leaves out their triangles; Unity would leave out the whole mesh.
    const whole = source => Number.isFinite(position.getX(source) + position.getY(source) + position.getZ(source));
    for (let i = start; i < start + count; i++) {
      if ((i - start) % 3 === 0 && ![0, 1, 2].every(next => whole(index ? index[i + next] : i + next))) { i += 2; continue; }
      const source = index ? index[i] : i;
      let target = remap.get(source);
      if (target === undefined) {
        target = remap.size; remap.set(source, target);
        p.fromBufferAttribute(position, source); if (matrix) p.applyMatrix4(matrix);
        if (normal) { n.fromBufferAttribute(normal, source); if (matrix) n.applyMatrix3(rotation).normalize(); } else n.set(0, 1, 0);
        out.positions.push(p.x, p.y, p.z); out.normals.push(n.x || 0, n.y || 0, n.z || 0);
        out.uvs.push(uv?.getX(source) || 0, uv?.getY(source) || 0);
        out.colors.push(...(color ? [color.getX(source), color.getY(source), color.getZ(source), color.getW(source)] : [1, 1, 1, 1]));
      }
      out.indices.push(target);
    }
    // three turns the front of a mirrored object around; baked into the vertices, its triangles have to turn.
    if (matrix && matrix.determinant() < 0)
      for (let i = 0; i < out.indices.length; i += 3) [out.indices[i + 1], out.indices[i + 2]] = [out.indices[i + 2], out.indices[i + 1]];
    return out;
  }

  /**
   * The same for a toon part of the game's `faces`: the two-sided ones come last (`twoSided` tells how many; the others
   * are never seen from behind), and `edges` lists where the dark outline may run: two vertices and the faces on both
   * sides, 65535 for none.
   */
  static toon(mesh, { faces }) {
    const geometry = Pack.geometry(mesh), order = [...faces.keys()].sort((a, b) => !!faces[a].winding - !!faces[b].winding || a - b), place = [];
    if (!geometry.indices.length) return { ...geometry, edges: [], twoSided: 0 };  // kart 29 has a part whose corners are nowhere
    if (geometry.indices.length !== faces.length * 3) throw Error(`${mesh.name}: ${geometry.indices.length} indices for ${faces.length} faces`);
    order.forEach((face, at) => { place[face] = at; });
    const indices = order.flatMap(face => geometry.indices.slice(face * 3, face * 3 + 3)), edges = [];
    faces.forEach((face, own) => {
      for (let edge = 0; edge < 3; edge++) {
        const other = face.adjacentFaceIndices[edge], open = other === 65535;
        if (open ? !face.outlineOpenEdge : other < own && faces[other].adjacentFaceIndices.includes(own)) continue;
        edges.push(geometry.indices[own * 3 + edge], geometry.indices[own * 3 + (edge + 1) % 3], place[own], open ? 65535 : place[other]);
      }
    });
    return { ...geometry, indices, edges, twoSided: faces.filter(face => face.winding).length };
  }

  static merge(list) {
    const out = { positions: [], normals: [], uvs: [], colors: [], indices: [] };
    for (const part of list) {
      const base = out.positions.length / 3;
      for (const name of ["positions", "normals", "uvs", "colors"]) for (const value of part[name]) out[name].push(value);
      for (const index of part.indices) out.indices.push(index + base);
    }
    return out;
  }

  mesh(name, geometry) {
    const f = values => this.blob(new Float32Array(values));
    this.meshes.push({ name, vertices: geometry.positions.length / 3, positions: f(geometry.positions), normals: f(geometry.normals),
      uvs: f(geometry.uvs), colors: f(geometry.colors), indices: this.blob(new Uint32Array(geometry.indices)),
      twoSided: geometry.twoSided ?? 0, edges: this.blob(new Uint16Array(geometry.edges ?? [])) });
    return this.meshes.length - 1;
  }

  /** The pack in its parts, for exportEach() to post. */
  body(document) {
    const json = new TextEncoder().encode(JSON.stringify({ ...document, textures: this.textures, materials: this.materials,
      meshes: this.meshes, warnings: [...this.warnings] }));
    const length = new Uint8Array(new Uint32Array([json.length]).buffer);
    return [length, json, ...this.chunks];
  }
}
