import { activeBrowserSession } from "../account/account-runtime";
import { SeasonApi, seasonError } from "../season/api";
import { btn, Original, type BmlHooks } from "../season/original";
import { specialModes, type RotationInfo } from "./rotation-rules";

const modes = specialModes.filter((m) => m.channel === "RotationMode");
const dayMs = 86400000,
  zone = 8 * 3600000;
const taskKeys = ["", "Join", "Goalin", "Win", "Play", "GoalinRanking"];
const folder = "stage_/common/rotationMode";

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
/** The list and the room open the same original mission dialog. */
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

export async function showRoomModeInfo(options: Record<string, unknown>, gameplay: string) {
  const mode = modes.find((m) => m.gameplay === gameplay);
  if (!mode) throw new Error("房间不属于轮换模式");
  const session = activeBrowserSession();
  const close = options.cancel as () => void;
  let progress: Record<string, number> = {};
  let clockOffset = 0;
  const u = await Original.load({
    library: options.library as Parameters<typeof Original.load>[0]["library"],
    root: options.root as HTMLElement,
    cancel: close,
    play: options.onActivate as () => void,
    session,
    title: "模式信息",
    windows: { rotationInfo: "dialog/rotationModeInfo/mq_dialog@zz" },
    folders: [folder, folder + "/guide", "dialog/rotationModeInfo"],
    paint(u) {
      const now = clockOffset ? Date.now() + clockOffset : (session?.serverNow() ?? Date.now());
      u.modal();
      u.draw("rotationInfo", details(u, "rotationInfo", mode, now, progress, close));
    },
  });
  u.render();
  if (session) {
    void new SeasonApi(session).read().then(({ account }) => {
      if (u.c.isDisposed) return;
      progress = account.state.progress ?? {};
      clockOffset = account.now - Date.now();
      u.render();
    }).catch(error => {
      if (!u.c.isDisposed) u.toast(seasonError(error));
    });
  }
  return {
    dispose() { u.dispose(); },
    setBusy(busy: boolean) {
      u.c.element.inert = busy;
    },
  };
}
