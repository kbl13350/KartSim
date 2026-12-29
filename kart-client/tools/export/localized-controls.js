// Localize the desktop controls with no dedicated PNGs in the game's language archives.
// The icon, border, colours and button states come from the same UI as webui.py.
import { f5 } from "@game/generated/formats.js";
import { gameLocale, tr } from "@game/i18n/locale.ts";
import { paintRandomTeamToggle } from "@game/ui/random-team-art.ts";

export async function controls(library, send) {
  const family = "KartSim Main Menu";
  await f5(family, await library.canonicalCandidates("gui_/font/SourceHanSansCN-Bold.otf")[0].bytes());
  const ko = gameLocale() === "ko";
  const draw = async (source, paint, target = source) => {
    const image = new Image();
    image.src = "data:image/png;base64," + globalThis.languagePlates[source];
    await image.decode();
    const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height });
    const pen = canvas.getContext("2d");
    pen.drawImage(image, 0, 0);
    // Stretch a clean slice of the original control across its label area.
    const field = (x, y, width, height, sample = x) => pen.drawImage(image, sample, y, 1, height, x, y, width, height);
    const label = (text, x, y, size, width, ink = "white", align = "center") => {
      Object.assign(pen, { font: `bold ${size}px "${family}",sans-serif`, fillStyle: ink, textAlign: align, textBaseline: "middle" });
      pen.fillText(text, x, y, width);
    };
    paint({ pen, image, field, label, width: image.width, height: image.height });
    await send(`controls/${target}`, canvas);
  };

  for (const [i, title] of [tr("竞争排位赛"), tr("跑跑通行证")].entries())
    for (const state of ["-blank", "", "-over", "-down"])
      await draw(`ui/home-board${i}-blank`, ({ pen, image, label }) => {
        // Crop the sliver of the original caption at the right edge of the plate.
        pen.drawImage(image, 410, 4, 154, 122, 410, 4, 172, 122);
        if (state === "-blank") return;
        if (state) {
          pen.globalCompositeOperation = "source-atop";
          pen.fillStyle = "rgba(255,255,255,0.1)";
          pen.fillRect(0, 0, pen.canvas.width, pen.canvas.height);
        }
        Object.assign(pen, { shadowColor: "#0006", shadowOffsetY: 4, shadowBlur: 6 });
        label(title, 26, 65, ko ? 48 : 38, 390, "white", "left");
      }, `ui/home-board${i}${state}`);

  for (const state of ["", "-over", "-down"])
    await draw("ui/home-pop-ok" + state, ({ field, label }) => {
      field(170, 28, 156, 68);
      label(tr("确定"), 248, 64, 44, 210, state === "-down" ? "#c6d3dd" : "white");
    });

  // The account values, shortcut names and checkboxes are live Unity controls.
  for (const account of [true, false]) {
    const buttons = account
      ? [["acc-close", tr("关闭"), 256, 780], ["acc-out", tr("退出登录"), 536, 780], ["acc-name", tr("修改昵称"), 692, 610]]
      : [["quick-ok", tr("完成"), 196, 984], ["quick-default", tr("恢复默认"), 476, 984]];
    function button({ field, label }, name, title, x, y, state) {
      const blue = name === "quick-ok" || name === "acc-close", height = name === "acc-name" ? 60 : 80;
      field(x + 8, y + 4, 248, height - 8);
      label(title, x + 132, y + height / 2, 30, 238, blue ? "white" : ["#3d3d3d", "#00559d", "#386080"][state]);
    }
    await draw(account ? "ui/home-account" : "ui/home-quickset", ({ field, label, width }) => {
      field(8, 8, width - 16, 58);
      label(tr(account ? "账号信息" : "快速进入设置"), width / 2, 36, 40, width - 80);
      if (account) {
        field(20, 78, 264, 498);
        field(20, 600, 264, 76);
        ["账号名", "等级", "经验", "点券", "金币", "K币", "战绩", "注册时间", "游戏昵称"].forEach((name, i) =>
          label(tr(name), 272, i === 8 ? 638 : 118 + 60 * i, 30, 238, "#486aa3", "right"));
      } else {
        field(20, 80, width - 40, 70);
        label(tr("选择显示在大厅左侧的模式（最多 {count} 个）", { count: 7 }), 72, 118, 28, width - 112, "#2a3750", "left");
      }
      for (const [name, title, x, y] of buttons) button({ field, label }, name, title, x, y, 0);
    });
    for (const [name, title] of buttons)
      for (const [state, id] of [["over", 1], ["down", 2]])
        await draw(`ui/home-${name}-${state}`, ctx => button(ctx, name, title, 0, 0, id));
  }

  for (const [key, title] of [["items", "我的物品"], ["tracks", "选择赛道"], ["mode", "模式"]]) {
    const colors = ["#dce5f0", "white", "#adbed1", "#4c576d"];
    for (const [i, state] of ["up", "over", "down", "off"].entries())
      await draw(`ui/room-${key}-${state}`, ({ field, label }) => {
        field(2, 49, 76, 26);
        label(tr(key === "tracks" ? "赛道" : title), 40, 62, 15, 73, colors[i]);
      });
    if (key === "mode") continue;
    for (let i = 0; i < 3; i++)
      await draw(`solo/ready-${key}${i}`, ({ field, label }) => {
        field(80, 8, 158, 50);
        label(tr(title), 148, 32, 22, 166, ["#70819c", "#99adc8", "#58677c"][i]);
      });
  }
  for (const [name, title] of [["host", ko ? "방장" : "Host"], ["host-me", ko ? "방장" : "Host"], ["changing", ko ? "장착 중" : "Changing"]])
    await draw("ui/room-tag-" + name, ({ field, label }) => {
      field(95, 3, 150, 40, 237);
      label(title, 108, 22, 24, 136, name === "host" ? "#f9b908" : "#253652", "left");
    });
  for (const name of ["solo/picker-difficulty", "ui/room-level"])
    await draw(name, ({ pen, label }) => {
      pen.clearRect(0, 0, 40, 18);
      label(ko ? "난이도" : "Level", 19, 9, 12, 37);
    });
  await draw("solo/ready-random", ({ pen, label }) => {
    pen.clearRect(0, 0, 416, 48);
    label(ko ? "랜덤 트랙의 완주 기록도 연습 목표에 반영됩니다." : "Random track times count toward practice goals.", 208, 24, 15, 400);
  });
  for (const who of ["host", "guest", "over"])
    for (const enabled of [true, false])
      await draw(`ui/room-mix-${who}-${enabled ? "on" : "off"}`, ({ pen }) => {
        pen.clearRect(0, 0, 508, 80);
        pen.scale(2, 2);
        paintRandomTeamToggle(pen, { x: 1, y: 1, width: 252, height: 38 }, { hovered: who === "over", disabled: who === "guest", enabled });
      });
}
