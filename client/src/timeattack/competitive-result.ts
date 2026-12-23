import { d5, dn, dt, Eo, p2 } from "../generated/formats.js";
import { U1, fn } from "../generated/library.js";
import { loadBml, attribute, nodeName, type Node, type BmlLibrary, type ResourceFile } from "../ui/bml-kit";
import type { ContestScore } from "../account/rewards";
import { TimeAttackResultOverlay } from "./race-display-state";

const folder = "stage_/timeAttack";
function fields(node: Node, map = new Map<string, Node>(), prefix = "") {
  const name = nodeName(node);
  const key = name ? (prefix ? prefix + "." : "") + name : prefix;
  if (name) map.set(key, node);
  for (const child of node.children) fields(child, map, key);
  return map;
}

// Use the separate competitive panel from the race HUD. The standard
// training-result RP/Lucci layout has no point or grade fields.
export async function loadCompetitiveResult(library: BmlLibrary) {
  const tree = await loadBml(library, folder, "mq_window@zz");
  const source = [...fields(tree).values()].find((n) => nodeName(n) === "competitiveResultPanel");
  if (!source) throw Error("竞争排位赛结算画面缺失");
  // The 3D HUD renderer calls the BML ImageBoard primitive a Panel.
  const panel = {
    ...source,
    children: source.children.map((n) =>
      n.name === "ImageBoard"
        ? {
            ...n,
            name: "Panel",
            attributes: n.attributes.map((a) => (a.name === "image" ? { ...a, name: "texture" } : a)),
          }
        : n,
    ),
  };
  const labels = fields({ ...panel, attributes: [] });
  const textures = new Set<string>();
  function collect(n: Node) {
    const t = attribute(n, "texture");
    if (t) textures.add(t);
    n.children.forEach(collect);
  }
  collect(panel);
  for (let i = 1; i <= 5; i++) textures.add("resultGrade_" + i);
  const art = new Map(
    await Promise.all(
      [...textures].map(async (name) => {
        const file = U1(library, [folder], name) as ResourceFile;
        return [name, await p2(await file.bytes())] as const;
      }),
    ),
  );
  const root = d5(panel, art);
  return new TimeAttackResultOverlay(root, {
    createRenderer: () => new fn(new Map()),
    buildItems: (definition, values, width, height) => {
      const result = values.contest as ContestScore | undefined;
      const text = new Map<Node, string>();
      const put = (key: string, value: unknown) => {
        const n = labels.get(key);
        if (n) text.set(n, String(value));
      };
      const time = (key: string, ms: number) => {
        for (const [k, v] of Object.entries(Eo(ms))) put(key + "." + k, v);
      };
      const elapsed = Number(values.elapsedMs);
      time("newrecord_time.timeinfo", elapsed);
      time("newrecord_time.bestinfo", Number(values.modeBestMs ?? elapsed));
      time("driveInfo.recordInfo.record", elapsed);
      put("driveInfo.crashInfo.count", values.crashCount ?? 0);
      put("driveInfo.boosterInfo.count", values.boosterCount ?? 0);
      put("driveInfo.trackPoint", result?.points ?? 0);
      put("driveInfo.recordInfo.point", result?.record ?? 0);
      put("driveInfo.crashInfo.point", result?.crash ?? 0);
      put("driveInfo.boosterInfo.point", result?.booster ?? 0);
      const images = new Map(art);
      if (result) images.set("resultGrade_1", art.get("resultGrade_" + result.grade)!);
      const commands = dn(definition, width, height, {
        visibility: (n: Node) => {
          if (n === panel) return true;
          if (nodeName(n) === "newCompetitiveRecord") return values.newCompetitive === true;
          if (nodeName(n) === "grade") return !!result;
        },
        text: (n: Node) => text.get(n),
      });
      return dt(commands, images);
    },
  });
}
