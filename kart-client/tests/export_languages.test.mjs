// node --test tests/export_languages.test.mjs
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { after, test } from "node:test";

const root = resolve(import.meta.dirname, "..");
const folder = mkdtempSync(join(tmpdir(), "kart-languages-"));
after(() => rmSync(folder, { recursive: true, force: true }));
const output = join(folder, "Game", "languages.json");
execFileSync(process.execPath, [join(root, "tools/export_languages.mjs"), output]);
const rows = JSON.parse(readFileSync(output, "utf8"));

test("Unity exports desktop and phone settings, account, menus, gameplay and authored content", () => {
  assert.deepEqual(rows["设置"], ["Settings", "설정"]);
  assert.deepEqual(rows["语言"], ["Language", "언어"]);
  for (const name of ["中文", "English", "한국어"]) assert.ok(!Object.hasOwn(rows, name));
  for (const text of ["显示/音量", "变更设置", "按键设定", "快速回复", "漂移键（备用）", "我的账号", "车手资料",
    "联机战绩", "局内显示自己的飞行宠物：关", "音乐", "音效", "登录", "单人游戏", "多人游戏", "开始比赛",
    "城镇 高速公路", "[反]城鎮 高速公路(舊版)", "练习用卡丁车 V1", "未知的尖端城市"]) {
    assert.ok(Object.hasOwn(rows, text), text);
  }
});

test("short account labels fit the login controls and cover the server level names", () => {
  for (const key of ["注册并登录", "已有账号，去登录", "注册新账号", "用邀请码注册", "确认密码", "快速进入"]) {
    const [en, ko] = rows[key];
    assert.ok(en.length <= 15 && ko.length <= 8, key);
  }
  const { levels } = JSON.parse(readFileSync(join(root, "../server-go/internal/data/economy/levels.json"), "utf8"));
  for (const name of ["白手套", ...levels.map(level => level.gloveName)]) assert.ok(Object.hasOwn(rows, name), name);
});

test("every row contains both languages and retains its template arguments", () => {
  assert.deepEqual(rows["{0} 场，{1} 胜，{2} 次前三"], [
    "Races {0} · Wins {1} · Podiums {2}", "{0}전 {1}승 · 3위 이내 {2}회",
  ]);
  const slots = s => new Set(s.match(/\{\d+\}/g));
  for (const [label, pair] of Object.entries(rows)) {
    assert.equal(pair.length, 2, label);
    for (const value of pair) {
      assert.ok(value.trim(), label);
      assert.doesNotMatch(value, /\p{Script=Han}/u, label);
      assert.deepEqual(slots(value), slots(label), label);
    }
    assert.doesNotMatch(label, /\}\{|\{[^0-9]/, label);
  }
});

// A fresh checkout has no proprietary game data. On an export machine also
// check every display name against the actual content shipped to this player.
const catalog = join(root, "Game/catalog.json");
test("all exported Chinese track, theme and kart titles have translations", { skip: !existsSync(catalog) }, () => {
  const data = JSON.parse(readFileSync(catalog, "utf8"));
  for (const list of [data.tracks, data.more, data.doubles, data.themes, data.karts]) {
    for (const { title } of list) if (/\p{Script=Han}/u.test(title)) assert.ok(Object.hasOwn(rows, title), title);
  }
});

test("legacy formatting, contextual labels and generated room names have complete translations", () => {
  assert.deepEqual(rows["轮换模式·周五 / 周日·开放中"], ["Rotation · Fri / Sun · Open", "로테이션 모드 · 금 / 일 · 개방 중"]);
  assert.deepEqual(rows["黄铜 2"], ["Bronze 2", "브론즈 2"]);
  assert.deepEqual(rows["钻石4"], ["Diamond 4", "다이아몬드 4"]);
  for (const text of ["红队 胜", "绿队胜利！", "个人幽灵无限", "组队抓地赛", "豪华\n通行证", "兑换特殊通行证",
    "活动宝石  <color=#ffef6a>{0}</color>", "第{0}章 第{1}赛季", "赛道完成 {0}回/{1}回", "{0}个·{1}天",
    "数量：{0}个|使用期限：永久", "每次抽取 1 个数字；使用普通宝石累计积分，积分达标后必得最终奖励，活动宝石不累计积分。"]) {
    assert.ok(Object.hasOwn(rows, text), text);
  }
  for (const key of ["已{0}", "已{0} {1}", "正在{0} {1}…"]) assert.ok(!Object.hasOwn(rows, key));
  for (const key of Object.keys(rows)) {
    const slots = key.match(/\{\d+\}/g) ?? [];
    assert.equal(slots.length, new Set(slots).size, key);
  }
});

test("Roslyn checks each player build and all generated templates using LanguageTable", t => {
  const report = join(folder, "audit.json");
  const result = execFileSync(process.execPath, [join(root, "tools/audit_languages.mjs"), output, report, "--if-available"], { encoding: "utf8" });
  if (!existsSync(report)) return t.skip(result.trim());
  const checks = JSON.parse(readFileSync(report, "utf8"));
  assert.ok(checks.some(row => row.file === "Base/Bootstrap.cs" && row.status === "exact"));
  assert.ok(checks.some(row => row.key === "中文" && row.status === "invariant"));
  assert.ok(checks.some(row => row.kind === "concat" && row.status === "exact"));
  assert.ok(checks.some(row => row.kind === "interpolation" && row.status === "exact"));
  assert.ok(checks.some(row => row.key.includes("\n") && row.status === "exact"));
  assert.deepEqual(JSON.parse(readFileSync(join(folder, "audit.unresolved.json"), "utf8")), []);
  assert.match(readFileSync(join(folder, "audit.tsv"), "utf8"), /Scripts\/Online\/DesktopSettings\.cs/);
});

test("Korean event instructions do not inherit the English handbook", () => {
  const topics = ["大富翁说明", "进入方法", "骰子说明", "大富翁世界之旅|", "1.提示窗口中点击开始来进入|",
    "骰子是大富翁中的必须品|", "即将到来", "原先记录", "新的记录", "活跃度", "COMING SOON", "BINGO"];
  for (const topic of topics) {
    const key = Object.keys(rows).find(text => topic.endsWith("|") ? text.startsWith(topic) : text === topic);
    assert.ok(key, topic);
    assert.match(rows[key][1], /[가-힣]/, key);
  }
});
