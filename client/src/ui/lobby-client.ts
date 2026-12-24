import { attr, btn, named, nodeName, offset, inside, Original, STAGE, type Rect } from "../season/original";
import { batteryTip } from "../shop/batteries";
import { withAttributes } from "./bml-kit";
import { SeasonApi, isOpen, type SeasonView } from "../season/api";
import { gameLocale, tr } from "../i18n/locale";
import { popupLayer, trapPopupKeys } from "./game-popups";
import {
  type LobbyAccountInfo,
  type LobbyHomeOptions,
  type LobbyEvent,
  type LobbyBanner,
  type LobbyPromos,
  type QuickEntry,
} from "./lobby-home-view";
import { openLobbyLink } from "./lobby-promos";
import { lobbyAnnouncement, lobbyIllustrations } from "./season-art";
import { coverCrop, decodeMenuArt } from "./main-menu-view";

const main = "stage_/mainMenu",
  zeta = "zeta_/cn/stage/mainMenu",
  menu = "gui_/window/menu",
  pass = "zeta_/cn/content/kartPass",
  fav = "dialog/favoriteChannel";
const baseWindows = {
  home: main + "/mq_window@zz",
  menu: menu + "/menu@cn",
  event: "gui_/windowTemplate/menuImageButton",
  dot: main + "/mqPromoteBtn",
  favorite: fav + "/favoriteChannelOption@zz",
  slot: fav + "/favoriteChannelSlot@zz",
  radio: fav + "/favoriteChannelButtonTemplate@zz",
  shop: "stage_/mqShop/stage_window@zz",
};
const sections = new Set([
  "favoriteChannelCon",
  "eventmenu_pop",
  "timeAttackCompetitive",
  "promotionCon",
  "promotionRadioBg",
  "kartPassInfo",
]);
// The menu template reserves 84 pixels for an outlined caption. The hover
// label and accessible button name always keep the full localized name.
const shortEventNames: Record<string, [string, string]> = {
  online: ["Playtime", "접속 보상"],
  jackpot: ["Jackpot", "럭키팡"],
  bingo: ["BINGO", "BINGO"],
  gacha: ["Items", "추천 아이템"],
  mix: ["Mix", "합성"],
  pixel: ["Catch", "블록캐치"],
  duel: ["Duel", "트랙 대결"],
  treasureHunt: ["Treasure", "보물찾기"],
  exchange: ["Trade", "교환소"],
  attendance: ["Check-in", "출석체크"],
};
const favoriteKey = "kartsim.favoriteChannel";
type Connection = NonNullable<LobbyHomeOptions["client"]>;
type ClientOptions = LobbyHomeOptions & Connection & { root: HTMLElement; quick: readonly QuickEntry[] };
type Choice = { channel: string; series: string; options: number[] };
type Settings = { items: Choice[]; labels: string[][] };
const groups = ["difficulty", "mode", "speed", "team"];

