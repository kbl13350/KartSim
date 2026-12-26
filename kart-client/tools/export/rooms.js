// Exports what the multiplayer pages show and draw themselves: the countdown's figures, the cards of the random tracks,
// the vote's ballot box and board, the switch of the random teams, the panel of expressions. Used by webui_rooms.py.
import { U1, X6 } from "@game/generated/library.js";
import { f5, on as Curve, y9 } from "@game/generated/formats.js";
import { paintBallotBox, paintKeyBadge, paintVoteBoard } from "@game/ui/kick-vote-window.ts";
import { paintRandomTeamToggle } from "@game/ui/random-team-art.ts";
import { loadGame } from "./load.js";

const send = (name, body) => fetch(`/out/item/${name}`, { method: "POST", body });
const DOUBLE = 2;

/** A picture drawn at double size. */
async function drawn(name, width, height, paint) {
  const canvas = new OffscreenCanvas(width * DOUBLE, height * DOUBLE), pen = canvas.getContext("2d");
  pen.scale(DOUBLE, DOUBLE);
  paint(pen);
  await send(name, await canvas.convertToBlob({ type: "image/png" }));
}

const rounded = (pen, x, y, width, height, radius) => { pen.beginPath(); pen.roundRect(x, y, width, height, radius); };

/** linear-gradient(<degrees>, from, to) of CSS over a box. */
function slope(pen, degrees, x, y, width, height, from, to) {
  const angle = degrees * Math.PI / 180, [dx, dy] = [Math.sin(angle), -Math.cos(angle)];
  const half = (Math.abs(width * dx) + Math.abs(height * dy)) / 2, [cx, cy] = [x + width / 2, y + height / 2];
  const fill = pen.createLinearGradient(cx - dx * half, cy - dy * half, cx + dx * half, cy + dy * half);
  fill.addColorStop(0, from); fill.addColorStop(1, to);
  return fill;
}

function framed(pen, x, y, width, height, radius, fill, line) {
  rounded(pen, x, y, width, height, radius); pen.fillStyle = fill; pen.fill();
  rounded(pen, x + 0.5, y + 0.5, width - 1, height - 1, radius - 0.5); pen.strokeStyle = line; pen.lineWidth = 1; pen.stroke();
}

function text(pen, words, x, y, font, colour, align = "center") {
  Object.assign(pen, { font: `${font} system-ui`, fillStyle: colour, textAlign: align, textBaseline: "middle" });
  pen.fillText(words, x, y);
}

const FACES = [["笑", "😊"], ["惊吓", "😂"], ["哭", "😢"], ["生气", "😠"], ["打招呼", "😎"], ["爱", "👏"], ["装傻", "😮"], ["睡觉", "💛"]];

function smile(pen, over) {
  framed(pen, 0, 0, 38, 31, 9, over ? "rgb(35, 119, 156)" : slope(pen, 135, 0, 0, 38, 31, "rgb(40, 77, 116)", "rgb(23, 47, 81)"), over ? "rgb(138, 231, 255)" : "rgb(115, 152, 186)");
  pen.save();
  pen.translate(8, 4.5); pen.scale(22 / 24, 22 / 24);
  Object.assign(pen, { strokeStyle: over ? "#ffffff" : "#d9f5ff", lineCap: "round", lineWidth: 1.7 });
  pen.stroke(new Path2D("M21 12a9 9 0 1 1-18 0a9 9 0 1 1 18 0")); pen.stroke(new Path2D("M8 14c1 4 7 4 8 0"));
  pen.lineWidth = 3; pen.stroke(new Path2D("M8 9h.01M16 9h.01"));
  pen.restore();
}

