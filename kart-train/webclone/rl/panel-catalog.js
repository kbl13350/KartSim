// Kart generation, rarity and speed-tier metadata shared by task setup.
const TASK_KART_PREVIEW = `<svg class="kartGlyph" viewBox="0 0 96 52" aria-hidden="true"><path d="M8 35h12l7-13h27l8 8h12l9 6v7H62l-5 7H43l-5-7H20l-4 5H8z" fill="currentColor" opacity=".84"/><circle cx="24" cy="41" r="6" fill="none" stroke="currentColor" stroke-width="3.2"/><circle cx="71" cy="41" r="7" fill="none" stroke="currentColor" stroke-width="3.2"/><path d="M34 22h18M51 22l7 8" fill="none" stroke="#0b1016" stroke-width="2.2" opacity=".75"/></svg>`;
// engineGrade is the game's own generation marker: 2 SR, 3 Z7, 4 HT, 5 HT+, 6 9, 7 X, 8 V1, 9 迅, and 1 covers C1..PRO.
// Names are only used for what the catalog lumps together: the C1..PRO split, the SR-R special series, and Z7+.
const KART_GRADE_LABELS = { 9: "12代 迅", 8: "11代 V1", 7: "10代 X", 6: "9代 9", 5: "8代半 HT+", 4: "8代 HT", 3: "7代 Z7", 2: "6代 SR" };
const KART_EARLY_RULES = [
  ["1代 C1", /(?:^|[^A-Za-z0-9])C1(?:$|[^0-9])/i],
  ["2代 E2", /(?:^|[^A-Za-z0-9])E2(?:$|[^0-9])/i],
  ["3代 G3", /(?:^|[^A-Za-z0-9])G3(?:$|[^0-9])/i],
  ["4代 R4", /(?:^|[^A-Za-z0-9])R4(?:$|[^0-9])/i],
  ["5代 PRO", /(?:^|[^A-Za-z])Pro(?:$|[^A-Za-z])/i],
];
// Fallback for rows served without grade (older payloads): match order is by specificity.
const KART_GENERATION_RULES = [
  ["SR-R 特殊", /SR\s*[-–—]\s*R/i],
  ["12代 迅", /(?:^|[\s\-（(·])迅(?:$|[\s\-）)·])/],
  ["11代 V1", /(?:^|[^A-Za-z0-9])V1(?:$|[^A-Za-z0-9])/],
  ["8代半 HT+", /HT\+/i],
  ["8代 HT", /(?:^|[^A-Za-z])HT(?:$|[^A-Za-z+])/i],
  ["7代半 Z7+", /Z7\+/i],
  ["7代 Z7", /Z7/i],
  ["6代 SR", /SR/i],
  ["10代 X", /(?:^|[^A-Za-z0-9-])X(?:$|[^A-Za-z0-9])/i],
  ["9代 9", /(?:^|[^A-Za-z0-9])9(?:$|[^0-9])/],
  ["5代 PRO", /(?:^|[^A-Za-z])Pro(?:$|[^A-Za-z])/i],
  ["4代 R4", /(?:^|[^A-Za-z0-9])R4(?:$|[^0-9])/i],
  ["3代 G3", /(?:^|[^A-Za-z0-9])G3(?:$|[^0-9])/i],
  ["2代 E2", /(?:^|[^A-Za-z0-9])E2(?:$|[^0-9])/i],
  ["1代 C1", /(?:^|[^A-Za-z0-9])C1(?:$|[^0-9])/i],
];
const KART_GENERATION_ORDER = ["12代 迅", "11代 V1", "10代 X", "9代 9", "8代半 HT+", "8代 HT", "7代半 Z7+", "7代 Z7", "6代 SR", "SR-R 特殊", "5代 PRO", "4代 R4", "3代 G3", "2代 E2", "1代 C1"];
const KART_CATEGORY_BADGES = { "全部车型": "全", "SR-R 特殊": "特", "其他": "其" };
const KART_GENERATION_META = {
  "12代 迅": ["迅", "#ff6b9d"], "11代 V1": ["V1", "#60a5fa"], "10代 X": ["X", "#facc15"],
  "9代 9": ["9", "#c084fc"], "8代半 HT+": ["HT+", "#22d3ee"], "8代 HT": ["HT", "#2dd4bf"],
  "7代半 Z7+": ["Z7+", "#a3e635"], "7代 Z7": ["Z7", "#4ade80"], "6代 SR": ["SR", "#fb923c"],
  "SR-R 特殊": ["SR-R", "#fb7185"], "5代 PRO": ["PRO", "#a78bfa"], "4代 R4": ["R4", "#38bdf8"],
  "3代 G3": ["G3", "#f87171"], "2代 E2": ["E2", "#fdba74"], "1代 C1": ["C1", "#bef264"],
  "其他": ["其他", "#94a3b8"],
};
// itemTitlePanel / itemNameLabel colors from etc_/itemInfoColorByLevel.xml, keyed by itemTable uniqueLevel.
const KART_RARITY_BARS = {
  0: ["#cacaca", "#15181d"], 1: ["#f84836", "#ffffff"], 2: ["#fedb00", "#1c1600"], 3: ["#e65bf8", "#1c0720"],
  4: ["#cacaca", "#15181d"], 5: ["#59e4d9", "#062522"], 6: ["#ba0000", "#ffffff"], 7: ["#ff8f1a", "#201200"],
};
const KART_RARITY_TEXT = { 0: "#969696", 1: "#e82706", 2: "#ffa71d", 3: "#ff2aff", 4: "#969696", 5: "#0afaf0", 6: "#ffde00", 7: "#ff8f1a" };
function kartRarityLevel(rarity) {
  if (rarity === null || rarity === undefined || rarity === "") return null;
  const level = Number(rarity);
  return Number.isInteger(level) ? level : null;
}
function kartRarityStyle(rarity) {
  const level = kartRarityLevel(rarity);
  return (level === null ? null : KART_RARITY_BARS[level]) || ["#334155", "#e7eef7"];
}
function kartTypeLabel(type) {
  return type === 1 ? "道具" : type === 2 ? "竞速" : "车型";
}
function kartGeneration(row) {
  const name = row.name || "";
  const grade = Number(row.grade);
  if (Number.isInteger(grade)) {
    if (grade === 1) return KART_EARLY_RULES.find(([, pattern]) => pattern.test(name))?.[0] || "其他";
    if (grade === 2 && /SR\s*[-–—]\s*R/i.test(name)) return "SR-R 特殊";
    if (grade === 3 && /Z7\+/i.test(name)) return "7代半 Z7+";
    if (KART_GRADE_LABELS[grade]) return KART_GRADE_LABELS[grade];
  }
  return KART_GENERATION_RULES.find(([, pattern]) => pattern.test(name))?.[0] || "其他";
}
function kartGenerationBadge(row) {
  const generation = kartGeneration(row);
  const [label, color] = KART_GENERATION_META[generation] || KART_GENERATION_META["其他"];
  return `<span class="kartGeneration" style="--generation-color:${color}" title="${esc(generation)}">${esc(label)}</span>`;
}
const SPEED_TIERS = {
  "国服": [
    { label: "常规", tiers: [["标准", "标准"], ["无限", "无限"], ["真无限", "真无限"]] },
    { label: "速度档", tiers: [["S0", "S0 慢速"], ["S1", "S1 普通"], ["S2", "S2 快速"], ["S3", "S3 高速"]] },
  ],
  "国服复古": [{ label: "复古档位", tiers: [["新手", "新手"], ["初级", "初级"], ["L3", "L3"], ["L2", "L2"], ["L1", "L1"], ["Pro", "Pro"]] }],
  "韩服复古": [{ label: "复古档位", tiers: [["新手", "新手"], ["初级", "初级"], ["L3", "L3"], ["L2", "L2"], ["L1", "L1"], ["Pro", "Pro"]] }],
};
// Same kart, no boost: theoretical top-speed ranking, with 国服·标准 = 100%.
const SPEED_RANKING = [
  { version: "韩服复古", tier: "Pro", relative: 141.3 },
  { version: "国服复古", tier: "Pro", relative: 141.1 },
  { version: "国服", tier: "S3", relative: 119.8 },
  { version: "韩服复古", tier: "L1", relative: 119.7 },
  { version: "韩服复古", tier: "L2", relative: 119.3 },
  { version: "国服复古", tier: "L1", relative: 115.2 },
  { version: "国服复古", tier: "L2", relative: 111.0 },
  { version: "韩服复古", tier: "L3", relative: 107.1 },
  { version: "国服复古", tier: "L3", relative: 107.0 },
  { version: "国服", tier: "S2", relative: 105.6 },
  { version: "国服", tier: "标准", relative: 100.0 },
  { version: "国服", tier: "无限", relative: 100.0 },
  { version: "国服复古", tier: "新手", relative: 95.6 },
  { version: "国服复古", tier: "初级", relative: 95.6 },
  { version: "韩服复古", tier: "新手", relative: 95.6 },
  { version: "韩服复古", tier: "初级", relative: 95.6 },
  { version: "国服", tier: "真无限", relative: 94.2 },
  { version: "国服", tier: "S1", relative: 94.2 },
  { version: "国服", tier: "S0", relative: 84.1 },
];
const speedTierValues = version => SPEED_TIERS[version].flatMap(group => group.tiers.map(([value]) => value));
const speedTierEntry = (version, tier) => SPEED_TIERS[version].flatMap(group => group.tiers.map(([value, label]) => ({ value, label, group: group.label }))).find(row => row.value === tier);
const OBSERVATION_GROUPS = [
  { name: "车辆状态", rows: [
    ["纵向速度", "forwardSpeed / 60"],
    ["横向速度", "lateralSpeed / 20"],
    ["垂直速度", "竖直速度 / 20"],
    ["偏航角速度", "yawRate / 3，限制在 ±2"],
    ["车头俯仰", "车头方向向量的 Y 分量 × 2"],
    ["车身侧倾", "车身右方向向量的 Y 分量 × 2"],
    ["转向量", "当前转向角 × 5"],
    ["漂移状态", "漂移中为 1，否则为 0"],
    ["漂移方向", "漂移方向值"],
    ["漂移时长", "driftTime / 2，最多 2 秒"],
    ["侧滑角", "slipAngle，限制在 ±1.5"],
    ["加速气槽", "boostGauge，最多 1.5"],
    ["氮气库存", "nitro / 2"],
    ["加速剩余时间", "boostTime / 3，最多 3 秒"],
    ["起步加速", "physicsState = 1 时为 1"],
    ["碰墙", "上一决策期间碰墙为 1"],
    ["小喷", "physicsState = 2 时为 1"],
    ["加速器", "physicsState = 3 或 4 时为 1"],
    ["双重加速", "physicsState = 10 时为 1"],
    ["变形动画", "animationSlot 为 2/4/5/6 时为 1"],
    ["瞬时加速槽", "instantGauge / 容量"],
    ["瞬时加速", "瞬发加速激活时为 1"],
    ["充电器启用", "充电器存在且可用时为 1"],
    ["充电进度", "待用次数 / 容量"],
    ["充电器激活", "充电器生效时为 1"],
    ["充电剩余", "剩余时间 / 总时长"],
    ["正式起步窗口", "比赛开始不足 100ms 时为 1"],
    ["上一步转向", "上一动作的转向输入"],
    ["上一步油门", "上一动作的加速输入"],
    ["上一步漂移", "上一动作的漂移输入"],
    ["上一步加速器", "上一动作的加速器输入"],
    ["上一步超速", "上一动作的 exceed 输入"],
    ["腾空程度", "离地高度 / 5，含跳跃提示"],
  ]},
  { name: "前方路线门", rows: Array.from({ length: 5 }, (_, gate) => [
    ["前向距离", "门前向距离 / 100，限制在 ±4"],
    ["横向距离", "门横向距离 / 100，限制在 ±4"],
    ["高差", "(门高度 - 车辆高度) / 30，限制在 ±2"],
    ["法向前向", "门法向量与车头的点积"],
    ["法向横向", "门法向量与车身右方向的点积"],
  ].map(([name, detail]) => [`第 ${gate + 1} 门 · ${name}`, detail])).flat()},
  { name: "边界射线", rows: [
    ...[-90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90].map(angle =>
      [`${angle}° 射线距离`, "命中距离 / 80；±60° 及以上最远 30m"]),
    ...[-90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90].map(angle =>
      [`${angle}° 边缘/落差`, "该方向无路或出现落差时为 1"]),
  ]},
  { name: "终点信息", rows: [
    ["最后一圈", "route.lap 等于目标圈数时为 1"],
    ["距终点", "剩余距离 / 1000（公里）"],
  ]},
];
const OBSERVATION_DIM_COUNT = OBSERVATION_GROUPS.reduce((total, group) => total + group.rows.length, 0);
// 16 ms per physics tick. 31.25 Hz (repeat 2) is the trained default; slower
// rhythms make each decision cover more game time and need fewer network calls.
const TASK_FREQUENCIES = [
  { value: "62.5", repeat: 1, label: "62.5 Hz", note: "最高" },
  { value: "31.25", repeat: 2, label: "31.25 Hz", note: "默认" },
  { value: "20.8333", repeat: 3, label: "20.8333 Hz", note: "建议下限" },
  { value: "15.625", repeat: 4, label: "15.625 Hz", note: "不推荐" },
  { value: "7.8125", repeat: 8, label: "7.8125 Hz", note: "不推荐" },
  { value: "3.90625", repeat: 16, label: "3.90625 Hz", note: "不推荐" },
  { value: "1.953125", repeat: 32, label: "1.953125 Hz", note: "不推荐" },
  { value: "0.9765625", repeat: 64, label: "0.9765625 Hz", note: "最低 · 不推荐" },
];
const taskFrequencyLabel = row => `${row.label}${row.note ? `（${row.note}）` : ""}`;
const taskFrequency = value => TASK_FREQUENCIES.find(row => row.value === String(value)) || TASK_FREQUENCIES[1];
const taskFrequencyFromRepeat = repeat => (TASK_FREQUENCIES.find(row => row.repeat === Number(repeat)) || TASK_FREQUENCIES[1]).value;
const taskRepeat = value => taskFrequency(value).repeat;
const TASK_DEFAULTS = { mode: "个人", speedVersion: "国服", speedTier: "标准", freq: "31.25" };
function defaultTaskDraft(track = S.track, kart = S.kart) {
  return { track, kart, ...TASK_DEFAULTS };
}