// Both the slot selections and their button art come from favoriteChannel.xml.
async function favorites({ library }: Connection): Promise<Settings> {
  const file = library.canonicalCandidates("zeta_/cn/content/favoriteChannel.xml")[0] as
    { text?: () => Promise<string> } | undefined;
  const xml = new DOMParser().parseFromString((await file?.text?.()) ?? "", "application/xml");
  const labels = ["Difficulty", "Mode", "Speed", "Team"].map((k) =>
    [...xml.querySelectorAll(k + " comboItem")].map((n) => n.getAttribute("name")!),
  );
  const items = [...xml.querySelectorAll("Channel")].map((n) => ({
    channel: n.getAttribute("channelCatName")!,
    series: n.getAttribute("buttonImageName")!,
    options: groups.map((k) => Number(n.getAttribute(k))),
  }));
  return { items, labels };
}
function savedChoices(d: Settings, initial: readonly QuickEntry[]) {
  let ids = initial
    .map((q) => q.channel)
    .filter((_, i) => !initial[i]!.gameplay || initial[i]!.gameplay === "item");
  try {
    const v: unknown = JSON.parse(localStorage.getItem(favoriteKey) ?? "null");
    if (Array.isArray(v) && v.length === 2) ids = v;
  } catch {}
  return Array.from(new Set([...ids, ...d.items.map((i) => i.channel)]))
    .flatMap((id) => d.items.find((i) => i.channel === id) ?? [])
    .slice(0, 2);
}
function normalChannel(k: string) {
  return k.replace("itemNewItem", "item").replace(/Newbie$/, "Combine");
}
function releaseButton(
  u: Original,
  series: string,
  key: string,
  r: Rect,
  label: string,
  action: () => void,
  folder?: string,
) {
  const draw = () => {
    const sprite = u.c.seriesSprite(series, u.c.state(key)) ?? u.c.seriesSprite(series, 0);
    if (!sprite) return;
    const rect = { ...r, width: Math.min(sprite.width, r.width), height: sprite.height };
    u.c.drawImage(sprite, rect);
    u.c.addButton(key, rect, tr(label), () => {
      u.options.play?.();
      action();
    });
  };
  if (folder) u.c.inFolder(folder, draw);
  else draw();
}
export class ClientHome {
  private ui?: Original;
  private data?: SeasonView;
  private observed = 0;
  private account: Partial<LobbyAccountInfo> = {};
  private glove?: HTMLImageElement;
  private gloveURL?: string;
  private disposed = false;
  private inShop = false;
  private settings?: Choice[];
  private releaseKeys?: () => void;
  private selected: Choice[] = [];
  private source?: Settings;
  private activeBanner = 0;
  private configured?: LobbyPromos;
  private scheduled: readonly LobbyBanner[];
  private schedule = "";
  private announcement?: Original;
  private announcing = false;
  private shown = "";
  private banners: readonly LobbyBanner[];
  private interval = 5000;
  private timer?: number;
  private lastRefresh = 0;
  private refreshing = false;
  private wheelRow = 0;
  private eventsRect?: Rect;
  private lastBanner = 0;

