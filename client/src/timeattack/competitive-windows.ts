import {
  Original,
  attr,
  btn,
  named,
  nodeName,
  offset,
  STAGE,
  type Rect,
  type Node,
  type Windows,
} from "../season/original";
import { beijing } from "../season/api";
import { preview } from "../season/trade";
import { withAttributes, formatSb } from "../ui/bml-kit";
import { loadStoryTrackCard, type StoryTrackCard, type StoryTrackCardLibrary } from "../ui/story-track-card";
import { findTrackChoice } from "../resources/track-duplicates";
import { shopRider, type ReadyShopController } from "./ready-shop";
import type { ReadyHomeController } from "./ready-home";
import type { ReadyTrack } from "./ready-flow";
import {
  ContestApi,
  contestError,
  type ContestView,
  type ContestRecord,
  type ContestBest,
  type ContestPosition,
  type ContestRider,
  type ContestPrize,
  type ContestSeason,
} from "./competitive-api";
import { confirmGame } from "../ui/game-popups";

const stage = "stage_/timeAttackCompetitiveReady";
const dialog = "dialog2_/timeAttackCompetitive";
export const contestFolders = [stage, dialog];
export const contestWindows: Windows = {
  ready: stage + "/mq_window@zz",
  track: stage + "/trackCard",
  week: stage + "/weekCard",
  ranks: dialog + "/competitiveRank@zz",
  rankRow: dialog + "/rankCard",
  rewards: dialog + "/competitiveRewardInfo@zz",
  rewardRow: dialog + "/rewardCard",
  my: dialog + "/competitiveMyRankInfo",
  history: dialog + "/competitivePastRecordInfo",
  pastRow: dialog + "/preRankCard",
  info: dialog + "/competitiveSeasonInfo",
  detail: dialog + "/competitiveWeekInfo",
  detailWeek: [dialog + "/weekCard", "competitiveMyRankInfo_stringBag"],
  detailTrack: [dialog + "/trackCard@cn", "competitiveWeekInfo_stringBag"],
  award: dialog + "/competitiveRankReward",
};

const grades = ["레전드", "마스터", "프로", "아마추어", "시니어", "주니어"];
const gradeNames = ["Legend", "Master", "Pro", "Amateur", "Senior", "Junior"];
const position = (p: ContestPosition) => (p.rank ? ((100 * p.rank) / p.total).toFixed(2) : "-");
const rankText = (p: ContestPosition, sep = " / ") =>
  p.rank ? `第${p.rank}名${sep}前${position(p)}%` : `第-名${sep}前-%`;
const group = (grade: number) => (grade < 0 ? -1 : Math.ceil(grade / 5));
const sub = (grade: number) => (grade > 0 ? String(((grade - 1) % 5) + 1) : "");
const medal = (grade: number) => (grades[group(grade)] ?? "미참여") + sub(grade);
const shortTime = (ms: number) =>
  [Math.floor(ms / 60000), Math.floor(ms / 1000) % 60, Math.floor(ms / 10) % 100]
    .map((v) => String(v).padStart(2, "0"))
    .join("'");
function level(u: Original, grade: number) {
  return u
    .string("ready", "competitiveGrade" + (gradeNames[group(grade)] ?? "None"))
    .replace("%d", sub(grade));
}
function badge(u: Original, key: string, grade: number, size: "M" | "L" | "popup" = "M", future = false) {
  const icon = medal(grade);
  if (key === "gradeIcon")
    return u.c.texture(
      (size === "M" ? "s_경쟁전_등급_" : size === "popup" ? "경쟁전_팝_" : "경쟁전_등급_") + icon,
    );
  if (key === "gradeTextIcon")
    return u.c.texture(
      "경쟁전_등급텍스트" + (size === "M" ? "M" : "L") + "_" + (future ? "진행예정" : icon) + "@zz",
    );
}
function dates(c: ContestSeason) {
  return [c.from, c.until - 1].map((t) => beijing(t).slice(0, 10).replaceAll("-", ".")).join(" ~ ");
}
const chapter = (c: ContestSeason) => `第${c.chapter}章 第${c.number}赛季`;
const datesTitle = (c: ContestSeason) => "[" + chapter(c) + "] " + dates(c);
const weekText = (n: number) => "第" + n + "周";

