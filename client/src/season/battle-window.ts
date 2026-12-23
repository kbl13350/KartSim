import { Tl0 as RoomRiders } from "../generated/multiplayer.js";
import { _7 as TrackPicker } from "../generated/ui.js";
import { popupLayer, type PopupLayer } from "../ui/game-popups";
import { findTrackChoice } from "../resources/track-duplicates";
import { loadStoryTrackCard, type StoryTrackCard, type StoryTrackCardLibrary } from "../ui/story-track-card";
import type { ReadyTrack, TrackChoice } from "../timeattack/ready-flow";
import { playerTeam } from "./campaign";
import { isOpen, type BattleRider } from "./api";
import { attr, btn, named, offset, type Rect } from "./original";
import type { PageFactory } from "./window";

type RosterEntry = {
  playerId: string;
  name: string;
  team: number;
  equipment: { itemIds: Record<number, number> };
};
function racer(r: BattleRider, i: number): RosterEntry {
  const itemIds: Record<number, number> = {
    1: r.character,
    3: r.kart,
    2: r.color,
    70: r.dye,
    4: 0,
    8: 0,
    9: 0,
    11: 0,
    16: 0,
    18: 0,
    26: 0,
    52: 0,
  };
  for (const [key, id] of [
    [8, r.goggle],
    [9, r.balloon],
    [11, r.headBand],
    [16, r.handGearL],
    [18, r.uniform],
  ] as const) {
    if (id) itemIds[key] = id;
  }
  return { playerId: String(i), name: r.name, team: i < 4 ? 2 : 1, equipment: { itemIds } };
}
const modes = ["easy", "normal", "hard"];
const room = "stage_/battleReady";
const dialog = "dialog/selectCampaign";
const mq = "stage_/mqReady";

