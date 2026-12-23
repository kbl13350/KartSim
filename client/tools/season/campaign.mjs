import { fields as a, rows, period } from "./source.mjs";
import { routeTime } from "./route-time.mjs";

const labels = {
  animal: "动物战队",
  retireman: "R 军团",
  godius: "高迪奥斯",
  china: "龙之战队",
  northeu: "太空战队",
  santa: "圣诞战队",
  castle: "城堡战队",
  DynamiteRobot: "机器皮蛋",
  HammerRobot: "机器宝宝",
  pirate: "海盗战队",
  eagle: "皮蛋超人",
  bike: "热血战队",
  twotop: "黑杰克",
  abyss: "深海战队",
  witchUnion: "魔女联盟",
  threeKingdoms: "三国战队",
};
const tracks = [
  "ice_I04",
  "panda_I01",
  "village_I01",
  "forest_I05",
  "desert_I01",
  "tomb_I04",
  "brodi_I01",
  "ice_I02",
];
const nums = (node) =>
  Object.fromEntries(Object.entries(a(node)).map(([k, v]) => [k, k === "name" ? v : Number(v)]));

export async function campaignRules(read, library, formats) {
  const root = await read("/etc_/aiCampaign@cn.xml");
  const table = rows(root, "AiLevelList")[0];
  const levels = rows(table, "aiGroup").map((n) =>
    rows(n, "level").map((node) => {
      const { speed, ...settings } = nums(node);
      return { ...settings, speedCm: Math.round(speed * 100) };
    }),
  );
  const factors = a(rows(root, "SpeedFactorByPveLevel")[0]);
  const bp = rows(root, "BpVariation")[0];
  const roster = await library.timeAttackGarageCatalog();
  const teams = rows(root, "Campaign")
    .filter((n) => a(n).opened !== "false")
    .map((n) => {
      const v = a(n),
        riders = rows(n, "AiRider").map(nums);
      if (
        !labels[v.name] ||
        !levels[+v.levelType] ||
        riders.length !== 4 ||
        riders.some(
          (r) =>
            !r.name ||
            !roster.karts.some((k) => k.itemId === r.kart) ||
            !roster.characters.some((c) => c.itemId === r.character),
        )
      )
        throw Error("Missing campaign resources " + v.name);
      return {
        id: +v.id,
        name: v.name,
        title: labels[v.name],
        level: +v.levelType,
        ...period(v.openPeriod),
        specials: rows(n, "SpecialAttack").map((t) => a(t).type),
        riders,
      };
    });
  const tracksByID = await library.trackMetadataCatalog();
  const minimum = await routeTime(library, formats);
  const courses = [];
  for (const id of tracks) {
    const t = tracksByID.find((t) => t.id === id);
    if (!t || !t.laps) throw Error("Missing challenge track " + id);
    courses.push({ id, title: t.cnTitle || id, laps: t.laps, minimum: await minimum(id, t.laps) });
  }
  return {
    ...teams.find((t) => t.name === "santa"),
    teams,
    levels,
    courses,
    specialStart: +a(table).saStartTime,
    factors: [+factors.easy, +factors.normal, +factors.hard].map((v) => Math.round(v * 100)),
    points: bp.children.map((n) => +a(n).val),
    retire: +a(bp).retire,
    thresholds: rows(root, "bpLevels")[0].children.map((n) => +a(n).bp),
  };
}