type WindowName = "ranks" | "rewards" | "my" | "info" | "detail" | "history" | "award";
type Kart = { itemId: number; title: string; engineGrade?: number };
type Library = StoryTrackCardLibrary & {
  timeAttackTrackCatalog(): Promise<ReadyTrack[]>;
  timeAttackGarageCatalog(): Promise<{ karts: Kart[] }>;
};
type Card = { track: ReadyTrack; card: StoryTrackCard; difficulty: number };
export class ContestWindows {
  ui!: Original;
  readonly cards = new Map<string, Card>();
  readonly karts = new Map<number, Kart>();
  private readonly stack: WindowName[] = [];
  private readonly past = new Map<number, ContestPosition>();
  private rider?: ReturnType<typeof preview>;
  private input?: HTMLInputElement;
  private guide?: string;
  private other?: { rider: ContestRider; data: ContestRecord };
  private detailWeek = 0;
  private rankingPage = 0;
  private pending = 0;
  private prizesWeek = true;
  private disposed = false;
  private notices: ContestPrize[] = [];
  private recordSlot?: string;
  private get panel() {
    return this.stack.at(-1);
  }
  get busy() {
    return this.loading || !!this.pending;
  }
  loading = false;
  get board() {
    return this.view.board;
  }
  get catalog() {
    return this.view.catalog;
  }
  get season() {
    return this.catalog.seasons.find((x) => x.id === this.board.season)!;
  }
  get week() {
    return this.season.weeks[this.board.week - 1]!;
  }
  get ticket() {
    return (this.board.used[this.track] ?? 0) >= this.week.daily;
  }
  get best() {
    return this.record(this.board, this.board.week, this.track);
  }
  get recordOn() {
    return this.recordSlot === this.track && !!this.best;
  }
  get validKart() {
    const id = this.controller.host.getSelection()?.vehicleItemId;
    return (
      !!id && this.karts.get(id)?.engineGrade === this.week.slots.find((x) => x.track === this.track)?.engine
    );
  }
  get track() {
    return this.week.slots[this.selected]!.track;
  }
  get price() {
    return this.ticket ? "竞争排位赛门票 ×" + this.season.ticket.count : this.season.fee + "金币";
  }
  private get current() {
    return this.board.positions[this.board.week]!;
  }
  private get total() {
    return this.board.positions[0]!;
  }
  private record(data: ContestRecord, week: number, id: string) {
    return data.best[week]?.find((x) => x.track === id);
  }
  constructor(
    readonly controller: ReadyHomeController,
    readonly api: ContestApi,
    public view: ContestView,
    private selected: number,
    readonly start: () => void,
    readonly garage: () => void,
    readonly close: () => void,
  ) {
    this.selected = Math.max(0, Math.min(selected, this.week.slots.length - 1));
  }
  async load() {
    const u = this.ui,
      lib = u.options.library as unknown as Library;
    const [tracks, garage] = await Promise.all([lib.timeAttackTrackCatalog(), lib.timeAttackGarageCatalog()]);
    if (this.disposed) return;
    for (const k of garage.karts) this.karts.set(k.itemId, k);
    const update = async (id: string) => {
      const track = findTrackChoice(tracks, id);
      if (!track) throw Error(id + "赛道不存在");
      const [card, meta] = await Promise.all([loadStoryTrackCard(lib, track), lib.trackMetadata(id)]);
      if (this.disposed) return;
      this.cards.set(id, { track, card, difficulty: meta?.difficulty ?? 0 });
      u.queue();
    };
    this.rider = preview({
      library: u.options.library,
      rider: shopRider(this.controller as unknown as ReadyShopController),
    });
    await Promise.all(this.week.slots.map((s) => update(s.track)));
    if (this.disposed) return;
    for (const w of this.season.weeks)
      if (w !== this.week) for (const slot of w.slots) void update(slot.track).catch(() => {});
    this.notices = this.board.awards.filter((a) => {
      try {
        return !localStorage.getItem(this.noticeKey(a));
      } catch {
        return true;
      }
    });
    if (this.notices.length) this.open("award");
  }
  private noticeKey(a: ContestPrize) {
    return [
      "kartsim",
      "competitive",
      this.api.session.summary()?.account.nickname,
      a.season,
      a.week,
      a.at,
    ].join(".");
  }
  private acknowledge() {
    const current = this.notices[0];
    if (!current) return;
    const take = this.notices.filter((a) => a.week === current.week || (current.week === 4 && a.week === 0));
    for (const a of take)
      try {
        localStorage.setItem(this.noticeKey(a), "1");
      } catch {}
    this.notices = this.notices.filter((a) => !take.includes(a));
  }
  dispose() {
    this.disposed = true;
    this.input?.remove();
    this.rider?.dispose();
    this.ui?.dispose();
  }
  cancel() {
    if (this.busy) return;
    if (this.guide) {
      this.guide = undefined;
      this.ui.queue();
      return;
    }
    if (!this.panel) return this.close();
    if (this.panel === "award") {
      this.acknowledge();
      if (this.notices.length) {
        this.ui.render();
        return;
      }
    }
    if (this.panel === "ranks") {
      this.input?.remove();
      this.input = undefined;
    }
    this.stack.pop();
    this.ui.render();
  }
  key(event: KeyboardEvent) {
    if (event.key === "F5") event.preventDefault();
    if (
      event.type !== "keydown" ||
      event.repeat ||
      this.busy ||
      event.isComposing ||
      event.target === this.input
    )
      return;
    if (this.panel === "ranks" && ["PageUp", "PageDown"].includes(event.key))
      this.wheel(event.key === "PageUp" ? -1 : 1);
    if (this.panel) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      this.selected = (this.selected + (event.key === "ArrowDown" ? 1 : 2)) % 3;
      this.ui.render();
    } else if (event.key === "Enter" || event.key === "F5") {
      event.preventDefault();
      this.start();
    }
  }
  wheel(step: number) {
    if (this.panel !== "ranks" || this.busy) return;
    this.rankingPage = Math.max(0, Math.min(this.pages - 1, this.rankingPage + step));
    this.ui.render();
  }
  private open(key: WindowName) {
    this.guide = undefined;
    this.stack.push(key);
    this.ui.render();
  }
  private async request(work: () => Promise<void>) {
    if (this.busy) return;
    this.pending++;
    try {
      await work();
    } catch (e) {
      if (!this.disposed) this.ui.toast(contestError(e));
    } finally {
      this.pending--;
      if (!this.disposed) this.ui.render();
    }
  }
  private stats(best?: ContestBest) {
    return {
      trackPoint: best ? best.points + "分" : "-",
      bestRacingTime: best ? shortTime(best.time) : "??'??'??",
      racingPoint: best ? best.record + "分" : "-",
      crashCount: best ? best.crashes + " 次" : "-",
      crashPoint: best ? best.crash + "分" : "-",
      boosterCount: best ? best.boosters + " 次" : "-",
      boosterPoint: best ? best.booster + "分" : "-",
      kartBody: best ? (this.karts.get(best.kart)?.title ?? String(best.kart)) : "-",
    };
  }
  private difficulty(u: Original, r: Rect, id: string, large = false) {
    const level = this.cards.get(id)?.difficulty ?? 0;
    const dot = u.c.texture("trackSelect_btn_level_0");
    if (!dot || !level) return;
    const x = r.x + (large ? 0 : r.width - 80),
      y = r.y + (large ? 0 : r.height - 17);
    const bg = u.c.texture("trackSelect_img_levelBG");
    if (bg) u.ctx.drawImage(bg, x - 4, y - 2, 68, 14);
    for (let i = 0; i < 5; i++) u.ctx.drawImage(dot, i < level ? 12 : 0, 0, 10, 9, x + i * 12, y, 10, 9);
  }
  paint(u: Original) {
    const b = this.board,
      c = this.season,
      w = this.week,
      t = this.track,
      card = this.cards.get(t)?.card;
    const can = b.open && this.validKart;
    const done = b.best[b.week]?.length ?? 0;
    const score = this.current.points || b.best[b.week]?.reduce((s, r) => s + r.points, 0) || 0;
    const stats = this.stats(this.best);
    const labels: Record<string, string> = {
      ...stats,
      curInfo: "[" + chapter(c) + "] " + weekText(w.id),
      openPeriod: dates(c),
      rankInfo: rankText(this.total),
      accumulatedScore: this.total.points + "分",
      weekPointTitle: weekText(w.id) + "分数",
      weekPoint: "[color:255 255 228 79]" + score + "[/color]分",
      joinBonus: c.bonus + "分",
      joinable: u.string("ready", can ? "joinEnable" : "joinDisable"),
      name: card?.title ?? t,
      charge: this.price,
      restriction: formatSb(
        u.string("ready", "engineRestriction"),
        u.string("ready", "engineGrade" + w.slots[this.selected]!.engine),
      ),
    };
    u.draw("ready", {
      visible: (n, k) => {
        if (k === "rankGuidePanel" || k === "trackGuidePanel")
          return (
            this.guide === k || u.c.state("ready." + k.replace("Panel", "").replace("Guide", "InfoBtn")) > 0
          );
        if (k.startsWith("bonusBar_")) return Number(k.at(-1)) <= done;
        if (k === "noRecord") return !this.best;
        if (k === "shadowBtnPanel") return !!this.best;
        if (k === "crz") return false;
        if (k === "rvs") return t.endsWith("_rvs");
        if (attr(n, "image")?.startsWith("timeAttack_main_iconGhost_"))
          return attr(n, "image")?.endsWith(this.recordOn ? "2" : "1");
      },
      label: (n, k) => (n.name === "ImageButton" && k === "rankInfo" ? null : labels[k]),
      image: (_n, k) =>
        k === "thumb"
          ? card?.image
          : k === "icon"
            ? card?.themeIcon?.image
            : badge(u, k, this.total.grade, "L"),
      button: (n, k) => {
        if (n.name !== "ImageButton") return;
        if (k === "rankInfo") return btn("查看排名", () => this.rank(b.week), this.busy);
        if (k === "myRankInfo") return btn("我的排名信息", () => this.open("my"), this.busy);
        if (k === "rewardInfo") return btn("奖励信息", () => this.open("rewards"), this.busy);
        if (k === "rankInfoBtn" || k === "trackInfoBtn") {
          const name = k.replace("InfoBtn", "GuidePanel");
          return btn(k === "rankInfoBtn" ? "排名帮助" : "赛道帮助", () => {
            this.guide = this.guide === name ? undefined : name;
            u.render();
          });
        }
        if (k === "onBtn" || k === "offBtn") {
          const enabled = k === "onBtn";
          return btn(
            enabled ? "ON" : "OFF",
            () => {
              this.recordSlot = enabled ? t : undefined;
              u.render();
            },
            !this.best,
            enabled === this.recordOn,
          );
        }
        if (k === "myItemBtn") return btn("我的道具", this.garage, this.busy);
        if (k === "시작") return btn("开始", this.start, this.busy || !card);
      },
      draw: (_n, k, r) => {
        if (k === "캐릭터창") {
          if (!this.panel) this.rider?.draw(u, r);
          return true;
        }
        if (k === "weeks") {
          this.weeks(u, r);
          return true;
        }
        if (k === "tracks") {
          this.trackCards(u, r);
          return true;
        }
        if (k === "trackDifficulty") {
          this.difficulty(u, r, t, true);
          return true;
        }
        if (k === "conditionPanel" || k === "시작")
          u.tooltip(r, !b.open ? this.closed() : !this.validKart ? labels.restriction! : this.price);
      },
    });
    if (this.input) this.input.hidden = this.panel !== "ranks";
    if (!this.panel) return;
    u.modal();
    switch (this.panel) {
      case "ranks":
        this.drawRanking(u);
        break;
      case "rewards":
        this.rewards(u);
        break;
      case "info":
      case "my":
      case "detail":
        this.drawInfo(u, this.panel);
        break;
      case "history":
        this.history(u);
        break;
      case "award":
        this.award(u);
        break;
    }
  }
  closed() {
    const b = this.board;
    return b.now < this.season.from
      ? "赛季尚未开启，" + beijing(this.season.from) + " 开始"
      : b.now >= this.season.until
        ? "本赛季已结束"
        : this.ui.string("ready", "competitiveRankingTimeMsg");
  }
  private weeks(u: Original, r: Rect) {
    this.season.weeks.forEach((w, i) => {
      const cur = w.id === this.board.week,
        future = w.id > this.board.week,
        p = this.board.positions[w.id]!;
      const box = offset(r, 0, i * 77, 374, 77);
      u.image("contest_img_weekRankBG_" + (cur ? "current" : future ? "future" : "past"), box);
      u.draw(
        "week",
        {
          visible: (_n, k) => (k === "bg_cur" ? false : k === "curInfo" ? !future : undefined),
          label: (_n, k) =>
            k === "week" ? weekText(w.id) : k === "rankPercentage" ? rankText(p, "|") : undefined,
          image: (_n, k) => badge(u, k, p.grade, "M", future),
        },
        box,
        undefined,
        "week" + i,
      );
      if (!future) u.c.addButton("week" + i, box, weekText(w.id), () => this.detail(w.id));
    });
  }
  private trackCards(u: Original, r: Rect) {
    this.week.slots.forEach(({ track: id }, i) => {
      const t = this.cards.get(id),
        best = this.record(this.board, this.board.week, id);
      const count = this.board.used[id] ?? 0;
      const text: Record<string, string> = {
        trackName: t?.card.title ?? id,
        trackPoint: best ? best.points + "分" : "-",
        currentRacingCount: Math.min(count, this.week.daily) + "/" + this.week.daily,
      };
      const button = named(u.root("ready"), "trackBtn_" + (i + 1));
      const box = u.c.layout(button, r);
      u.draw(
        "track",
        {
          visible: (_n, k) => (k === "rvs" ? id.endsWith("_rvs") : undefined),
          label: (_n, k) => text[k],
          image: (_n, k) => (k === "thumb" ? t?.card.image : undefined),
          draw: (n, k, b) => {
            if (k === "trackThumbDifficulty") {
              this.difficulty(u, b, id);
              return true;
            }
            if (k === "trackName") {
              u.label(n, text.trackName!, offset(b, 0, 0, 176, 40), true);
              return true;
            }
          },
          button: (_n, k) =>
            k === "trackCard"
              ? btn(
                  t?.card.title ?? id,
                  () => {
                    this.selected = i;
                    u.render();
                  },
                  this.busy,
                  i === this.selected,
                )
              : undefined,
        },
        box,
        undefined,
        "slot" + i,
      );
    });
  }

  private rank(week: number) {
    void this.request(async () => {
      const v = await this.api.view(this.season.id, week);
      if (this.disposed) return;
      if (this.board.week !== v.board.week) {
        this.ui.toast("每周竞争排位赛已更新，请重新进入。");
        this.close();
        return;
      }
      this.view = v;
      this.rankingPage = 0;
      if (!this.input) {
        const input = (this.input = document.createElement("input"));
        input.setAttribute("aria-label", "请输入车手名称");
        input.autocomplete = "off";
        input.maxLength = 24;
        input.addEventListener("input", () => {
          this.rankingPage = 0;
          this.ui.render();
        });
        input.addEventListener("focus", () => this.ui.queue());
        input.addEventListener("blur", () => this.ui.queue());
        input.addEventListener("keydown", (event) => {
          if (event.key === "Enter" && !event.isComposing) {
            event.preventDefault();
            input.blur();
            if (!this.rows.length) this.ui.toast(this.ui.string("ranks", "rankListEmpty"));
          }
        });
        this.ui.c.element.append(input);
      }
      this.input.value = "";
      if (this.panel !== "ranks") this.open("ranks");
    });
  }
  private get rows() {
    const filter = this.input?.value.trim().toLowerCase();
    return filter ? this.board.ranks.filter((r) => r.name.toLowerCase().includes(filter)) : this.board.ranks;
  }
  private get pages() {
    return Math.max(1, Math.ceil(this.rows.length / 10));
  }
  private tab(k: string, week: boolean, change: (week: boolean) => void) {
    if (k !== "weekBtn" && k !== "seasonBtn") return;
    const key = k === "weekBtn";
    return btn(key ? "周" : "赛季", () => change(key), this.busy, week === key);
  }
  private drawRanking(u: Original) {
    const b = this.board,
      rank = b.positions[b.period]!,
      input = this.input!;
    const labels: Record<string, string> = {
      curInfo: datesTitle(this.season),
      rankInfo: rankText(rank),
      point: rank.points + " 分",
      page: this.rankingPage + 1 + " / " + this.pages,
    };
    u.draw("ranks", {
      label: (_n, k) => labels[k],
      visible: (_n, k) => (k === "helpString" ? !input.value && document.activeElement !== input : undefined),
      image: (_n, k) => badge(u, k, rank.grade),
      button: (_n, k) => {
        if (k === "prevPage") return btn("上一页", () => this.wheel(-1), this.rankingPage <= 0);
        if (k === "nextPage") return btn("下一页", () => this.wheel(1), this.rankingPage >= this.pages - 1);
        return this.tab(k, b.period > 0, (weekly) => this.rank(weekly ? b.week : 0));
      },
      draw: (n, k, r) => {
        if (k === "ridEdit") {
          Object.assign(input.style, {
            position: "absolute",
            left: (100 * r.x) / STAGE.width + "%",
            top: (100 * r.y) / STAGE.height + "%",
            width: (100 * r.width) / STAGE.width + "%",
            height: (100 * r.height) / STAGE.height + "%",
            color: attr(n, "textColor") ?? "white",
            font: `bold ${(14 * u.c.canvas.clientHeight) / STAGE.height}px "${u.c.shared.fontFamily}"`,
            margin: "0",
            padding: "0",
            border: "none",
            outline: "none",
            background: "transparent",
          });
          return true;
        }
        if (k !== "rankGrid") return;
        const start = this.rankingPage * 10;
        this.rows.slice(start, start + 10).forEach((row, i) => {
          const labels: Record<string, string> = {
            rid: row.name,
            rank: row.rank > 3 ? String(row.rank) : "",
            point: row.points + " 分",
            grade: level(u, row.grade),
          };
          const box = offset(r, 0, i * 46, 958, 46);
          u.draw(
            "rankRow",
            {
              label: (_n, k) => labels[k],
              visible: (_n, k) => (k === "medal" ? row.rank <= 3 : k === "infoBtn" ? true : undefined),
              image: (_n, k) => (k === "medal" ? u.c.texture("medal_" + row.rank) : badge(u, k, row.grade)),
              button: (_n, k) =>
                k === "infoBtn" ? btn(row.name + " 详细信息", () => this.profile(row), this.busy) : undefined,
              after: (_n, k, b) => {
                if (k === "rid" && row.club) u.tooltip(b, row.club);
              },
            },
            box,
            undefined,
            "row" + i,
          );
          if (!row.me) {
            const report = offset(box, 914, 11, 34, 36);
            const key = "report." + row.rank;
            const sprite = u.c.seriesSprite("contest_btn_riderReport_", u.c.state(key, row.reported));
            if (sprite) u.c.drawImage(sprite, report);
            u.c.addButton(key, report, "举报 " + row.name, () => this.report(row), row.reported || this.busy);
            u.tooltip(report, row.reported ? "已举报" : "举报");
          }
        });
        return true;
      },
    });
  }
  private report(row: ContestRider) {
    void this.request(async () => {
      if (
        !(await confirmGame("举报", `确认举报车手“${row.name}”的竞争排位赛成绩？`, "确定", "取消", {
          library: this.ui.options.library,
          root: this.ui.options.root,
          dim: true,
        })) ||
        this.disposed
      )
        return;
      await this.api.report(this.season.id, this.board.period, row.name);
      row.reported = true;
      if (!this.disposed) this.ui.toast("已提交举报");
    });
  }
  private profile(rider: ContestRider) {
    void this.request(async () => {
      const data = rider.me
        ? this.board
        : await this.api.rider(this.season.id, this.board.period, rider.name);
      if (this.disposed) return;
      this.other = { rider, data };
      if (this.board.period) this.detail(this.board.period);
      else this.open("info");
    });
  }
  private detail(week: number) {
    if (this.panel !== "ranks" && this.panel !== "info") this.other = undefined;
    this.detailWeek = week;
    this.open("detail");
  }
  private drawInfo(u: Original, key: "detail" | "info" | "my") {
    const data = key === "my" ? this.board : (this.other?.data ?? this.board);
    const week = key === "detail" ? this.detailWeek : 0;
    const who = this.other?.rider.name ?? this.api.session.summary()?.account.nickname ?? "";
    const pos = data.positions[week]!;
    const [a, b] = position(pos).split(".");
    const labels: Record<string, string> = {
      curInfo: datesTitle(this.season),
      rid: who + (week ? "  " + weekText(week) : ""),
      rank: pos.rank ? String(pos.rank) : "",
      percentage1: pos.rank ? a! : "",
      percentage2: b ?? "",
      point: String(pos.points),
    };
    u.draw(key, {
      label: (_n, k) => labels[k],
      visible: (_n, k) => {
        if (k === "rank" || k === "percentage") return !!pos.rank;
        if (k === "rankNone" || k === "percentageNone") return !pos.rank;
      },
      image: (_n, k) => badge(u, k, pos.grade, "L"),
      button: (_n, k) =>
        k === "pastRecordBtn" ? btn("历届赛季记录", () => this.openHistory(), this.busy) : undefined,
      draw: (_n, k, r) => {
        if (k === "weekList") {
          this.season.weeks.forEach((w, i) => {
            const p = data.positions[w.id]!,
              future = w.id > this.board.week;
            const text: Record<string, string> = {
              week: weekText(w.id),
              gradeText: future ? "敬请期待" : level(u, p.grade),
              rankPercentage: rankText(p, "|"),
              point: p.points + "分",
              joinBonus: p.points ? String(this.season.bonus) : "-",
            };
            w.slots.forEach(({ track: id }, j) => {
              text["trackName" + (j + 1)] = this.cards.get(id)?.card.title ?? id;
              text["trackPoint" + (j + 1)] = String(this.record(data, w.id, id)?.points ?? 0);
            });
            const box = offset(r, 0, i * 112, 942, 112);
            u.draw(
              "detailWeek",
              {
                label: (_n, k) => text[k],
                image: (_n, k) => badge(u, k, p.grade),
                visible: (_n, k) => {
                  if (k === "notReflected") return !future && !p.rank;
                  if (k === "pointDetailInfo") return !future;
                  if (k.startsWith("bg_"))
                    return k === (future ? "bg_off" : this.board.week === w.id ? "bg_cur" : "bg_on");
                },
              },
              box,
              undefined,
              "weekInfo" + i,
            );
            if (!future)
              u.c.addButton("details" + i, box, weekText(w.id) + " 分数详细信息", () => this.detail(w.id));
          });
          return true;
        }
        if (k === "trackGrid") {
          this.season.weeks[week - 1]!.slots.forEach(({ track: id }, i) => {
            const card = this.cards.get(id)?.card;
            const labels: Record<string, string> = {
              ...this.stats(this.record(data, week, id)),
              trackName: card?.title ?? id,
            };
            u.draw(
              "detailTrack",
              {
                label: (_n, k) => labels[k],
                image: (_n, k) => (k === "thumb" ? card?.image : undefined),
                visible: (_n, k) => (k === "rvs" ? id.endsWith("_rvs") : undefined),
                draw: (_n, k, r) => {
                  if (k === "trackThumbDifficulty") {
                    this.difficulty(u, r, id);
                    return true;
                  }
                },
              },
              offset(r, 0, i * 180),
              undefined,
              "record" + i,
            );
          });
          return true;
        }
      },
    });
  }
  private get previous() {
    return this.catalog.seasons.filter((s) => s.until <= this.season.from).reverse();
  }
  private openHistory() {
    void this.request(async () => {
      for (const c of this.previous) {
        if (this.past.has(c.id)) continue;
        this.past.set(c.id, (await this.api.view(c.id)).board.positions[0]!);
      }
      if (!this.disposed) this.open("history");
    });
  }
  private history(u: Original) {
    u.draw("history", {
      label: (_n, k) => (k === "page" ? "1 / 1" : undefined),
      button: (_n, k) =>
        k === "prevPage" || k === "nextPage"
          ? btn(k === "prevPage" ? "上一页" : "下一页", () => {}, true)
          : undefined,
      draw: (_n, k, r) => {
        if (k !== "rankGrid") return;
        this.previous.forEach((s, i) => {
          const p = this.past.get(s.id)!;
          const labels: Record<string, string> = {
            chapterSeason: chapter(s),
            gradeText: level(u, p.grade),
            rankPercentage: rankText(p),
          };
          u.draw(
            "pastRow",
            { image: (_n, k) => badge(u, k, p.grade), label: (_n, k) => labels[k] },
            offset(r, 0, i * 68),
            undefined,
            "past" + i,
          );
        });
        return true;
      },
    });
  }
  private item(u: Original, k: string, r: Rect, stocks: number[]) {
    if (!/^rewardPanel[123]$/.test(k)) return;
    const id = stocks[Number(k.at(-1)) - 1],
      reward = id ? this.catalog.rewards[id] : undefined;
    if (reward) u.item(reward.items[0], r, reward.name);
    return true;
  }
  private rewards(u: Original) {
    u.draw("rewards", {
      button: (_n, k) =>
        this.tab(k, this.prizesWeek, (on) => {
          this.prizesWeek = on;
          u.render();
        }),
      label: (_n, k) => (k === "curInfo" ? datesTitle(this.season) : undefined),
      draw: (_n, k, r) => {
        if (k !== "rewardGrid") return;
        const prizes = this.season.prizes[this.prizesWeek ? this.board.week : 0]!;
        prizes.forEach((p, i) => {
          const bar = this.catalog.grades[i * 5]!;
          const criterion = i ? "~前" + bar.percent / 100 + "%" : "第1~" + bar.rank + "名";
          u.draw(
            "rewardRow",
            {
              label: (_n, k) => (k === "criterion" ? criterion : undefined),
              draw: (_n, k, r) => this.item(u, k, r, p.stocks),
            },
            offset(r, 0, i * 101),
            undefined,
            "prize" + i,
          );
        });
        return true;
      },
    });
  }
  private award(u: Original) {
    const weekly = this.notices[0]!,
      season = this.notices.find((q) => !q.week);
    const double = weekly.week === 4 && !!season;
    u.draw("award", {
      visible: (_n, k) => (k === "weekDialog" ? !double : k === "lastWeekDialog" ? double : undefined),
      button: (_n, k) => (k === "okButton" ? btn("确定", () => this.cancel()) : undefined),
      draw: (n, k, r) => {
        if (k !== "week" && k !== "season") return;
        const a = k === "week" ? weekly : season!;
        const labels: Record<string, string> = {
          rankPercentage: rankText(a, "|"),
          [k + "CurInfo"]: "[" + chapter(this.season) + "]" + (a.week ? weekText(a.week) : "赛季") + "排名",
        };
        u.draw(
          "award",
          {
            label: (_n, k) => labels[k],
            image: (_n, k) => badge(u, k, a.grade, "popup"),
            draw: (_n, k, r) => this.item(u, k, r, a.stocks),
          },
          r,
          withAttributes(n, {
            leftTopWH: "0 0 " + r.width + " " + r.height,
            windowRect: undefined,
            align: undefined,
            adjust: undefined,
          }),
          "award" + k,
        );
        return true;
      },
    });
  }
}
