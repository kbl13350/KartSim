// Runs in the web client before its own code: remembers what is painted on every 2D canvas, so that a page can be
// written down as pictures, colours and texts with their places. See capture.mjs.
(() => {
  const lists = new WeakMap(), P = CanvasRenderingContext2D.prototype, natives = {};
  const of = canvas => { let list = lists.get(canvas); if (!list) lists.set(canvas, list = { ops: [], raw: false, clips: [], path: [], clip: null }); return list; };
  const size = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, "width"), tall = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, "height");
  const forget = canvas => lists.delete(canvas);
  Object.defineProperty(HTMLCanvasElement.prototype, "width", { ...size, set(v) { forget(this); size.set.call(this, v); } });
  Object.defineProperty(HTMLCanvasElement.prototype, "height", { ...tall, set(v) { forget(this); tall.set.call(this, v); } });
  const matrix = c => { const m = natives.getTransform.call(c); return [m.a, m.b, m.c, m.d, m.e, m.f]; };
  const at = (m, x, y) => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
  const box = (m, x, y, w, h) => { const p = [at(m, x, y), at(m, x + w, y), at(m, x, y + h), at(m, x + w, y + h)], X = p.map(q => q[0]), Y = p.map(q => q[1]); return [Math.min(...X), Math.min(...Y), Math.max(...X), Math.max(...Y)]; };
  const meet = (a, b) => a ? [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.min(a[2], b[2]), Math.min(a[3], b[3])] : b;
  const base = (c, list) => ({ m: matrix(c), alpha: c.globalAlpha, clip: list.clip, mix: c.globalCompositeOperation, filter: c.filter });
  const wrap = (name, before) => { natives[name] = P[name]; if (!P[name]) return; P[name] = function (...args) { try { before.call(this, of(this.canvas), ...args); } catch (error) { console.warn("record", name, error); } if (window.__hide?.length && draws.has(name) && hidden(this, name, args)) return; return natives[name].apply(this, args); }; };
  natives.getTransform = P.getTransform;
  // window.__hide = [[left, top, right, bottom, "text" | "all"], …]: what is painted inside these boxes of the page is left out.
  const draws = new Set(["fillText", "strokeText", "drawImage", "fillRect", "strokeRect", "fill", "stroke"]);
  function hidden(c, name, a) {
    const own = c.canvas, place = own.isConnected ? own.getBoundingClientRect() : { left: 0, top: 0, width: own.width, height: own.height };
    if (!own.isConnected && own.width < 1500) return false;  // a picture being made, not the page
    const m = matrix(c), text = name.endsWith("Text"), kx = place.width / own.width, ky = place.height / own.height;
    let b;
    if (text) { const p = at(m, a[1], a[2]); b = [p[0], p[1], p[0], p[1]]; }
    else if (name === "drawImage") b = a.length === 3 ? box(m, a[1], a[2], a[0].width, a[0].height) : a.length === 5 ? box(m, ...a.slice(1)) : box(m, ...a.slice(5));
    else if (name.endsWith("Rect")) b = box(m, ...a);
    else { const points = (lists.get(own)?.path ?? []).filter(p => p[2].length >= 2 && typeof p[2][0] === "number").map(p => at(p[1], p[2][0], p[2][1])); if (!points.length) return false; const X = points.map(p => p[0]), Y = points.map(p => p[1]); b = [Math.min(...X), Math.min(...Y), Math.max(...X), Math.max(...Y)]; }
    b = [place.left + b[0] * kx, place.top + b[1] * ky, place.left + b[2] * kx, place.top + b[3] * ky];
    return window.__hide.some(h => (text || h[4] === "all") && b[0] >= h[0] - .5 && b[1] >= h[1] - .5 && b[2] <= h[2] + .5 && b[3] <= h[3] + .5);
  }
  const solid = new WeakSet(), context = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { if (String(kind).startsWith("webgl")) solid.add(this); return context.call(this, kind, ...rest); };
  window.__isgl = canvas => solid.has(canvas);
  window.__sent = () => [...sent.keys()].map(c => c.toDataURL());
  wrap("save", list => { list.clips.push(list.clip); });
  wrap("restore", list => { if (list.clips.length) list.clip = list.clips.pop(); });
  wrap("beginPath", list => { list.path = []; });
  for (const name of ["moveTo", "lineTo", "rect", "roundRect", "arc", "arcTo", "ellipse", "bezierCurveTo", "quadraticCurveTo", "closePath"])
    wrap(name, function (list, ...args) { list.path.push([name, matrix(this), args]); });
  wrap("clip", function (list, path) { if (path instanceof Path2D) return; const boxes = list.path.filter(p => p[0] === "rect" || p[0] === "roundRect").map(p => box(p[1], ...p[2])); if (boxes.length) list.clip = meet(list.clip, boxes[0]); else if (list.path.length) { const xs = [], ys = []; for (const [, m, a] of list.path) if (a.length >= 2) { const q = at(m, a[0], a[1]); xs.push(q[0]); ys.push(q[1]); } if (xs.length > 2) list.clip = meet(list.clip, [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]); } });
  wrap("clearRect", function (list, x, y, w, h) { const b = box(matrix(this), x, y, w, h), c = this.canvas; if (b[0] <= 0.5 && b[1] <= 0.5 && b[2] >= c.width - 0.5 && b[3] >= c.height - 0.5) { list.ops = []; list.raw = false; } else list.ops.push({ ...base(this, list), t: "clear", at: [x, y, w, h] }); });
  wrap("putImageData", list => { list.raw = true; });
  const image = (list, c, source, src, dst) => list.ops.push({ ...base(c, list), t: "image", source, src, dst, inner: lists.get(source) && !lists.get(source).raw && lists.get(source).ops.length ? { ops: [...lists.get(source).ops] } : null });
  wrap("drawImage", function (list, s, ...a) {
    const w = s.videoWidth ?? s.naturalWidth ?? s.width, h = s.videoHeight ?? s.naturalHeight ?? s.height;
    if (a.length === 2) image(list, this, s, [0, 0, w, h], [a[0], a[1], w, h]);
    else if (a.length === 4) image(list, this, s, [0, 0, w, h], a);
    else image(list, this, s, a.slice(0, 4), a.slice(4));
  });
  const plain = style => typeof style === "string";
  wrap("fillRect", function (list, ...a) { list.ops.push(plain(this.fillStyle) ? { ...base(this, list), t: "rect", at: a, color: this.fillStyle } : { ...base(this, list), t: "path", path: [["rect", matrix(this), a]], fill: this.fillStyle }); });
  wrap("strokeRect", function (list, ...a) { list.ops.push({ ...base(this, list), t: "path", path: [["rect", matrix(this), a]], stroke: this.strokeStyle, wide: this.lineWidth }); });
  wrap("fill", function (list, path) { list.ops.push({ ...base(this, list), t: "path", path: path instanceof Path2D ? [["path", matrix(this), [path]]] : [...list.path], fill: this.fillStyle }); });
  wrap("stroke", function (list, path) { list.ops.push({ ...base(this, list), t: "path", path: path instanceof Path2D ? [["path", matrix(this), [path]]] : [...list.path], stroke: this.strokeStyle, wide: this.lineWidth, dash: this.getLineDash() }); });
  const text = kind => function (list, words, x, y, most) { if (String(words) !== "") list.ops.push({ ...base(this, list), t: "text", kind, text: String(words), x, y, most, font: this.font, align: this.textAlign, base: this.textBaseline, spacing: this.letterSpacing, color: plain(kind === "fill" ? this.fillStyle : this.strokeStyle) ? kind === "fill" ? this.fillStyle : this.strokeStyle : "#ffffff", wide: this.lineWidth, wideness: this.measureText(String(words)).width, up: this.measureText(String(words)).fontBoundingBoxAscent, shadow: this.shadowColor === "rgba(0, 0, 0, 0)" ? undefined : [this.shadowColor, this.shadowBlur, this.shadowOffsetX, this.shadowOffsetY] }); };
  wrap("fillText", text("fill"));
  wrap("strokeText", text("stroke"));

  // Canvases that the 3D view shows as textures.
  const sent = new Map();
  for (const type of [WebGLRenderingContext, WebGL2RenderingContext]) for (const name of ["texImage2D", "texSubImage2D"]) {
    const own = type.prototype[name];
    type.prototype[name] = function (...args) { const c = args.at(-1); if (c instanceof HTMLCanvasElement && lists.has(c)) sent.set(c, performance.now()); return own.apply(this, args); };
  }

  // ---- writing a page down

  const images = new Map(), keys = new WeakMap();
  const key = pixels => { let a = 0x811c9dc5, b = 0x1000193; for (let i = 0; i < pixels.length; i++) { a = Math.imul(a ^ pixels[i], 0x01000193); b = Math.imul(b + pixels[i] ^ a >>> 13, 0x5bd1e995); } return ((a >>> 0).toString(16).padStart(8, "0") + (b >>> 0).toString(16).padStart(8, "0")); };
  const fresh = (w, h) => { const c = document.createElement("canvas"); size.set.call(c, w); tall.set.call(c, h); return c; };
  function keep(source) {
    if (keys.has(source)) return keys.get(source);
    const w = source.naturalWidth ?? source.width, h = source.naturalHeight ?? source.height;
    if (!w || !h) return null;
    const copy = fresh(w, h), context = copy.getContext("2d", { willReadFrequently: true });
    natives.drawImage.call(context, source, 0, 0);
    let pixels; try { pixels = context.getImageData(0, 0, w, h).data; } catch { return null; }
    const id = `${key(pixels)}_${w}x${h}`;
    if (!images.has(id)) images.set(id, copy.toDataURL("image/png"));
    if (!(source instanceof HTMLCanvasElement) || lists.get(source)?.raw) keys.set(source, id);
    return id;
  }
  // A path is kept as a picture of itself.
  function drawn(op) {
    const xs = [], ys = [];
    for (const [name, m, a] of op.path) {
      if (name === "rect" || name === "roundRect") { const b = box(m, a[0], a[1], a[2], a[3]); xs.push(b[0], b[2]); ys.push(b[1], b[3]); }
      else if (name === "arc") { const b = box(m, a[0] - a[2], a[1] - a[2], 2 * a[2], 2 * a[2]); xs.push(b[0], b[2]); ys.push(b[1], b[3]); }
      else if (name === "ellipse") { const r = Math.max(a[2], a[3]), b = box(m, a[0] - r, a[1] - r, 2 * r, 2 * r); xs.push(b[0], b[2]); ys.push(b[1], b[3]); }
      else if (name === "path") { xs.push(...[0, 1600].map(x => at(m, x, 0)[0])); ys.push(...[0, 900].map(y => at(m, 0, y)[1])); }
      else for (let i = 0; i + 1 < a.length; i += 2) { const q = at(m, a[i], a[i + 1]); xs.push(q[0]); ys.push(q[1]); }
    }
    if (!xs.length) return null;
    const edge = (op.stroke ? op.wide ?? 1 : 0) + 1, x = Math.floor(Math.min(...xs) - edge), y = Math.floor(Math.min(...ys) - edge), w = Math.ceil(Math.max(...xs) + edge) - x, h = Math.ceil(Math.max(...ys) + edge) - y;
    if (!(w > 0 && h > 0 && w <= 4096 && h <= 4096)) return null;
    const c = fresh(w, h), g = c.getContext("2d");
    natives.beginPath.call(g); let whole = null;
    for (const [name, m, a] of op.path) { g.setTransform(m[0], m[1], m[2], m[3], m[4] - x, m[5] - y); if (name === "path") whole = a[0]; else natives[name].apply(g, a); }
    g.setTransform(op.m[0], op.m[1], op.m[2], op.m[3], op.m[4] - x, op.m[5] - y);
    if (op.fill) { g.fillStyle = op.fill; whole ? natives.fill.call(g, whole) : natives.fill.call(g); }
    if (op.stroke) { g.strokeStyle = op.stroke; g.lineWidth = op.wide; if (op.dash) g.setLineDash(op.dash); whole ? natives.stroke.call(g, whole) : natives.stroke.call(g); }
    return { id: keep(c), at: [x, y, w, h] };
  }
  // `to` turns the canvas's pixels into the page's; `clip` is in the page's.
  function write(ops, to, clip, alpha, out) {
    const page = b => [to[0] * b[0] + to[2], to[1] * b[1] + to[3], to[0] * b[2] + to[2], to[1] * b[3] + to[3]], round = b => b.map(v => Math.round(v * 100) / 100);
    for (const op of ops) {
      const cut = op.clip ? meet(clip, page(op.clip)) : clip, a = alpha * op.alpha;
      if (cut && (cut[2] <= cut[0] || cut[3] <= cut[1])) continue;
      const common = { ...(cut ? { clip: round(cut) } : {}), ...(a < 0.999 ? { alpha: Math.round(a * 1000) / 1000 } : {}), ...(op.mix !== "source-over" ? { mix: op.mix } : {}), ...(op.filter && op.filter !== "none" ? { filter: op.filter } : {}) };
      const placed = b => { const p = page(b); return round([p[0], p[1], p[2] - p[0], p[3] - p[1]]); };
      if (op.t === "rect") out.push({ t: "rect", at: placed(box(op.m, ...op.at)), color: op.color, ...common });
      else if (op.t === "clear") out.push({ t: "clear", at: placed(box(op.m, ...op.at)), ...common });
      else if (op.t === "image") {
        const [sx, sy, sw, sh] = op.src, [x, y, w, h] = op.dst, b = box(op.m, x, y, w, h);
        if (op.inner) {
          const kx = op.m[0] * w / sw, ky = op.m[3] * h / sh, ox = op.m[4] + op.m[0] * x - kx * sx, oy = op.m[5] + op.m[3] * y - ky * sy;
          write(op.inner.ops, [to[0] * kx, to[1] * ky, to[0] * ox + to[2], to[1] * oy + to[3]], meet(cut, page(b)), a, out);
          continue;
        }
        const id = keep(op.source);
        const flip = (op.m[0] * w < 0 ? 1 : 0) + (op.m[3] * h < 0 ? 2 : 0);
        const turned = Math.abs(op.m[1]) > 1e-4 ? { turn: op.m.map(v => Math.round(v * 1e4) / 1e4), dst: op.dst } : {};
        out.push({ t: "image", id, src: round(op.src), at: placed(b), ...(flip ? { flip } : {}), ...turned, ...common });
      } else if (op.t === "path") { const p = drawn(op); if (p?.id) out.push({ t: "image", id: p.id, drawn: 1, src: [0, 0, p.at[2], p.at[3]], at: placed([p.at[0], p.at[1], p.at[0] + p.at[2], p.at[1] + p.at[3]]), ...common }); }
      else if (op.t === "text") {
        const [x, y] = at(op.m, op.x, op.y), k = op.m[0] * to[0], kv = op.m[3] * to[1], px = +/([\d.]+)px/.exec(op.font)?.[1];
        out.push({ t: "text", kind: op.kind, text: op.text, x: Math.round((x * to[0] + to[2]) * 100) / 100, y: Math.round((y * to[1] + to[3]) * 100) / 100, px: Math.round(px * kv * 100) / 100, ...(Math.abs(k / kv - 1) > 0.01 ? { squeeze: k / kv } : {}), most: op.most && op.most * k, font: op.font, align: op.align, base: op.base, color: op.color, w: Math.round(op.wideness * k * 100) / 100, up: Math.round(op.up * kv * 100) / 100, ...(op.kind === "stroke" ? { wide: op.wide * kv } : {}), ...(op.shadow ? { shadow: op.shadow } : {}), ...(op.spacing && op.spacing !== "0px" ? { spacing: op.spacing } : {}), ...common });
      }
    }
  }
  window.__recorded = () => {
    images.clear();
    const layers = [], seen = e => { const s = getComputedStyle(e); return s.display !== "none" && s.visibility !== "hidden" && +s.opacity > 0.01; };
    const order = [], walk = (e, z, alpha) => {
      if (!(e instanceof Element) || !seen(e)) return;
      const s = getComputedStyle(e), own = alpha * +s.opacity, here = s.position !== "static" && s.zIndex !== "auto" ? [...z, +s.zIndex] : z;
      order.push([e, here, own]);
      for (const child of e.children) walk(child, [...here], own);
    };
    walk(document.body, [], 1);
    const compare = (a, b) => { for (let i = 0; i < Math.max(a.length, b.length); i++) if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) - (b[i] ?? 0); return 0; };
    order.map((entry, i) => [...entry, i]).sort((a, b) => compare(a[1], b[1]) || a[3] - b[3]).forEach(([e, z, alpha]) => {
      const r = e.getBoundingClientRect(), s = getComputedStyle(e);
      if (r.width < 1 || r.height < 1) return;
      const where = [r.x, r.y, r.width, r.height].map(v => Math.round(v * 100) / 100);
      if (e instanceof HTMLCanvasElement) {
        const list = lists.get(e), layer = { canvas: e.dataset.uiLayer ?? e.className ?? "", of: e.closest("[data-ui-layer]")?.dataset.uiLayer, at: where, z, size: [e.width, e.height] };
        if (!list) { layers.push({ ...layer, gl: true }); return; }
        const ops = []; write(list.raw ? [] : list.ops, [r.width / e.width, r.height / e.height, r.x, r.y], null, alpha, ops);
        if (list.raw || !list.ops.length) { const id = keep(e); if (id) ops.push({ t: "image", id, src: [0, 0, e.width, e.height], at: where }); }
        layers.push({ ...layer, ops });
        return;
      }
      const css = {}; for (const name of ["backgroundColor", "backgroundImage", "borderTop", "borderLeft", "borderBottom", "borderRadius", "boxShadow", "backdropFilter", "filter", "textShadow"]) { const v = s[name]; if (v && v !== "none" && v !== "rgba(0, 0, 0, 0)" && !/^0px/.test(v)) css[name] = v; }
      const texts = [];
      for (const node of e.childNodes) if (node.nodeType === 3 && node.data.trim()) { const range = document.createRange(); range.selectNodeContents(node); const b = [...range.getClientRects()]; if (b.length) texts.push({ text: node.data.trim(), at: [b[0].x, b[0].y, Math.max(...b.map(q => q.right)) - b[0].x, b.at(-1).bottom - b[0].y].map(v => Math.round(v * 100) / 100), px: parseFloat(s.fontSize), weight: s.fontWeight, color: s.color, font: s.fontFamily, align: s.textAlign, lines: b.length }); }
      if (e instanceof HTMLInputElement) texts.push({ input: e.type, text: e.value || e.placeholder, px: parseFloat(s.fontSize), color: s.color });
      const drawing = e instanceof SVGSVGElement ? new XMLSerializer().serializeToString(e) : undefined;
      if (Object.keys(css).some(k => /background|border|shadow/i.test(k) && k !== "textShadow") || texts.length || drawing)
        layers.push({ dom: e.tagName.toLowerCase(), class: String(e.className?.baseVal ?? e.className), name: e.getAttribute("aria-label") ?? undefined, at: where, z, alpha, css, texts, drawing });
    });
    for (const [c, when] of sent) {
      if (!lists.has(c) || !c.width) { sent.delete(c); continue; }
      if (c.isConnected || c.width < 200) continue;
      const list = lists.get(c), ops = []; write(list.raw ? [] : list.ops, [1, 1, 0, 0], null, 1, ops);
      layers.push({ canvas: "sent", ago: Math.round(performance.now() - when), at: [0, 0, c.width, c.height], size: [c.width, c.height], raw: list.raw, ops });
    }
    const pictures = new WeakMap(), nameOf = (node, name) => node?.attributes?.find?.(a => a.name === name)?.value ?? node?.attributes?.[name];
    const picture = image => { if (pictures.has(image)) return pictures.get(image); const c = fresh(image.width, image.height); natives.putImageData.call(c.getContext("2d"), new ImageData(new Uint8ClampedArray(image.pixels), image.width, image.height), 0, 0); const id = keep(c); pictures.set(image, id); return id; };
    for (const [, o] of globalThis.__overlays ?? []) if (performance.now() - o.at < 300) {
      const r4 = r => r && [r.left, r.top, r.right, r.bottom];
      layers.push({ canvas: "overlay", at: [0, 0, o.w, o.h], commands: o.commands.map(c => ({ kind: c.kind, name: nameOf(c.node, "name"), texture: nameOf(c.node, "texture"), id: c.texture && picture(c.texture), rect: r4(c.framebufferRect), points: c.framebufferPositions && [...c.framebufferPositions], quads: c.framebufferQuads?.map(q => [q.left, q.top, q.right, q.bottom, q.u0, q.v0, q.u1, q.v1]), uv: r4(c.uv ?? c.quad?.uv), alpha: c.alpha, color: c.color && [...c.color], viewport: c.viewport })) });
    }
    return JSON.stringify({ layers, images: Object.fromEntries(images) });
  };
})();
