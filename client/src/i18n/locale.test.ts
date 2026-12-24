import assert from "node:assert/strict";
import test from "node:test";
import { gameLocale, resourceLocale, showLanguagePicker, tr } from "./locale";
import { readMainMenuStrings, type MainMenuNode } from "../ui/main-menu-view";
import { readStringBag } from "../ui/item-hud-assets";
import { formatDownloadTitle } from "../ui/startup-loading-skin";

function withSavedLocale(value: string | null, run: () => void): void {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true, value: { getItem: () => value },
  });
  try { run(); } finally {
    if (previous) Object.defineProperty(globalThis, "localStorage", previous);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
}

const node = (name: string, attributes: Record<string, string> = {},
  children: MainMenuNode[] = []): MainMenuNode => ({ name, children,
  attributes: Object.entries(attributes).map(([key, value]) => ({ name: key, value })) });

test("saved language selects the matching resource string and falls back to Chinese", () => {
  const bag = node("StringBag", {}, [
    node("k", { n: "greeting" }, [node("m", { c: "cn", v: "你好" }),
      node("m", { c: "en", v: "Hello" }), node("m", { c: "kr", v: "안녕하세요" })]),
    node("k", { n: "onlyChinese" }, [node("m", { c: "cn", v: "仅中文" })]),
  ]);
  for (const [locale, expected] of [["zh-CN", "你好"], ["en", "Hello"], ["ko", "안녕하세요"]] as const) {
    withSavedLocale(locale, () => {
      assert.equal(gameLocale(), locale);
      assert.equal(readMainMenuStrings(bag).get("greeting"), expected);
      assert.equal(readMainMenuStrings(bag).get("onlyChinese"), "仅中文");
    });
  }
  withSavedLocale("invalid", () => assert.equal(resourceLocale(), "cn"));
});

test("interface translations preserve unknown text", () => {
  withSavedLocale("en", () => {
    assert.equal(tr("登录"), "Sign in");
    assert.equal(tr("玩家昵称"), "玩家昵称");
  });
  withSavedLocale("ko", () => assert.equal(tr("登录"), "로그인"));
});

test("XML bags fall back to Chinese and download labels follow the language", () => {
  const xml = `<StringBag><k n="all"><m c="cn" v="中文"/><m c="en" v="English"/><m c="kr" v="한국어"/></k><k n="fallback"><m c="cn" v="仅中文"/></k></StringBag>`;
  for (const [locale, expected, prefix] of [
    ["en", "English", "Current download: "],
    ["ko", "한국어", "현재 다운로드: "],
  ] as const) withSavedLocale(locale, () => {
    assert.equal(readStringBag(xml).get("all"), expected);
    assert.equal(readStringBag(xml).get("fallback"), "仅中文");
    assert.equal(formatDownloadTitle("asset.rho"), `${prefix}asset.rho`);
  });
});

test("native us values and empty resource rows use the selected language", () => {
  const bag = node("StringBag", {}, [
    node("k", { n: "native" }, [node("m", { c: "cn", v: "设置" }),
      node("m", { c: "us", v: "Native settings" }), node("m", { c: "kr", v: "설정" })]),
    node("k", { n: "empty" }, [node("m", { c: "cn", v: "设置" }),
      node("m", { c: "us", v: " " }), node("m", { c: "kr", v: "" })]),
  ]);
  withSavedLocale("en", () => {
    assert.equal(resourceLocale(), "us");
    assert.equal(readMainMenuStrings(bag).get("native"), "Native settings");
    assert.equal(readMainMenuStrings(bag).get("empty"), "Settings");
    assert.equal(tr("兑换成功！获得 {0}", { "0": "中文玩家的道具" }), "Redeemed! Received 中文玩家的道具");
  });
  withSavedLocale("ko", () => {
    assert.equal(resourceLocale(), "kr");
    assert.equal(readMainMenuStrings(bag).get("empty"), "설정");
  });
});

test("登录前保留语言切换，游戏内由原版开始菜单接管，注销后可再次切换", () => {
  const picker = { hidden: false };
  const doc = { querySelector: (s: string) => s === ".ks-language-picker" ? picker : null } as unknown as Document;
  showLanguagePicker(doc, false);
  assert.equal(picker.hidden, true);
  showLanguagePicker(doc, true);
  assert.equal(picker.hidden, false);
  assert.doesNotThrow(() => showLanguagePicker(undefined, false));
  for (const locale of ["ko", "en"]) withSavedLocale(locale, () => {
    for (const label of ["在线有礼", "繁荣兑换所", "切换语言后将重新加载游戏。", "游戏即将开始，稍等一下哦~。"])
      assert.notEqual(tr(label), label);
  });
});