  constructor(private o: ClientOptions) {
    this.account = { riderName: o.riderName, level: o.level, experience: o.experience };
    this.banners = this.scheduled = o.banners;
    this.schedule = (o.bannerNames ?? []).join("|");
  }
  async loadShopBar() {
    this.inShop = true;
    const { root, library, session } = this.o;
    void this.refresh();
    const u = await Original.load({
      root,
      library,
      session,
      title: "车手信息",
      embedded: true,
      windows: { menu: baseWindows.menu, shop: baseWindows.shop },
      folders: [menu, "stage_/mqShop"],
      cancel: () => {},
      paint: (view) => this.drawTop(view),
    });
    if (this.disposed) return u.dispose();
    this.ui = u;
    u.render();
  }
  async load() {
    const o = this.o;
    void this.refresh();
    const settings = await favorites(o);
    if (this.disposed) return;
    this.source = settings;
    this.selected = savedChoices(settings, o.quick);
    const u = await Original.load({
      root: o.root,
      session: o.session,
      library: o.library,
      embedded: true,
      title: "游戏大厅",
      windows: baseWindows,
      folders: [main, zeta, "dialog2_/timeAttackCompetitive", menu, "stage_/mqShop", fav],
      play: o.onActivate,
      cancel: () => this.dismiss(),
      wheel: (step, pt) => {
        if (this.settings) return;
        if (inside(this.eventsRect ?? { x: 0, y: 0, width: 0, height: 0 }, pt)) {
          this.wheelRow += step;
          this.ui?.queue();
        }
      },
      paint: (ui) => this.paint(ui),
    });
    if (this.disposed) {
      u.dispose();
      return;
    }
    this.ui = u;
    u.render();
    this.syncArt();
    this.timer = window.setInterval(() => {
      if (o.root.hidden || !o.root.clientWidth || this.disposed || this.inShop) return;
      const now = performance.now();
      this.syncArt();
      if (now - this.lastBanner >= this.interval && !this.settings && !this.announcement) {
        this.lastBanner = now;
        this.showBanner(this.activeBanner + 1);
      }
      if (now - this.lastRefresh > 60000) void this.refresh();
    }, 1000);
  }
  async refresh() {
    if (!this.o.session || this.refreshing) return;
    this.refreshing = true;
    this.lastRefresh = performance.now();
    try {
      const next = await new SeasonApi(this.o.session).read();
      if (!this.disposed) {
        this.data = next;
        this.observed = performance.now();
        this.syncArt();
        this.ui?.queue();
      }
    } catch {
      /* Activity windows retry against the account service when opened. */
    } finally {
      this.refreshing = false;
    }
  }
  setAccount(v: LobbyAccountInfo) {
    this.account = v;
    if (v.glove) this.setGlove(v.glove.image);
    if (performance.now() - this.lastRefresh > 1500) void this.refresh();
    this.ui?.queue();
  }
  setGlove(url?: string) {
    if (!url || url === this.gloveURL) return;
    this.gloveURL = url;
    const image = new Image();
    image.onload = () => {
      if (!this.disposed && url === this.gloveURL) {
        this.glove = image;
        this.ui?.queue();
      }
    };
    image.src = url;
  }
  setShop(visible: boolean) {
    this.inShop = visible;
    this.eventsRect = undefined;
    if (visible) this.dismiss();
    else this.syncArt();
    this.ui?.render();
  }
  private syncArt() {
    if (
      !this.ui ||
      this.disposed ||
      this.inShop ||
      !this.o.root.clientWidth ||
      (this.o.session && !this.data)
    )
      return;
    const now = this.now;
    const names = lobbyIllustrations(now),
      key = names.join("|");
    if (this.schedule !== key && !this.configured?.banners.length) {
      this.schedule = key;
      const load = async (name: string) => {
        const art = this.o.library.canonicalCandidates(`zeta_/cn/promote/${name}.png`)[0];
        return art && decodeMenuArt(art);
      };
      void Promise.all(names.map(load))
        .then((images) => {
          if (this.disposed || this.schedule !== key) return;
          this.scheduled = images.filter((i): i is LobbyBanner => !!i);
          this.updateBanners();
        })
        .catch((error) => {
          if (!this.disposed) console.warn("宣传图加载失败", error);
        });
    }
    const announcement = lobbyAnnouncement(now);
    if (!announcement) {
      this.closeAnnouncement();
      return;
    }
    const account = this.o.session?.summary();
    if (!this.o.stage || !account?.onboarded || this.settings || this.announcement || this.announcing) return;
    const seen = `kartsim.promotion.${announcement.from}.${account.account.username}`;
    if (this.shown === seen) return;
    try {
      if (localStorage.getItem(seen)) {
        this.shown = seen;
        return;
      }
    } catch {
      /* A private browser can still acknowledge the announcement. */
    }
    if (this.o.root.ownerDocument.querySelector('[data-ui-layer="popup"]')) return;
    void this.showAnnouncement(announcement.name, seen, this.o.stage);
  }
  private async replayPromotion() {
    const root = this.o.stage;
    const announcement = lobbyAnnouncement(this.now);
    const account = this.o.session?.summary();
    if (!root || !announcement || !account || this.announcing || this.announcement) return;
    this.announcing = true;
    try {
      const { playSeasonIntro } = await import("./season-intro");
      if (this.disposed || this.inShop || !this.o.root.clientWidth) return;
      await playSeasonIntro(this.o.library, root, true);
      if (
        this.disposed ||
        this.inShop ||
        !this.o.root.clientWidth ||
        root.ownerDocument.querySelector('[data-ui-layer="popup"]')
      )
        return;
      const seen = `kartsim.promotion.${announcement.from}.${account.account.username}`;
      await this.showAnnouncement(announcement.name, seen, root);
    } catch (error) {
      console.warn("熊猫主题片头播放失败", error);
    } finally {
      this.announcing = false;
    }
  }
  private async showAnnouncement(texture: string, seen: string, root: HTMLElement) {
    this.announcing = true;
    const close = () => {
      this.shown = seen;
      try {
        localStorage.setItem(seen, "1");
      } catch {
        /* See syncArt. */
      }
      this.closeAnnouncement();
    };
    try {
      const popup = await Original.load({
        root,
        session: this.o.session,
        library: this.o.library,
        title: "活动公告",
        windows: { event: main + "/eventPopup@zz" },
        folders: [main, "zeta_/cn/promote"],
        cancel: close,
        play: this.o.onActivate,
        key: (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            close();
          }
        },
        paint: (ui) => {
          ui.draw("event", {
            draw: (node, key, r) => {
              if (key !== "eventMain") return;
              // leftTopTex reserves the frame's original margin. The content
              // has no size in the template until the scheduled image is set.
              const art = ui.c.texture(texture);
              if (art) ui.ctx.drawImage(art, r.x, r.y);
              return true;
            },
            button: (_node, key) => (key === "okButton" ? btn("确定", close) : undefined),
          });
        },
      });
      if (
        this.disposed ||
        this.inShop ||
        !this.o.root.clientWidth ||
        this.settings ||
        lobbyAnnouncement(this.now)?.name !== texture
      ) {
        popup.dispose();
        return;
      }
      this.announcement = popup;
      popup.render();
    } catch (error) {
      this.shown = seen;
      this.closeAnnouncement();
      console.warn("活动公告载入失败", error);
    } finally {
      this.announcing = false;
    }
  }
  private closeAnnouncement() {
    this.announcement?.dispose();
    this.announcement = undefined;
  }
  setPromos(p: LobbyPromos) {
    this.configured = p;
    this.interval = p.intervalMs;
    this.updateBanners();
  }
  private updateBanners() {
    const p = this.configured;
    const banners = [...(p?.banners.length ? p.banners : this.scheduled)];
    for (const [i, b] of (p?.boards ?? []).entries()) {
      const art = b.image ?? (b.title || b.link ? (this.scheduled[i] ?? this.scheduled[0]) : undefined);
      if (art) banners.push({ ...art, title: b.title, link: b.link });
    }
    this.banners = banners;
    this.activeBanner = 0;
    this.lastBanner = performance.now();
    this.ui?.queue();
  }
  showBanner(index: number) {
    if (!this.banners.length) return;
    this.activeBanner = (this.banners.length + index) % this.banners.length;
    this.lastBanner = performance.now();
    this.ui?.queue();
  }
  dismiss() {
    this.closeAnnouncement();
    this.settings = undefined;
    this.releaseKeys?.();
    this.releaseKeys = undefined;
    this.ui?.queue();
  }
  dispose() {
    this.disposed = true;
    clearInterval(this.timer);
    this.dismiss();
    this.ui?.dispose();
    this.ui = undefined;
  }
  private edit(u: Original) {
    this.settings = this.selected.slice();
    this.releaseKeys = trapPopupKeys(u.c.element, { cancel: () => this.dismiss() });
    u.c.focus();
    u.render();
  }
  private drawSettings(u: Original) {
    const options = this.settings!,
      source = this.source!;
    u.modal();
    u.draw("favorite", {
      button: (_n, k) => {
        if (k === "cancelButton") return btn("取消", () => this.dismiss());
        if (k === "okButton")
          return btn("确定", () => {
            this.selected = options.slice();
            try {
              localStorage.setItem(favoriteKey, JSON.stringify(this.selected.map((i) => i.channel)));
            } catch {}
            this.dismiss();
          });
      },
      draw: (_n, k, r) => {
        if (k !== "slotList") return;
        for (const [i, selected] of options.entries()) {
          u.draw(
            "slot",
            {
              label: (_e, key) =>
                key === "slot"
                  ? (u.string("favorite", "favoriteChannelSlotCaption") || "快速开始") + " " + (i + 1)
                  : undefined,
              draw: (_n, group, box) => {
                const col = groups.findIndex((g) => group === g + "List");
                if (col < 0) return;
                for (const [j, label] of source.labels[col]!.entries()) {
                  const matches = source.items.filter((v) => v.options[col] === j);
                  const score = (v: Choice) =>
                    v.options.reduce((s, o, c) => s + (o === selected.options[c] ? 1 : 0), 0);
                  const next = matches.sort((a, b) => score(b) - score(a))[0];
                  const key = "fav" + i + "." + col + "." + j,
                    checked = selected.options[col] === j;
                  const radio = u.root("radio");
                  const at = u.c.layout(radio, offset(box, 0, j * 26));
                  const sprite = u.c.texture(
                    "btn_radio_" + (next ? (u.c.state(key) ? 3 : 1) + Number(checked) : 5),
                  );
                  if (sprite) u.c.drawImage(sprite, offset(at, 0, 5, 16, 16));
                  const prefix = checked ? "checked" : "unchecked";
                  u.label(
                    withAttributes(radio, {
                      textColor: attr(radio, prefix + "TextColor"),
                      textRender: attr(radio, prefix + "TextRender"),
                      textAlign: "vcenter",
                    }),
                    tr(label),
                    offset(at, 22, 0),
                  );
                  if (next)
                    u.c.addButton(key, at, tr(label) + " " + (i + 1), () => {
                      this.o.onActivate?.();
                      options[i] = next;
                      u.render();
                    });
                }
                return true;
              },
            },
            offset(r, -(424 - r.width) / 2, i * 99),
            undefined,
            "fav" + i,
          );
        }
        return true;
      },
    });
  }
  private event(id: string) {
    this.o.onEvent?.(id);
  }
  private eventGrid(u: Original, r: Rect, n: import("./bml-kit").Node) {
    const entries = this.o.events ?? [];
    const limit = Number(attr(n, "maxLine")) || 3,
      columns = Number(attr(n, "alignSize")) || 3;
    const [mx, my] = (attr(n, "alignMargin") ?? "6 6").split(" ").map(Number);
    const template = u.root("event"),
      size = u.c.layout(template, r);
    const stepX = size.width + (mx ?? 0),
      stepY = size.height + (my ?? 0);
    const max = Math.max(0, Math.ceil(entries.length / columns) - limit);
    this.wheelRow = Math.max(0, Math.min(max, this.wheelRow));
    this.eventsRect = offset(r, 0, 0, columns * stepX, limit * stepY);
    for (const [i, item] of entries
      .slice(columns * this.wheelRow, columns * (this.wheelRow + limit))
      .entries()) {
      const box = offset(r, (i % columns) * stepX, Math.floor(i / columns) * stepY);
      const id = "event." + item.id;
      const locale = gameLocale();
      const title = tr(item.label);
      const caption =
        locale === "zh-CN" ? title : (shortEventNames[item.id]?.[locale === "en" ? 0 : 1] ?? title);
      if (caption !== title) u.tooltip({ ...box, width: size.width, height: size.height }, title);
      u.draw(
        "event",
        {
          visible: (_n, k) => (k === "btnAlert" ? this.alert(item) : undefined),
          image: (_n, k) =>
            k === "eventButton"
              ? (item.states[u.c.state(id + ".eventButton")] ?? item.states[0])?.image
              : undefined,
          button: (_n, k) => (k === "eventButton" ? btn(item.label, () => this.event(item.id)) : undefined),
          draw: (node, k) => {
            if (k !== "buttonText") return;
            u.label(
              withAttributes(node, { textAlign: "center" }),
              caption,
              offset(box, 0, size.height / 2 + 29 - 10, size.width, 20),
            );
            return true;
          },
        },
        box,
        undefined,
        id,
      );
    }
    if (max)
      u.scroll(offset(r, r.width + 1, 0, 5, limit * stepY - 6), this.wheelRow, max, limit, (n) => {
        this.wheelRow = n;
        u.render();
      });
  }
  private alert(item: LobbyEvent) {
    const a = this.data?.account;
    return (
      !!a &&
      ((item.id === "attendance" &&
        isOpen(this.data!.catalog.attend, this.now) &&
        a.state.lastVisit < a.day) ||
        (item.id === "online" && this.canClaimOnline()))
    );
  }
  private get now() {
    return this.data ? this.data.account.now + performance.now() - this.observed : Date.now();
  }
  private get online() {
    return this.data?.catalog.online.find((t) => isOpen(t, this.now));
  }
  private canClaimOnline() {
    const event = this.online,
      s = this.data?.account.state;
    return !!(event && s && !s.onlineClaims[event.id] && (s.online[event.id] ?? 0) >= event.minutes * 60000);
  }
  private drawTop(u: Original) {
    const o = this.o,
      me = this.account,
      money = me.wallet ?? o.wallet;
    const level = me.level ?? 1,
      ex = me.experience,
      season = this.data,
      s = season?.account.state;
    const event = this.online,
      seconds = event ? (s?.online[event.id] ?? 0) / 1000 : 0;
    const time = event ? Math.min(1, seconds / (event.minutes * 60)) : 0;
    const reward = event && season?.catalog.rewards[event.stocks[0]!];
    const wishes = !!s?.returnAt && !!s.wishes.cards?.length;
    const canReturn =
      !!s &&
      !!season &&
      (wishes ||
        season.catalog.promises.some(
          (t) =>
            isOpen(t, this.now) &&
            (s.promiseTarget === t.target ||
              (t.target === "return" ? !!s.returnAt : isOpen(t, season.account.createdAt))),
        ));
    const series = !wishes
      ? "lobbybtn_dizniPromise_"
      : s?.wishes.cards?.some((t) => t.complete && !t.stock)
        ? "lobbybtn_dizniWish2_"
        : "lobbybtn_dizniWish1_";
    const rem = event ? Math.max(0, Math.ceil(event.minutes - seconds / 60)) : 0;
    const labels: Record<string, string> = {
      rid: me.riderName ?? "",
      lv: "Lv." + level,
      lucci: String(money?.lucci ?? 0),
      koin: String(money?.koin ?? 0),
      eventTitle: "累计在线活动",
      curStepIndex: "(" + Math.floor(seconds / 60) + "/" + (event?.minutes ?? 0) + ")",
      leftTime: rem + "分钟",
      rewardName: reward?.name ?? "",
      rewardPeriod: "",
    };
    const mm = u.root("menu");
    for (const child of mm.children)
      u.draw(
        "menu",
        {
          visible: (_n, k) => {
            if (k === "returnUserEventBtnCover" || k === "returnUserEventBtn") return canReturn;
            if (k === "addTimeNormalUI" || k === "addTimeInfoBtn") return !!event;
            if (k === "addTimeEventToolTip" || k === "curAddTimeInfoBox") return false;
            if (k === "notice_alert") return this.canClaimOnline();
            if (k === "groveBtn") return false;
          },
          label: (_n, k) => labels[k],
          draw: (_n, k, r) => {
            if (k === "grove") {
              if (this.glove) u.c.drawFitted(this.glove, r);
              return true;
            }
            if (k === "gage") {
              u.image("playtime_gage_일반", offset(r, 0, 0, Math.round(158 * time), 5));
              return true;
            }
            if (k === "returnUserEventBtn") {
              releaseButton(u, series + "@zz", "return", r, wishes ? "心愿" : "约定", () =>
                this.event("return"),
              );
              return true;
            }
            if (k === "myInfo" && ex) u.tooltip(r, "经验 " + ex.exp + " / " + (ex.nextLevelExp ?? "满级"));
            if (k === "addTimeInfoBtn" && event)
              u.tooltip(
                r,
                event.title + " |" + (this.canClaimOnline() ? "可领取" : "还需在线 " + rem + " 分钟"),
              );
          },
          button: (_n, k) => {
            if (k === "myInfo" || k === "myInfoButton")
              return o.onAccount ? btn("车手信息", o.onAccount) : undefined;
            if ((k === "addTimeNormalUI" || k === "addTimeInfoBtn") && o.onEvent)
              return btn("在线有礼", () => this.event("online"));
            if (k === "koinCharge") return btn("账户", () => o.onAccount?.(), !o.onAccount);
          },
        },
        { ...STAGE, height: 35 },
        child,
      );
    const battery = named(u.root("shop"), "gCoinBG");
    u.draw(
      "shop",
      {
        label: (_n, k) => (k === "curCash" ? String(money?.coupon ?? 0) : undefined),
        after: (_n, k, r) => {
          const info = o.session?.summary()?.batteries;
          if (k === "gCoinBG" && info) u.tooltip(r, batteryTip(info));
        },
        button: (_n, k) =>
          k === "shopGCoinCharge" ? btn("账户", () => o.onAccount?.(), !o.onAccount) : undefined,
      },
      offset(STAGE, STAGE.width - 665, 8),
      battery,
    );
  }
  private paint(u: Original) {
    if (this.inShop) return this.drawTop(u);
    const o = this.o,
      active = this.data && isOpen(this.data.catalog.pass, this.now),
      s = this.data?.account.state;
    const alert =
      active &&
      s &&
      this.data?.catalog.pass.tracks.some((t) => {
        const ok =
          t.kind === "normal" || (t.kind === "premium" && s.premium) || (t.kind === "special" && s.special);
        return (
          ok &&
          t.stages.some(
            (l) =>
              l.points <= (t.kind === "special" ? s.specialPoints : s.passPoints) &&
              !s.claimed["pass." + t.kind + "." + l.level],
          )
        );
      });
    const banner = this.banners[this.activeBanner];
    const names = this.schedule.split("|");
    const hasIntro =
      this.o.stage &&
      this.o.session &&
      !this.configured?.banners.length &&
      this.scheduled[this.activeBanner] === banner &&
      this.scheduled.length === names.length &&
      names[this.activeBanner] === "판다 테마 업데이트 프로모션" &&
      lobbyAnnouncement(this.now);
    for (const root of u.root("home").children) {
      const name = nodeName(root);
      if (name && !sections.has(name)) continue;
      u.draw(
        "home",
        {
          visible: (_n, k) => {
            if (k === "kartPassBtn0" || k === "notice_alert")
              return k === "notice_alert" ? !!alert : !!active;
            if (k === "kartPassBtn1") return false;
            if (k === "kartPassComingsoonBoard0") return !active;
          },
          label: (n, k) => {
            if (k === "favoriteChannelOption" && gameLocale() === "en") return "Quick Start";
            if (k === "kartPassLabel") return u.string("home", "kartPass") || "跑跑通行证";
            if (attr(n, "text") === "#sb(event)") return u.string("home", "event") || "活动";
          },
          button: (_n, k) => {
            if (k === "kartPassBtn0") return btn("跑跑通行证", () => this.event("pass"));
            if (k === "favoriteChannelOption") return btn("快速开始设置", () => this.edit(u));
            if (k === "timeAttackCompetitiveBtn") return btn("竞争排位赛", () => o.onCompetitive?.());
          },
          image: (_n, k) => {
            if (k !== "kartPassBtn0") return;
            let image: HTMLCanvasElement | undefined;
            u.c.inFolder(pass, () => {
              image =
                u.c.seriesSprite("kartPass_lobby_passBtnKart_", u.c.state("home." + k)) ??
                u.c.seriesSprite("kartPass_lobby_passBtnKart_", 0);
            });
            return image;
          },
          draw: (node, k, r) => {
            if (k === "이벤트메뉴") {
              this.eventGrid(u, r, node);
              return true;
            }
            if (k === "favoriteChannel") {
              let y = 0;
              for (const [i, item] of this.selected.entries()) {
                const channel = normalChannel(item.channel),
                  gameplay = channel.startsWith("item") ? "item" : "ordinary";
                const rect = offset(r, 0, y);
                const def = o.quick.find(
                  (q) => q.channel === channel && (q.gameplay ?? "ordinary") === gameplay,
                );
                const label = def?.title ?? channel;
                const entry: QuickEntry = def ?? {
                  id: item.channel,
                  kind: "multiplayer",
                  channel,
                  gameplay,
                  title: label,
                };
                releaseButton(
                  u,
                  item.series,
                  "channel" + i,
                  rect,
                  label,
                  () => o.onEntry(entry),
                  zeta + "/favoriteChannel",
                );
                y += 142;
              }
              return true;
            }
            if (k === "promotionNew" && banner) {
              const source = coverCrop(banner, r);
              u.ctx.drawImage(
                banner.image,
                source.x,
                source.y,
                source.width,
                source.height,
                r.x,
                r.y,
                r.width,
                r.height,
              );
              if (banner.title) u.tooltip(r, banner.title);
              if (banner.link)
                u.c.addButton("promo", r, banner.title ?? "宣传", () => openLobbyLink(banner.link));
              else if (hasIntro) u.c.addButton("season", r, "熊猫主题", () => void this.replayPromotion());
              return true;
            }
          },
          after: (_n, k, r) => {
            if (k === "promotionRadioBg" && this.banners.length > 1) {
              const b = u.root("dot"),
                size = u.c.layout(b, r).width;
              for (let i = 0; i < this.banners.length; i++) {
                const box = offset(r, (r.width - this.banners.length * size) / 2 + i * size, 4, size, size);
                u.image("lobby_promotion_select_" + (i === this.activeBanner ? 2 : 1), box);
                u.c.addButton("promo" + i, box, "宣传图 " + (i + 1), () => this.showBanner(i));
              }
            }
          },
        },
        STAGE,
        root,
      );
    }
    this.drawTop(u);
    if (this.settings) this.drawSettings(u);
  }
}
