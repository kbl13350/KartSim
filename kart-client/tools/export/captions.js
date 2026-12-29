// Offline desktop UI export. webui_captions.py embeds the source textures and game fonts.
const send = (key, body) => fetch("/out/" + key, { method: "POST", body });
const locales = ["en", "ko"];

function ink(ctx, value, y, height) {
  if (!Array.isArray(value)) return value;
  const gradient = ctx.createLinearGradient(0, y, 0, y + height);
  value.forEach((color, i) => gradient.addColorStop(i / (value.length - 1), color));
  return gradient;
}

function badge(ctx, x, y, w, h, points) {
  ctx.beginPath();
  for (let i = 0; i < points * 2; i++) {
    const size = i % 2 ? (points === 5 ? 0.63 : 0.73) : 1;
    const angle = Math.PI * i / points;
    ctx.lineTo(x + w / 2 + Math.sin(angle) * size * (w / 2 - 1), y + h / 2 - Math.cos(angle) * size * (h / 2 - 1));
  }
  ctx.closePath();
}

function caption(ctx, image, [x, y, w, h, en, ko, options = {}], locale) {
  const text = locale === "ko" ? ko : en;
  const { background, sample = Math.max(0, x - 2), sampleRow, color = "#fff", size, align = "center", bold = true,
    radius = 0, outline, stroke = 1, padding = 1, points, border, italic, shadow } = { ...options, ...options[locale] };
  ctx.save();
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, radius);
  ctx.clip();
  if (background !== "keep") {
    ctx.clearRect(x, y, w, h);
    if (background && background !== "clear") {
      if (points) badge(ctx, x, y, w, h, points);
      ctx.fillStyle = ink(ctx, background, y, h);
      ctx.fill();
      if (border) {
        ctx.lineWidth = 2;
        ctx.strokeStyle = border;
        ctx.stroke();
      }
    } else if (!background) {
      // Copy a clean column or row, preserving gradients and transparent button edges.
      ctx.imageSmoothingEnabled = false;
      if (sampleRow === undefined) ctx.drawImage(image, sample, y, 1, h, x, y, w, h);
      else ctx.drawImage(image, x, sampleRow, w, 1, x, y, w, h);
    }
  }
  if (text) {
    const lines = text.split("\n"), width = w - 2 * padding;
    const family = locale === "ko" ? "Korean, Game" : "Game, Korean";
    const font = px => (bold ? "bold " : "") + px + "px " + family + ",sans-serif";
    let px = size || Math.max(7, Math.floor(h / lines.length * 0.74));
    ctx.font = font(px);
    const longest = Math.max(...lines.map(line => ctx.measureText(line).width));
    // Scale tall captions down a little before using horizontal compression.
    px *= Math.min(1, Math.max(0.72, width / longest));
    ctx.font = font(px);
    ctx.fillStyle = ink(ctx, color, y, h);
    ctx.textAlign = align;
    ctx.textBaseline = "alphabetic";
    ctx.lineJoin = "round";
    const left = align === "left" ? x + padding : align === "right" ? x + w - padding : x + w / 2;
    const lineHeight = Math.min(h / lines.length, px * 1.22);
    const metrics = ctx.measureText(locale === "ko" ? "한글" : "Wg");
    const mid = y + h / 2 + (metrics.actualBoundingBoxAscent - metrics.actualBoundingBoxDescent) / 2;
    if (italic) ctx.transform(1, 0, -0.18, 1, 0.18 * (y + h / 2), 0);
    lines.forEach((line, i) => {
      const top = mid + (i - (lines.length - 1) / 2) * lineHeight;
      if (shadow) {
        ctx.shadowColor = shadow;
        ctx.shadowBlur = Math.max(1, px / 14);
        ctx.shadowOffsetY = Math.max(1, px / 20);
      }
      if (outline) {
        ctx.strokeStyle = outline;
        ctx.lineWidth = stroke * 2;
        ctx.strokeText(line, left, top, width);
        ctx.shadowColor = "transparent";
      }
      ctx.fillText(line, left, top, width);
    });
  }
  ctx.restore();
}

try {
  for (const [i, name] of ["Game", "Korean"].entries()) {
    const face = new FontFace(name, 'url("' + fonts[i] + '")', { weight: "700" });
    document.fonts.add(await face.load());
  }
  for (const [i, { name, src, rows }] of textures.entries()) {
    const image = new Image();
    image.src = src;
    await image.decode();
    const type = name.endsWith(".jpg") ? "image/jpeg" : "image/png";
    const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height });
    const ctx = canvas.getContext("2d");
    for (const locale of locales) {
      ctx.clearRect(0, 0, image.width, image.height);
      ctx.drawImage(image, 0, 0);
      for (const row of rows) caption(ctx, image, row, locale);
      const blob = await new Promise(done => canvas.toBlob(done, type, 0.95));
      await send(locale + "/" + i, blob);
    }
    canvas.width = 0;
  }
  await send("done", "");
} catch (error) { await send("error", String(error?.stack ?? error)); }
