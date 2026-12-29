import assert from "node:assert/strict";
import test from "node:test";
import { oy as Settings } from "../generated/ui.js";
import { _P as defaults } from "../generated/world.js";
import { keyboardActionsForCode } from "../input/action-bindings";
import { DrivingAction } from "../input/driving-input";
import type { SettingsWindow } from "./settings-window";

// Use the game's real keyboard table and shortcuts without drawing the dialog.
function keyboardSettings() {
  const view = Object.create(Settings.prototype) as SettingsWindow;
  Object.assign(view, {
    dependencies: Settings.dependencies, options: { initial: defaults },
    draft: { ...defaults }, keyChanges: {}, render() {},
    element: { focus() { view.keyFocus = undefined; } },
    showKeyError(error: string) { view.keyError = error; },
  });
  function press(index: number, code: string) {
    view.keyFocus = index;
    view.handleKeyDown({ code, preventDefault() {} } as KeyboardEvent);
  }
  return { view, press };
}

test("右 Shift 可设为常用漂移键，两列显示原值和互换后的新值", () => {
  const { view, press } = keyboardSettings();
  press(4, "ShiftRight");
  assert.equal(view.keyError, undefined);
  assert.deepEqual(view.keyChanges, { 4: 54, 14: 42 });
  assert.equal(view.keyValue(4, false), 42);
  assert.equal(view.keyValue(14, false), 54);
  assert.match(view.keyBindingLabel(4, true), /^Shift \(Right\)/);
  assert.equal(view.keyBindingLabel(14, true), "Shift (Left)");
  assert.deepEqual(view.draft.keyMap, { ...defaults.keyMap, 4: 54, 14: 42 });
  assert.deepEqual(keyboardActionsForCode("ShiftRight", view.draft.keyMap), [DrivingAction.Drift]);
  assert.deepEqual(keyboardActionsForCode("ShiftLeft", view.draft.keyMap), [DrivingAction.Drift]);
  assert.deepEqual(view.draft.gamepadMap, defaults.gamepadMap);
  press(14, "ShiftRight");
  assert.deepEqual(view.draft.keyMap, defaults.keyMap);
});

test("常用键可以取用其他动作的备用键，交换使用当前草稿并可恢复默认", () => {
  const { view, press } = keyboardSettings();
  press(5, "KeyK");
  press(5, "ShiftRight");
  assert.equal(view.keyError, undefined);
  assert.deepEqual(view.keyChanges, { 5: 54, 14: 37 });
  assert.deepEqual(keyboardActionsForCode("ShiftRight", view.draft.keyMap), [DrivingAction.UseItemOrBooster]);
  assert.deepEqual(keyboardActionsForCode("KeyK", view.draft.keyMap), [DrivingAction.Drift]);
  view.resetKeys();
  assert.deepEqual(view.draft.keyMap, defaults.keyMap);
});

test("EX 的备用键可以互换，模式专用键不参与冲突判断", () => {
  const { view, press } = keyboardSettings();
  press(8, "KeyX");
  assert.equal(view.keyError, undefined);
  assert.deepEqual(view.keyChanges, { 8: 45, 20: 57 });
  assert.equal(view.draft.keyMap[19], 45);
});

test("其他动作的常用键、备用键之间的冲突和非法键仍会被拒绝", () => {
  for (const [index, code, error] of [
    [4, "ControlLeft", "alreadyUsedKey"], [14, "ControlLeft", "alreadyUsedKey"],
    [15, "ShiftRight", "alreadyUsedKey"], [4, "Digit1", "invalidKey"],
  ] as const) {
    const { view, press } = keyboardSettings();
    press(index, code);
    assert.equal(view.keyError, error);
    assert.deepEqual(view.keyChanges, {});
    assert.deepEqual(view.draft.keyMap, defaults.keyMap);
  }
});

test("多个备用键占用同一个键时不擅自改动，禁用行不显示虚假键名", () => {
  const { view, press } = keyboardSettings();
  const ambiguous = { ...defaults.keyMap, 15: 54 };
  view.draft.keyMap = { ...ambiguous };
  press(4, "ShiftRight");
  assert.equal(view.keyError, "alreadyUsedKey");
  assert.deepEqual(view.draft.keyMap, ambiguous);
  assert.deepEqual(view.keyChanges, {});
  assert.equal(view.keyBindingLabel(17, false), "");
  assert.equal(view.keyBindingLabel(17, true), "");
});
