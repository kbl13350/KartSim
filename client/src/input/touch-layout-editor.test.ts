import assert from "node:assert/strict";
import test from "node:test";
import { LAYOUT_PANEL, TouchLayoutEditor, layoutPanelOffset, touchKeysConflict } from "./touch-layout-editor";
import type { Rect } from "../ui/bml-kit";

function panelAt(stage: Rect, keys: Rect[]): Rect {
  const offset = layoutPanelOffset(stage, keys);
  return {
    x: stage.x + stage.width * LAYOUT_PANEL.x / 1600 + offset.x,
    y: stage.y + stage.height * LAYOUT_PANEL.y / 900 + offset.y,
    width: stage.width * LAYOUT_PANEL.width / 1600,
    height: stage.height * LAYOUT_PANEL.height / 900,
  };
}

function overlaps(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.width && a.x + a.width > b.x &&
    a.y < b.y + b.height && a.y + a.height > b.y;
}

test("a resized key may touch a neighbour's edge but cannot cover its centre", () => {
  const key = { x: 0, y: 0, width: 120, height: 80 };
  const near = { x: 80, y: 12, width: 44, height: 56 };
  assert.ok(touchKeysConflict(key, near));
  assert.ok(touchKeysConflict(near, key));
  assert.ok(!touchKeysConflict(key, { ...near, x: 105 }));
  assert.ok(!touchKeysConflict(key, { ...near, y: 75 }));
});

test("an edge key grows inward and keeps the opposite corner fixed at both size limits", () => {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "window", { configurable: true, value: { innerWidth: 844, innerHeight: 390 } });
  try {
    const rect = { left: 764, top: 310, width: 80, height: 80, right: 844, bottom: 390 };
    const handle = { style: { left: "", top: "" }, setPointerCapture() {} };
    const placements: number[][] = [];
    const editor = Object.assign(Object.create(TouchLayoutEditor.prototype) as TouchLayoutEditor, {
      selected: 1, draft: {}, editing: true, resizeHandle: handle,
      buttons: new Map([[1, { getBoundingClientRect: () => rect }]]),
      place: (...args: number[]) => placements.push(args),
    });
    editor.positionResizeHandle();
    assert.equal(handle.style.left, "764px");
    assert.equal(handle.style.top, "310px");
    const event = (clientX: number, clientY: number) => ({
      pointerId: 2, button: 0, clientX, clientY, preventDefault() {}, stopPropagation() {},
    }) as PointerEvent;
    editor.startResize(event(761, 307));
    editor.moveResize(event(650, 225));
    editor.moveResize(event(830, 375));
    assert.deepEqual(placements, [[1, 700, 246, 144, 144], [1, 800, 346, 44, 44]]);
  } finally {
    if (previous) Object.defineProperty(globalThis, "window", previous);
    else Reflect.deleteProperty(globalThis, "window");
  }
});

test("editor keeps the save panel clear of a moved key and its resize handle on phone and tablet", () => {
  for (const stage of [
    { x: 78, y: 1.5, width: 688, height: 387 },
    { x: 0, y: 96, width: 1024, height: 576 },
  ]) {
    const defaults = [{ x: 16, y: 16, width: 64, height: 44 }];
    assert.deepEqual(layoutPanelOffset(stage, defaults), { x: 0, y: 0 });
    const top = panelAt(stage, defaults);
    const key = { x: stage.x + stage.width / 2 - 40, y: top.y + 5, width: 80, height: 80 };
    const grip = { x: key.x + 68, y: key.y + 68, width: 30, height: 30 };
    for (const keys of [[key, grip], [grip]]) {
      const panel = panelAt(stage, keys);
      assert.ok(keys.every(rect => !overlaps(rect, panel)));
      assert.ok(panel.x >= stage.x && panel.x + panel.width <= stage.x + stage.width);
      assert.ok(panel.y >= stage.y && panel.y + panel.height <= stage.y + stage.height);
    }
  }
});

test("a full column of custom keys can still be dragged when the layout is reopened", () => {
  const stage = { x: 0, y: 0, width: 1600, height: 900 };
  const keys = [100, 390, 700].map(y => ({ x: 760, y, width: 80, height: 80 }));
  const panel = panelAt(stage, keys);
  assert.ok(keys.every(key => !overlaps(key, panel)));
});
