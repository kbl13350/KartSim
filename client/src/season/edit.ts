import { type Original, attr, STAGE, type Node, type Rect } from "./original";
import { myRoomHudColor, myRoomHudTextRender } from "../ui/my-room-hud";

// Native input handles the caret and IME. The edit frame and font come from the client.
export function place(u: Original, n: Node, r: Rect, input: HTMLInputElement | HTMLTextAreaElement) {
  input.maxLength = Number(attr(n, "maxChar"));
  const size = myRoomHudTextRender(attr(n, "textRender")).size;
  const scale = u.c.canvas.clientHeight / STAGE.height;
  Object.assign(input.style, {
    position: "absolute",
    left: (100 * (r.x + 7)) / STAGE.width + "%",
    top: (100 * r.y) / STAGE.height + "%",
    width: (100 * (r.width - 14)) / STAGE.width + "%",
    height: (100 * r.height) / STAGE.height + "%",
    color: myRoomHudColor(attr(n, "textColor")),
    font: `bold ${size * scale}px "${u.c.shared.fontFamily}"`,
    border: "0",
    padding: input.tagName === "TEXTAREA" ? scale * 6 + "px 0" : "0",
    boxSizing: "border-box",
    resize: "none",
    background: "transparent",
    outline: "none",
    margin: "0",
  });
}
