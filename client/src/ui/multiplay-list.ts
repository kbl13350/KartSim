import { activeBrowserSession } from "../account/account-runtime";
import { tr } from "../i18n/locale";
import { Cw, X6 } from "../generated/library.js";
import { lobbyFolders, tierWindows } from "../multiplayer/tier-windows";
import { RotationWindow, rotationWindows, rotationFolders } from "../multiplayer/rotation-window";
import { specialMode } from "../multiplayer/rotation-rules";
import { isTier } from "../multiplayer/tier-rules";
import type { Gameplay, RoomSummary } from "../multiplayer/lobby-actions";
import { timeAttackTrackCatalogAll, itemTrackCatalog, type TrackLibrary } from "../resources/track-catalog";
import {
  Original,
  attr,
  btn,
  inside,
  named,
  nodeName,
  offset,
  STAGE,
  type Rect,
  type Node,
} from "../season/original";
import { mainMenuBackdrop } from "./main-menu-view";
import { blurredLobbyBackdrop, lobbyHomeBackdrop } from "./lobby-home-backdrop";
import {
  categoryForChannel,
  lobbyCategory,
  lobbyRoomJoinable,
  lobbyRoomModeLabel,
  LOBBY_TABS,
  type LobbyListRoom,
} from "./lobby-list-layout";
import { drawCategories, originalCategory, type Category } from "./multiplay-categories";
import { lobbyThemeIcons, type LobbyThemeIcons } from "./lobby-theme-icons";
import type { BmlLibrary } from "./bml-kit";

type Room = RoomSummary & LobbyListRoom & { channelName?: string };
interface Options {
  root: HTMLElement;
  library: BmlLibrary & TrackLibrary;
  lobbyChannel?: string;
  lobbyGameplay?: Gameplay | "city";
  onMode(channel: string, page: number, gameplay: Gameplay): void;
  onJoin(room: Room): void;
  onQuickJoin(): void;
  onCreate(): void;
  onGarage(): void;
  onCity(): void;
  onLobbyExit(): void;
  onActivate?(): void;
  tierSpecial?(k: string): void;
}
type Privacy = "open" | "locked" | "";
const choices = ["", "open", "locked"] as const;
const channels = new Set<Gameplay>(["ordinary", "item", "rpSpeed", "rpItem", "flagTeam"]);
const extras = LOBBY_TABS.find((t) => t.id === "etc")!.categories;