export const battleWindow: PageFactory = (h) => {
  const d = h.view.catalog.campaign;
  const teams = d.teams.filter((t) => isOpen(t, h.now()));
  let selected = teams.find((t) => t.id === d.id) ?? teams[0]!;
  let course = d.courses[0]!,
    difficulty = 1,
    index = teams.indexOf(selected),
    pending = difficulty;
  let changing = true,
    entered = false,
    disposed = false;
  const summary = h.session.summary();
  const equipment = h.rider?.equipment as RosterEntry["equipment"] | undefined;
  const me = racer(
    {
      ...playerTeam[0]!,
      name: summary?.account.nickname || summary?.account.username || "车手",
      character: h.rider?.characterItemId ?? 1,
      kart: h.rider?.vehicleItemId ?? 1644,
    },
    0,
  );
  if (equipment)
    me.equipment = {
      ...equipment,
      itemIds: {
        ...me.equipment.itemIds,
        ...equipment.itemIds,
        1: me.equipment.itemIds[1]!,
        3: me.equipment.itemIds[3]!,
      },
    };
  let members: RosterEntry[] = [];
  const riders = new RoomRiders(h.library, h.render, (e: unknown) => console.warn("战队车手载入失败", e));
  const roster = () => {
    members = [
      me,
      ...playerTeam.map((r, i) => racer(r, i + 1)),
      ...selected.riders.map((r, i) => racer(r, i + 4)),
    ];
    riders.update({ mode: "team", gameplay: "item", members });
  };
  const library = h.library as unknown as StoryTrackCardLibrary & {
    timeAttackTrackCatalog(): Promise<ReadyTrack[]>;
  };
  const catalog = library
    .timeAttackTrackCatalog()
    .then((all) => d.courses.flatMap((c) => findTrackChoice(all, c.id) ?? []));
  let layer: PopupLayer | undefined;
  let card: StoryTrackCard | undefined,
    picker:
      { dispose(): void; show(): void; onKeyDown(e: KeyboardEvent): void; element: HTMLElement } | undefined,
    picking = false;
  const loadCard = async () => {
    const id = course.id;
    card = undefined;
    const track = findTrackChoice(await catalog, id);
    if (!track || disposed) return;
    const next = await loadStoryTrackCard(library, track);
    if (!disposed && course.id === id) {
      card = next;
      h.render();
    }
  };
  const refreshCard = () =>
    void loadCard().catch(() => {
      if (!disposed) h.toast("赛道预览载入失败");
    });
  const finishPicker = () => {
    picker?.dispose();
    picker = undefined;
    picking = false;
    layer?.dispose();
    layer = undefined;
    h.render();
  };
  const pick = async () => {
    if (picking || h.busy) return;
    picking = true;
    try {
      const tracks = await catalog;
      if (disposed || !picking) return;
      layer = popupLayer(h.root, { zIndex: 9901 });
      const dialog = await (
        TrackPicker as unknown as {
          load: (o: Record<string, unknown>) => Promise<NonNullable<typeof picker>>;
        }
      ).load({
        root: layer.element,
        library,
        tracks,
        randomGroups: [],
        selectedTrackId: course.id,
        randomTrackNames: new Map(),
        favoriteTrackIds: new Set(),
        getFavoriteCount: () => 0,
        onFavoriteChange: () => {},
        onNotice: (_r: unknown, text: string) => h.toast(text),
        onConfirm: (choice: TrackChoice) => {
          if (choice.kind === "track") {
            course = d.courses.find((c) => c.id === choice.track.id) ?? course;
            refreshCard();
          }
          finishPicker();
        },
        onCancel: finishPicker,
        onInteraction: h.play,
      });
      if (disposed || !picking) {
        dialog.dispose();
        return;
      }
      picker = dialog;
      picker.show();
    } catch (e) {
      finishPicker();
      if (!disposed) h.toast(e instanceof Error ? e.message : "赛道选择载入失败");
    }
  };
  const leave = () => {
    if (picking) finishPicker();
    else if (changing && entered) {
      changing = false;
      h.render();
    } else h.close();
  };
  const accept = () => {
    if (h.busy || !teams[index]) return;
    selected = teams[index]!;
    difficulty = pending;
    entered = true;
    changing = false;
    roster();
    h.render();
  };
  return {
    windows: {
      ready: room + "/stage_window@zz",
      rider: mq + "/riderCard@zz",
      teams: dialog + "/selectCampaign@zz",
    },
    folders: [room, mq, "stage_/gameReady", dialog],
    ready() {
      roster();
      refreshCard();
    },
    leave,
    key(e) {
      if (picking) {
        picker?.onKeyDown(e);
        return;
      }
      if (e.key === "F5") {
        e.preventDefault();
        if (!changing && !h.busy) h.battle({ track: course.id, team: selected.id, difficulty });
        return;
      }
      if (e.key === "Enter" && changing) {
        e.preventDefault();
        accept();
      } else if (changing && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) {
        index = Math.min(
          teams.length - 1,
          Math.max(0, index + ({ ArrowUp: -4, ArrowDown: 4, ArrowLeft: -1, ArrowRight: 1 }[e.key] ?? 0)),
        );
        h.render();
      }
    },
    dispose() {
      disposed = true;
      picker?.dispose();
      layer?.dispose();
      riders.dispose();
    },
    paint(u) {
      const now = performance.now();
      const vs = selected.name;
      const change = () => {
        index = teams.indexOf(selected);
        pending = difficulty;
        changing = true;
        h.render();
      };
      const level = u.string("teams", modes[difficulty]!);
      const bp = h.view.account.state.battlePoints ?? 0;
      const title = d.courses.find((c) => c.id === course.id)!.title;
      const chat = (r: Rect) => {
        const lv = Math.min(d.thresholds.length, d.thresholds.filter((x) => bp >= x).length + 1);
        const lines = [
          selected.title + "  " + level,
          "战斗等级 " + lv + "    战斗积分 " + bp,
          "赛道  " + title + "  " + course.laps + "圈",
          u.string("ready", "emphasizeStart"),
        ];
        u.c.drawRich(lines.join("|"), offset(r, 9, 225, r.width - 12, 114), {
          align: "left",
          verticalAlign: "top",
          size: 14,
          color: "white",
        });
      };
      const rider = (i: number, r: Rect) => {
        const person = members[i];
        if (!person) return;
        const color = i < 4 ? "blue" : "red";
        u.image("ridercard_" + color + "_2", r);
        riders.paint(person.playerId, u.ctx, offset(r, -5, 0, 250, 308), now);
        u.image("ridercard_" + color + "_Cover", r);
        const template = u.root("rider");
        for (const name of [
          "riderNameLabel",
          i === 0 ? "bossTag_me" : "ready",
          ...(i === 0 ? ["myRiderTag"] : []),
        ]) {
          u.draw(
            "rider",
            { visible: () => true, label: () => person.name },
            r,
            named(template, name),
            "rider" + i,
          );
        }
      };
      u.draw("ready", {
        visible: (_n, k) => {
          if (k === "readyButtonCont_itemPreset" || k === "start" || k === "트랙카드Cont") return true;
          if (k === "ready" || k === "itemPreset" || k === "readyButtonCont") return false;
        },
        label: (node, k) => {
          if (k === "roomName") return "挑战赛";
          if (k === "gameInfo") return level;
          if (k === "gameType" && !attr(node, "text")) return "组队道具赛";
          if (k === "sessionStateStr") return u.string("ready", "ssWaiting") || "等待中";
        },
        draw: (_n, k, r) => {
          if (/^rider\d$/.test(k)) {
            rider(Number(k.slice(-1)), r);
            return true;
          }
          if (k === "chat") {
            chat(r);
            return true;
          }
          if (k === "트랙카드") {
            const box = offset(r, 0, 24, 338, 197);
            if (card) u.c.drawImage(card.image, box);
            u.tooltip(box, title);
            u.c.addButton("track", box, u.string("ready", "selectTrack"), () => void pick(), h.busy);
            return true;
          }
        },
        image: (_n, k) => {
          if (k === "vsImage") return u.c.texture(vs + "Vs@zz");
          if (k === "campaignCard") return u.c.texture("itemPreset_" + vs + "@zz") ?? u.c.texture(vs + "@zz");
        },
        button: (_n, k) => {
          if (k === "goBackButton") return btn("退出", h.close, h.busy);
          if (k === "배틀팀" || k === "vsImage") return btn("选择战队", change, h.busy);
          if (k === "카트") return btn("车库", h.garage, h.busy);
          if (k === "start")
            return btn(
              "开始挑战",
              () => h.battle({ track: course.id, team: selected.id, difficulty }),
              h.busy || !isOpen(selected, h.now()),
            );
        },
      });
      if (!changing) {
        if (!picking && !h.busy) u.queue();
        return;
      }
      u.modal();
      u.draw("teams", {
        visible: (_n, k) => (k === "selected" ? false : undefined),
        draw: (node, k, r) => {
          if (k === "thumbList") {
            teams.forEach((t, i) => {
              const key = "opponent" + i,
                state = u.c.state(key, false, i === index);
              const area = offset(r, (i % 4) * 234, Math.floor(i / 4) * 66, 226, 58);
              u.image("btn_teamselect_" + (1 + state), area);
              const token =
                u.c.texture(t.name + "Thumb" + (1 + state) + "@zz") ?? u.c.texture(t.name + "Thumb1@zz");
              if (token) u.c.drawImage(token, offset(area, 4, 4, 64, 50));
              u.c.drawRich(t.title, offset(area, 70, 0, 150), {
                size: 16,
                color: "white",
                align: "center",
                verticalAlign: "center",
              });
              if (index === i) u.image("btn_teamselect_selected", offset(area, -5, -5, 236, 68));
              u.c.addButton(key, area, t.title, () => {
                h.play();
                index = i;
                h.render();
              });
            });
            return true;
          }
          if (k === "campain") {
            const text = attr(node, "text")!.slice(4, -1);
            u.label(node, u.string("teams", text), { ...r, width: 360 });
            return true;
          }
        },
        label: (_n, k) => (/^level\d$/.test(k) ? null : undefined),
        after: (n, k, r) => {
          if (/^level\d$/.test(k)) {
            const i = Number(k.slice(-1));
            if (i === pending) u.image("selected", offset(r, -4, -4, 312, 150));
            const [x, y] = attr(n, "stringPos")!.split(" ").map(Number);
            u.label(n, u.string("teams", modes[i] + "_desc"), offset(r, x!, y!, r.width - 10, 20));
          }
        },
        button: (_n, k) => {
          if (/^level\d$/.test(k)) {
            const i = Number(k.slice(-1));
            return btn(
              u.string("teams", modes[i]!),
              () => {
                pending = i;
                h.render();
              },
              false,
              pending === i,
            );
          }
          if (k === "ok") return btn("选择", accept, h.busy);
          if (k === "cancel") return btn("取消", leave);
        },
      });
    },
  };
};