/** The panel lies at 126,523; the picture begins 40 further left and 26 further up for its shadow. */
function faces(pen) {
  pen.translate(40 - 126, 26 - 523);
  pen.save();
  pen.shadowColor = "rgba(0, 0, 0, 0.533)"; pen.shadowBlur = 38 * DOUBLE; pen.shadowOffsetY = 14 * DOUBLE;
  rounded(pen, 126, 523, 344, 250, 16); pen.fillStyle = "#102036"; pen.fill();
  pen.restore();
  framed(pen, 126, 523, 344, 250, 16, slope(pen, 150, 126, 523, 344, 250, "rgb(34, 63, 98)", "rgb(16, 31, 54)"), "rgb(99, 134, 167)");
  text(pen, "表情", 143, 554.5, "700 18px", "rgb(237, 248, 255)", "left");
  rounded(pen, 425, 540, 28, 28, 7); pen.fillStyle = "rgba(255, 255, 255, 0.07)"; pen.fill();
  text(pen, "×", 439, 554.5, "700 22px", "rgb(204, 232, 255)");
  FACES.forEach(([label, face], i) => {
    const x = 143 + i % 4 * 79.5, y = 580 + Math.floor(i / 4) * 84;
    framed(pen, x, y, 71.5, 76, 10, "rgba(255, 255, 255, 0.03)", "rgba(255, 255, 255, 0.086)");
    text(pen, face, x + 35.75, y + 27.5, "400 28px", "rgb(227, 241, 255)");
    text(pen, label, x + 35.75, y + 57.5, "400 13px", "rgb(227, 241, 255)");
    text(pen, String(i + 1), x + 65.5, y + 10, "400 10px", "rgb(154, 182, 210)", "right");
  });
  text(pen, "Ctrl + 1–8  ·  Esc", 453, 760, "400 12px", "rgb(150, 177, 205)", "right");
}

try {
  const { library } = await loadGame();
  await f5("KartSim Main Menu", await library.canonicalCandidates("gui_/font/SourceHanSansCN-Bold.otf")[0].bytes());
  // The countdown: nine figures, each with its own curve of opacity over the ten seconds.
  const curves = {}, seek = node => {
    if (!node || typeof node !== "object") return;
    const curve = /^[1-9]$/.test(node.name ?? "") && node.kind === "node" && node.children?.find(child => child?.name === `${node.name}_Geom`)?.slots?.find(slot => slot?.kind === "texture")?.alphaController;
    if (curve) curves[node.name] = Curve.fromParsed(curve);
    node.children?.forEach(seek);
  };
  seek(y9(await library.get("stage_/mqReady/대기실카운트.1s").bytes()).root);
  const alpha = {};
  for (let figure = 1; figure <= 9; figure++) {
    await send(`count${figure}`, await library.get(`stage_/mqReady/${figure}.png`).bytes());
    curves[figure].reset(1);
    alpha[figure] = Array.from({ length: 201 }, (_, at) => Math.round(Math.min(1, Math.max(0, curves[figure].update(1 + at * 50))) * 1000) / 1000);
  }
  await send("counts", JSON.stringify(alpha));
  for (const code of [0, 3, 4, 5, 6, 7, 8, 20, 30, 40]) await send(`random${code}`, await U1(library, ["dialog2_/selectTrackEx"], X6(code).cardToken).bytes());
  await send("reverse", await U1(library, ["stage_/common"], "큰리버스트랙").bytes());

  await drawn("ballot", 80, 64, pen => paintBallotBox(pen, { x: 8, y: 5, width: 64, height: 54 }));
  // The board without what changes: the clock's place goes by the two-digit seconds.
  await drawn("votes", 442, 152, pen => {
    const fillText = pen.fillText.bind(pen), fillRect = pen.fillRect.bind(pen);
    pen.fillText = (words, ...at) => /\d/.test(words) ? undefined : fillText(words, ...at);
    pen.fillRect = (x, y, width, height) => height === 6 && pen.fillStyle === "#3fd2ff" ? undefined : fillRect(x, y, width, height);
    paintVoteBoard(pen, { x: 1, y: 1, width: 440, height: 150 }, { deadlineAt: 20000, openedAt: 0, yes: 0, no: 0 }, 1);
  });
  await drawn("key-enter", 52, 24, pen => paintKeyBadge(pen, { x: 2, y: 2, width: 48, height: 20 }, "ENTER"));
  await drawn("key-esc", 42, 24, pen => paintKeyBadge(pen, { x: 2, y: 2, width: 38, height: 20 }, "ESC"));
  for (const [who, state] of [["guest", { disabled: true }], ["host", {}], ["over", { hovered: true }]])
    for (const enabled of [true, false])
      await drawn(`mix-${who}-${enabled ? "on" : "off"}`, 254, 40, pen => paintRandomTeamToggle(pen, { x: 1, y: 1, width: 252, height: 38 }, { hovered: false, disabled: false, ...state, enabled }));
  await drawn("face-up", 38, 31, pen => smile(pen, false));
  await drawn("face-over", 38, 31, pen => smile(pen, true));
  await drawn("faces", 424, 330, faces);
  await drawn("face-light", 72, 76, pen => framed(pen, 0, 0, 71.5, 76, 10, "rgba(53, 135, 178, 0.233)", "rgb(116, 214, 239)"));
  await fetch("/out/done", { method: "POST", body: "" });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
