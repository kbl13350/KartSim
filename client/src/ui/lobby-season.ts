import type { BrowserAccountSession } from "../account/browser-session";
import { tr } from "../i18n/locale";
import { SeasonApi, isOpen, type SeasonView } from "../season/api";
import { btn, Original } from "../season/original";
import type { BmlLibrary } from "./bml-kit";
import type { LobbyBanner } from "./lobby-promos";
import { decodeMenuArt } from "./main-menu-view";
import { lobbyAnnouncement, lobbyIllustrations } from "./season-art";

export interface LobbySeasonOptions {
  session?: BrowserAccountSession;
  library: BmlLibrary;
  bannerNames?: string[];
  scheduled?: readonly LobbyBanner[];
}

export interface LobbyStatus {
  claimable: Set<string>;
  onlineHint?: string;
  returnEvent?: "promise" | "wish" | "wishReady";
}

export function lobbyStatus(data: SeasonView, now: number): LobbyStatus {
  const { account, catalog } = data;
  const s = account.state;
  const claimable = new Set<string>();
  const status: LobbyStatus = { claimable };
  if (isOpen(catalog.attend, now) && s.lastVisit < account.day) claimable.add("attendance");
  const event = catalog.online.find(t => isOpen(t, now));
  if (event) {
    const remaining = Math.max(0, event.minutes - Math.floor((s.online[event.id] ?? 0) / 60000));
    const claimed = s.onlineClaims[event.id];
    if (!claimed && !remaining) claimable.add("online");
    const hint = claimed ? tr("已领取") : remaining ? tr("还需在线 {0} 分钟", { "0": String(remaining) }) : tr("可领取");
    status.onlineHint = `${event.title} · ${hint}`;
  }
  if (isOpen(catalog.pass, now) && catalog.pass.tracks.some(track => {
    if (track.kind === "premium" && !s.premium || track.kind === "special" && !s.special) return false;
    const points = track.kind === "special" ? s.specialPoints : s.passPoints;
    return track.stages.some(stage => stage.points <= points && !s.claimed[`pass.${track.kind}.${stage.level}`]);
  })) claimable.add("pass");
  if (s.returnAt && s.wishes.cards?.length) {
    status.returnEvent = s.wishes.cards.some(card => card.complete && !card.stock) ? "wishReady" : "wish";
    if (status.returnEvent === "wishReady") claimable.add("return");
  } else if (catalog.promises.some(t => isOpen(t, now) && (s.promiseTarget === t.target ||
    (t.target === "return" ? !!s.returnAt : isOpen(t, account.createdAt))))) {
    status.returnEvent = "promise";
  }
  return status;
}

interface Host extends LobbySeasonOptions {
  root: HTMLElement;
  stage: HTMLElement;
  visible(): boolean;
  onActivate?(): void;
  onStatus(status: LobbyStatus): void;
  setBanners(banners: readonly LobbyBanner[]): void;
}

/** Keep the live activity data independent of the lobby and its shop overlay. */
export class LobbySeason {
  private disposed = false;
  private schedule: string;
  private announcement?: Original;
  private announcing = false;
  private shown = "";
  private timer: number;
  private refreshing = false;
  private lastRefresh = -Infinity;
  private data?: SeasonView;
  private observed = 0;

  constructor(private readonly o: Host) {
    this.schedule = (o.bannerNames ?? []).join("|");
    this.timer = window.setInterval(() => this.tick(), 1000);
    this.tick();
  }

  private get now() {
    return this.data ? this.data.account.now + performance.now() - this.observed : this.o.session?.serverNow() ?? Date.now();
  }

  get busy() {
    return this.announcing || !!this.announcement;
  }

  dismiss() {
    this.closeAnnouncement();
  }

  dispose() {
    this.disposed = true;
    window.clearInterval(this.timer);
    this.dismiss();
  }

  async refresh() {
    if (!this.o.session || this.disposed || this.refreshing || performance.now() - this.lastRefresh < 1500) return;
    this.refreshing = true;
    this.lastRefresh = performance.now();
    try {
      const next = await new SeasonApi(this.o.session).read();
      if (!this.disposed) {
        this.data = next;
        this.observed = performance.now();
        this.o.onStatus(lobbyStatus(next, this.now));
        this.tick();
      }
    } catch {
      // The event dialogs can retry separately. The lobby remains usable offline.
    } finally {
      this.refreshing = false;
    }
  }

  private tick() {
    if (this.disposed || !this.o.visible() || !this.o.root.clientWidth) return;
    if (performance.now() - this.lastRefresh >= 60000) void this.refresh();
    const now = this.now;
    const names = lobbyIllustrations(now);
    const key = names.join("|");
    if (this.schedule !== key) {
      this.schedule = key;
      void Promise.all(names.map(async name => {
        const art = this.o.library.canonicalCandidates(`zeta_/cn/promote/${name}.png`)[0];
        return art && decodeMenuArt(art);
      })).then(images => {
        if (this.disposed || this.schedule !== key) return;
        const banners = images.filter((image): image is LobbyBanner => !!image);
        this.o.setBanners(banners);
      }).catch(error => console.warn("宣传图加载失败", error));
    }
    const announcement = lobbyAnnouncement(now);
    if (!announcement) {
      this.closeAnnouncement();
      return;
    }
    const account = this.o.session?.summary();
    if (!this.o.stage || !account?.onboarded || this.announcement || this.announcing) return;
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

  hasIntro(index: number, count: number) {
    const names = this.schedule.split("|");
    return !!this.o.session && count === names.length && names[index] === "판다 테마 업데이트 프로모션" &&
      !!lobbyAnnouncement(this.now);
  }

  async replayPromotion() {
    const root = this.o.stage;
    const announcement = lobbyAnnouncement(this.now);
    const account = this.o.session?.summary();
    if (!root || !announcement || !account || this.announcing || this.announcement) return;
    this.announcing = true;
    try {
      const { playSeasonIntro } = await import("./season-intro");
      if (this.disposed || !this.o.visible() || !this.o.root.clientWidth) return;
      await playSeasonIntro(this.o.library, root, true);
      if (
        this.disposed ||
        !this.o.visible() ||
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
        windows: { event: "stage_/mainMenu/eventPopup@zz" },
        folders: ["stage_/mainMenu", "zeta_/cn/promote"],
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
        !this.o.visible() ||
        !this.o.root.clientWidth ||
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
}
