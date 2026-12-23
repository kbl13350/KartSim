import { activeBrowserSession } from "../account/account-runtime";
import { SeasonApi, seasonError } from "../season/api";
import { btn, named, offset, Original, type Rect, type BmlHooks } from "../season/original";
import { withAttributes } from "../ui/bml-kit";
import { specialModes, specialOpen, type RotationInfo } from "./rotation-rules";

const modes = specialModes.filter((m) => m.channel === "RotationMode");
const dayMs = 86400000,
  zone = 8 * 3600000;
const taskKeys = ["", "Join", "Goalin", "Win", "Play", "GoalinRanking"];
const folder = "stage_/common/rotationMode";

export const rotationWindows = {
  rotation: "stage_/mainMenu/mqRotationMode@zz",
  modeCard: "stage_/mainMenu/modeCardRotationMode@zz",
  rotationInfo: "dialog/rotationModeInfo/mq_dialog@zz",
};
export function rotationReward(m: RotationInfo, index: number) {
  const task = m.tasks[index];
  if (!task) return;
  return (
    task.item ?? {
      category: 0,
      itemId: 0,
      count: task.rp || task.lucci,
      name: task.rp ? "RP" : "金币",
      currency: task.rp ? "rp" : "lucci",
    }
  );
}
export function rotationProgress(
  now: number,
  mode: RotationInfo,
  index: number,
  progress: Record<string, number>,
) {
  const start = Math.floor((now + zone) / dayMs) * dayMs - zone;
  return progress[`rotation.${start}.${mode.id}.${index}`] ?? 0;
}
/** The same mission and description controls occur both on the right menu and in the room popup. */
function details(
  u: Original,
  window: string,
  m: RotationInfo,
  now: number,
  progress: Record<string, number>,
  close: () => void,
): BmlHooks {
  let index = 0;
  const label = (key: string) => u.string(window, key);
  return {
    visible: (_, k) => {
      if (/^rewardItem_[12]$/.test(k)) index = Number(k.at(-1)) - 1;
      if (k === "rewardItemTxt") return false;
      if (k.startsWith("selectedMissionScheduleBg_")) return Number(k.at(-1)) === m.days.length;
    },
    image: (_, k) => {
      if (k === "modeGuideImg") return u.c.texture("modeThumb_" + m.guide);
      if (/^day[0-2]$/.test(k)) return u.c.texture("icon_" + m.days[Number(k.at(-1))]);
    },
    label: (_, k) => {
      const task = m.tasks[index];
      if (k === "selectedModeGuideTitle" || k === "selectedMissionTitleBig") return m.name;
      if (k === "selectedModeGuideTxt")
        return label("gameType_" + m.desc + "_modeDesc").replaceAll("|", "\n");
      if (!task) return;
      if (k === "rewardCountInfo") return "×" + (task.item?.count ?? (task.rp || task.lucci));
      if (k === "missionNumber") return label("missionNumber_" + (index + 1));
      if (k === "missionTitle")
        return label("missionType_" + taskKeys[task.type]).replace("%d", String(task.rank));
      if (k === "missionCount") {
        const count = rotationProgress(now, m, index, progress);
        return label(count >= task.limit ? "missionCountTxt" : "missionCountTxtEnable")
          .replace("%d", String(count))
          .replace("%d", String(task.limit));
      }
    },
    draw: (_, k, r) => {
      if (k === "rewardItemPanel") {
        u.item(rotationReward(m, index), r);
        return true;
      }
    },
    button: (_, k) => (k === "okButton" ? btn("确定", close) : undefined),
  };
}