export function listFilters(channel: string, gameplay: Gameplay, privacy: Privacy): Record<string, string> {
  return { ...(channels.has(gameplay) ? { channelName: channel } : {}), ...(privacy ? { privacy } : {}) };
}
export function visibleRooms(rooms: readonly Room[], channel: string, gameplay: Gameplay, privacy: Privacy) {
  const q = listFilters(channel, gameplay, privacy);
  // Keep the visible rows and F5 in sync, including with older game nodes.
  return rooms.flatMap((r, i) => {
    if (r.gameplay && r.gameplay !== gameplay) return [];
    if (q.channelName && r.channelName && q.channelName !== r.channelName) return [];
    return privacy && !!r.locked !== (privacy === "locked") ? [] : [i];
  });
}
function categoryOf(channel: string, gameplay: Gameplay): Category {
  const entry = categoryForChannel(channel, gameplay);
  const id = entry && lobbyCategory(entry.id)?.tab.id;
  return id === "item" ? "아이템카테고리" : id === "speed" ? "스피드카테고리" : "기타카테고리";
}
export class ClientRoomList {
  private u!: Original;
  private titles = new Map<string, string>();
  private icons?: LobbyThemeIcons;
  private enabled = false;
  private requested = false;
  private readonly rotation = new RotationWindow((m) => this.opts.onMode(m.channel, 0, m.gameplay));
  private get rotating() {
    return this.selection === "RotationMode";
  }
  canQuickJoin() {
    return (
      !this.rotating ||
      (!this.rotation.info && this.rotation.open && this.rotation.current.gameplay === this.gameplay)
    );
  }
  openRotation() {
    this.selection = "RotationMode";
    this.tab = "기타카테고리";
    this.combo = undefined;
    this.rotation.list = false;
    void this.rotation.refresh(this.u, true);
    this.u.render();
  }
  private selection = "";
  private tab: Category = "스피드카테고리";
  private channel = "";
  private gameplay: Gameplay = "ordinary";
  private rooms: Room[] = [];
  private total = 0;
  private page = 0;
  private privacy: Privacy = "";
  private combo?: "privacy" | "more";
  private lastWheel = 0;
  private constructor(private opts: Options) {}
  get element() {
    return this.u.c.element;
  }
  static async load(opts: Options) {
    const h = new ClientRoomList(opts);
    h.u = await Original.load({
      library: opts.library,
      session: activeBrowserSession(),
      root: opts.root,
      embedded: true,
      title: tr("多人游戏大厅"),
      windows: { main: tierWindows.main, close: tierWindows.close, ...rotationWindows },
      folders: [...lobbyFolders, ...rotationFolders],
      cancel: () => h.cancel(),
      play: opts.onActivate,
      paint: (u) => h.paint(u),
      wheel: (step, p) => {
        if (!h.enabled || h.combo || !inside(h.right(), p) || Date.now() - h.lastWheel < 260) return;
        h.lastWheel = Date.now();
        h.turn(step);
      },
    });
    h.element.hidden = true;
    h.element.dataset.uiPage = "multiplayer-lobby";
    h.element.addEventListener("keydown", h.key);
    void h.catalog();
    return h;
  }
  private async catalog() {
    const lib = this.opts.library;
    const [tracks, blocks, items, icons] = await Promise.allSettled([
      timeAttackTrackCatalogAll(lib),
      Cw(lib),
      itemTrackCatalog(lib),
      lobbyThemeIcons(lib),
    ]);
    if (this.u.c.isDisposed) return;
    for (const r of [tracks, blocks, items])
      if (r.status === "fulfilled")
        for (const t of r.value) if (!this.titles.has(t.id)) this.titles.set(t.id, t.title);
    if (icons.status === "fulfilled") this.icons = icons.value;
    this.u.queue();
  }
  show() {
    if (this.element.hidden && this.rotating) void this.rotation.refresh(this.u);
    this.element.hidden = false;
    this.u.render();
  }
  hide() {
    this.element.hidden = true;
    this.combo = undefined;
  }
  dispose() {
    this.rotation.leave();
    this.element.removeEventListener("keydown", this.key);
    this.u.dispose();
  }
  setEnabled(value: boolean) {
    this.enabled = value;
    if (value && !this.requested) {
      this.requested = true;
      // Ready calls list() for a direct entry after open() resolves.
      if (!this.opts.lobbyChannel && this.opts.lobbyGameplay !== "city")
        queueMicrotask(() => {
          if (!this.u.c.isDisposed && this.enabled && !this.channel) this.choose("speedIndiCombine");
        });
    }
    this.u.render();
  }
  setInert(value: boolean) {
    this.element.inert = value;
    if (value) this.combo = undefined;
  }
  setRooms(channel: string, page: number, total: number, rooms: Room[], gameplay: Gameplay = "ordinary") {
    if (this.u.c.isDisposed) return;
    if (channel !== this.channel || gameplay !== this.gameplay) {
      if (channel === "RotationMode") {
        if (!this.rotating) {
          this.selection = channel;
          this.tab = "기타카테고리";
          this.rotation.current = specialMode(gameplay) ?? this.rotation.current;
          this.rotation.list = true;
          void this.rotation.refresh(this.u);
        }
      } else if (
        originalCategory(this.selection).channel !== channel ||
        originalCategory(this.selection).gameplay !== gameplay
      ) {
        this.selection = channels.has(gameplay) ? channel : gameplay;
        this.tab = categoryOf(channel, gameplay);
      }
      this.combo = undefined;
    }
    this.channel = channel;
    this.gameplay = gameplay;
    this.rooms = rooms;
    this.page = page;
    this.total = total;
    this.u.render();
  }
  listFilters(channel: string, gameplay: Gameplay) {
    return listFilters(channel, gameplay, this.privacy);
  }
  visibleRoomIndexes() {
    return visibleRooms(this.rooms, this.channel, this.gameplay, this.privacy);
  }
  private choose(key: string) {
    if (!this.enabled) return;
    if (key === "RotationMode") return this.openRotation();
    this.rotation.leave();
    const custom = extras.find((c) => c.id === key),
      { channel, gameplay } = custom ?? originalCategory(key);
    this.combo = undefined;
    if (!gameplay) {
      this.opts.tierSpecial?.(key);
      return;
    }
    if (gameplay === "city") {
      this.opts.onCity();
      return;
    }
    if (!isTier(gameplay)) this.selection = key;
    this.opts.onMode(channel, 0, gameplay);
    this.u.render();
  }
  private cancel() {
    if (this.rotation.info) return this.rotation.closeInfo(this.u);
    if (this.rotating && this.rotation.list) {
      this.rotation.list = false;
      this.u.render();
      return;
    }
    if (this.combo) {
      this.combo = undefined;
      this.u.render();
      return;
    }
    this.opts.onLobbyExit();
  }
  private key = (e: KeyboardEvent) => {
    if (this.element.hidden || this.element.inert || !this.enabled || e.defaultPrevented) return;
    if (e.key === "Escape") this.cancel();
    else if (e.key === "PageUp" || e.key === "ArrowLeft") this.turn(-1);
    else if (e.key === "PageDown" || e.key === "ArrowRight") this.turn(1);
    else return;
    e.stopPropagation();
    e.preventDefault();
  };
  private turn(step: number) {
    if (this.rotating && (this.rotation.info || !this.rotation.list)) return;
    const page = this.page + step;
    if (this.enabled && page >= 0 && page * 10 < this.total)
      this.opts.onMode(this.channel, page, this.gameplay);
  }
  private right() {
    return this.u.c.layout(named(this.u.root("main"), "rightMenu"), STAGE);
  }
  private track(r: Room) {
    if (r.randomTrackCode != null) return tr(X6(r.randomTrackCode)?.title ?? "随机赛道");
    return r.trackId ? (this.titles.get(r.trackId) ?? r.trackId) : tr("未选择赛道");
  }
  private paint(u: Original) {
    if (u.c.element.hidden) return;
    const src = lobbyHomeBackdrop() ?? mainMenuBackdrop();
    const bg = src && blurredLobbyBackdrop(src);
    if (bg) u.ctx.drawImage(bg, 0, 0, 1600, 834);
    const o = this.opts,
      locked = !this.enabled;
    const rotation = this.rotating ? this.rotation : undefined;
    const title = rotation
      ? rotation.current.name
      : channels.has(this.gameplay)
        ? originalCategory(this.selection).title
        : categoryForChannel(this.channel, this.gameplay)?.title;
    const right = drawCategories(
      u,
      this.tab,
      tr(title || "多人游戏"),
      this.selection,
      (k) => this.choose(k),
      (k) => {
        this.tab = k;
        this.combo = undefined;
        u.render();
      },
      () => this.cancel(),
      locked,
    );
    const menu = named(u.root("main"), "rightMenu");
    if (rotation && !rotation.list) rotation.paint(u, right, locked);
    const visible = this.visibleRoomIndexes();
    let room: Room | undefined;
    u.draw(
      "main",
      {
        visible: (n, k) => {
          if (k === "rightMenu") return true;
          if (menu.children.includes(n) && rotation) {
            if (k.endsWith("_rotationMode")) {
              if (k === "roomList_rotationMode") return !rotation.list;
              if (k === "modeInfo_rotationMode") return rotation.list;
              return true;
            }
            return rotation.list && (!k || ["listTopGeneral", "rooms"].includes(k));
          }
          if (menu.children.includes(n))
            return !k || ["listTopGeneral", "rooms", "quickJoin", "myItem", "createRoom"].includes(k);
          if (n.name === "ImageBoardButton") {
            const i = visible[Number(k.slice(4))];
            room = i === undefined ? undefined : this.rooms[i];
            return !!room;
          }
          if (k === "lock") return !!room?.locked;
          if (k === "campaignBg" || k === "battleTeam") return false;
          if (k === "roomLeft" || k === "roomRight") return this.total > 10;
        },
        button: (n, k) => {
          if (rotation && k.endsWith("_rotationMode")) {
            const blocked = locked || !rotation.open || rotation.current.gameplay !== this.gameplay;
            if (k === "roomList_rotationMode")
              return btn(
                "房间列表",
                () => {
                  rotation.list = true;
                  u.render();
                },
                blocked,
              );
            if (k === "modeInfo_rotationMode")
              return btn(
                "模式信息",
                () => {
                  rotation.list = false;
                  u.render();
                },
                locked,
              );
            if (k === "quickJoin_rotationMode") return btn("快速开始", () => o.onQuickJoin(), blocked);
            if (k === "myItem_rotationMode") return btn("我的道具", () => o.onGarage(), locked);
            if (k === "createRoom_rotationMode") return btn("创建房间", () => o.onCreate(), blocked);
          }
          if (k === "quickJoin") return btn("快速开始", () => o.onQuickJoin(), locked);
          if (k === "myItem") return btn("我的道具", () => o.onGarage(), locked);
          if (k === "createRoom") return btn("创建房间", () => o.onCreate(), locked);
          if (k === "roomLeft") return btn("上一页", () => this.turn(-1), locked || !this.page);
          if (k === "roomRight")
            return btn("下一页", () => this.turn(1), locked || (this.page + 1) * 10 >= this.total);
          if (n.name === "ImageBoardButton" && room) {
            const target = room;
            return btn(
              target.name || "加入房间",
              () => o.onJoin(target),
              locked || !lobbyRoomJoinable(target),
            );
          }
        },
        image: (_, k) =>
          k === "trackIcon" && room
            ? this.icons?.forTrack(room.trackId, room.randomTrackCode != null)
            : undefined,
        draw: (n, k, r) => {
          if (!room) return;
          if (k === "roomTitle" || k === "trackName" || k === "userCnt") {
            const text =
              k === "userCnt"
                ? room.count + "/" + room.capacity
                : k === "roomTitle"
                  ? (room.name ?? "")
                  : this.track(room);
            const width = k === "roomTitle" ? 334 : k === "trackName" ? 288 : 44;
            u.ctx.save();
            u.ctx.beginPath();
            u.ctx.rect(r.x, r.y, width, 28);
            u.ctx.clip();
            u.c.drawLabel(n, text, offset(r, 0, 0, width, 24));
            u.ctx.restore();
            return true;
          }
        },
        after: (n, k, r) => {
          if (n.name === "ImageBoardButton" && room && inside(r, u.pointer))
            u.tooltip(
              r,
              [room.name, lobbyRoomModeLabel(room), this.track(room), room.gaming ? tr("比赛中") : ""]
                .filter(Boolean)
                .join(" · "),
            );
        },
      },
      STAGE,
      menu,
    );
    if (rotation) rotation.popup(u);
    else this.filters(u, right, named(menu, "roomListType"));
  }
  private filters(u: Original, right: Rect, template: Node) {
    const entries = template.children[0]!.children;
    const privacy = entries.map((item, i) => ({
      key: nodeName(item),
      label: u.string("main", attr(item, "text")!.slice(4, -1)) || tr(["全部", "公开", "加密"][i]!),
      go: () => {
        this.privacy = choices[i]!;
        this.opts.onMode(this.channel, 0, this.gameplay);
      },
    }));
    const more = extras.map((c) => ({ key: c.id, label: tr(c.title), go: () => this.choose(c.id) }));
    const frame = attr(template, "frame")!,
      dropdown = attr(template, "listFrame")!;
    const box = u.c.layout(template, right);
    const titles = { privacy: privacy[choices.indexOf(this.privacy)]!.label, more: tr("其他玩法") };
    const boxes = { privacy: box, more: offset(right, 14, box.y - right.y, 162, box.height) };
    const style = { color: "black", align: "left" as const, size: 14, verticalAlign: "center" as const };
    for (const id of ["privacy", "more"] as const) {
      if (id === "more" && this.tab !== "기타카테고리") continue;
      const r = boxes[id],
        key = "filter." + id;
      u.c.drawFrame(frame, 0, r);
      u.c.drawRich(titles[id], offset(r, 7, 0, r.width - 32), style);
      const arrow = offset(r, r.width - 23, 3, 20, 20);
      u.c.drawFrame("ComboInnerDropDownButton", u.c.state(key), arrow);
      const icon = u.c.texture("dropDownButton");
      if (icon) u.ctx.drawImage(icon, 0, 0, 16, 16, arrow.x + 2, arrow.y + 2, 16, 16);
      u.c.addButton(
        key,
        r,
        id === "privacy" ? tr("房间筛选") : titles[id],
        () => {
          this.opts.onActivate?.();
          this.combo = id;
          u.render();
        },
        !this.enabled,
      );
    }
    if (!this.combo) return;
    const r = boxes[this.combo],
      items = this.combo === "privacy" ? privacy : more;
    const h = u.c.layout(entries[0]!, r).height;
    const list = offset(r, 0, r.height, r.width, h * items.length + 8);
    u.modal();
    u.c.addButton("dismiss", STAGE, tr("收起"), () => this.cancel());
    u.c.drawFrame(dropdown, 0, list);
    items.forEach(({ label, key, go }, i) => {
      const row = offset(list, 4, 4 + h * i, r.width - 8, h);
      u.c.drawFrame(attr(entries[0]!, "frame")!, u.c.state(key), row);
      u.c.drawRich(label, offset(row, 6, 0, row.width - 10), style);
      u.c.addButton(key, row, label, () => {
        this.combo = undefined;
        this.opts.onActivate?.();
        go();
        u.render();
      });
    });
  }
}