export class RotationWindow {
  private anchor = 0;
  private readAt = 0;
  private seq = 0;
  private progress: Record<string, number> = {};
  current = modes[0]!;
  info = false;
  list = false;
  private get now() {
    return this.anchor
      ? this.anchor + Date.now() - this.readAt
      : (activeBrowserSession()?.serverNow() ?? Date.now());
  }
  get open() {
    return specialOpen(this.current, this.now);
  }
  constructor(private select: (m: RotationInfo) => void) {}
  async refresh(u: Original, pick = false) {
    const seq = ++this.seq;
    const session = activeBrowserSession();
    if (session)
      try {
        const view = await new SeasonApi(session).read();
        if (seq !== this.seq || u.c.isDisposed) return;
        this.anchor = view.account.now;
        this.readAt = Date.now();
        this.progress = view.account.state.progress ?? {};
      } catch (e) {
        if (!u.c.isDisposed) u.toast(seasonError(e));
      }
    if (u.c.isDisposed || seq !== this.seq) return;
    if (pick) {
      this.list = false;
      this.info = false;
      this.choose(u, modes.find((m) => specialOpen(m, this.now)) ?? modes[0]!);
    } else u.render();
  }
  leave() {
    this.seq++;
    this.info = false;
    this.list = false;
  }
  closeInfo(u: Original) {
    this.info = false;
    u.render();
  }
  choose(u: Original, m: RotationInfo) {
    this.current = m;
    this.list = false;
    if (this.open) this.select(m);
    u.render();
  }
  paint(u: Original, right: Rect, locked: boolean) {
    const now = this.now;
    const current = this.current;
    u.draw(
      "rotation",
      details(u, "rotation", current, now, this.progress, () => {}),
      right,
    );
    const grid = u.c.layout(named(u.root("rotation"), "modeButtonList"), right);
    const ordered = modes.slice().sort((a, b) => Number(specialOpen(b, now)) - Number(specialOpen(a, now)));
    ordered.forEach((m, i) => {
      const open = specialOpen(m, now),
        selected = m === current;
      const box = offset(grid, 4, i * 92 + 4, 292, 80);
      const card = withAttributes(u.root("modeCard"), { autoLoadImage: `day_btn_${m.button}_0@zz` });
      u.draw(
        "modeCard",
        {
          visible: (_, k) => {
            if (k === "dim") return false;
            if (k === "selectedImg") return selected;
            if (k === "infoMark") return open;
            if (/^day[0-2]$/.test(k)) return Number(k.at(-1)) < m.days.length;
          },
          image: (_, k) => {
            if (/^day[0-2]$/.test(k)) return u.c.texture("icon_" + m.days[Number(k.at(-1))] + "@cn");
            if (k === "modeCard" && !open) return u.c.texture(`day_btn_${m.button}_04@cn`);
          },
          draw: (_, k, r) => {
            if (k === "rewardItemPanel") {
              u.item(rotationReward(m, 0), r);
              return true;
            }
          },
          button: (_, k) =>
            k === "modeCard"
              ? btn(m.name, () => this.choose(u, m), locked, selected, "rotation." + m.id)
              : undefined,
        },
        box,
        card,
        "card." + m.id,
      );
      const detail = () => {
        if (locked) return;
        this.current = m;
        this.info = true;
        if (open) this.select(m);
        u.render();
      };
      u.c.addButton("info." + m.id, offset(box, 264, 0, 28, 28), m.name + " · 模式信息", detail, locked);
    });
  }
  popup(u: Original, close = () => this.closeInfo(u)) {
    if (!this.info) return;
    u.modal();
    u.draw("rotationInfo", details(u, "rotationInfo", this.current, this.now, this.progress, close));
  }
}
export const rotationFolders = [folder, folder + "/guide", folder + "/modeButton", "dialog/rotationModeInfo"];

export async function showRoomModeInfo(options: Record<string, unknown>, gameplay: string) {
  const mode = modes.find((m) => m.gameplay === gameplay);
  if (!mode) throw new Error("房间不属于轮换模式");
  const rotation = new RotationWindow(() => {});
  rotation.current = mode;
  rotation.info = true;
  const u = await Original.load({
    library: options.library as Parameters<typeof Original.load>[0]["library"],
    root: options.root as HTMLElement,
    cancel: options.cancel as () => void,
    play: options.onActivate as () => void,
    session: activeBrowserSession(),
    title: "模式信息",
    windows: { rotationInfo: rotationWindows.rotationInfo },
    folders: rotationFolders,
    paint: (u) => rotation.popup(u, options.cancel as () => void),
  });
  u.render();
  void rotation.refresh(u);
  return {
    dispose() {
      rotation.leave();
      u.dispose();
    },
    setBusy(busy: boolean) {
      u.c.element.inert = busy;
    },
  };
}
