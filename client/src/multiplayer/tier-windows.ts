import { gameLocale, tr } from "../i18n/locale";
import { createLobbyListUiState, selectLobbyCategory, LOBBY_LAYOUT } from "../ui/lobby-list-layout";
import {
  drawHeader, drawLobbyBand, drawLobbyButton, drawLobbyNavigation, drawQuickStartButton, text,
  type LobbyChrome, type LobbyHit,
} from "../ui/lobby-list-render";
import {
  attr,
  btn,
  goodsText,
  inside,
  named,
  offset,
  STAGE,
  type Original,
  type Rect,
} from "../season/original";
import { beijing, type Goods, type Reward } from "../season/api";
import {
  tierGrade,
  tierLabel,
  tierName,
  tiers,
  type TierMode,
  type TierSeason,
} from "./tier-rules";
import { findTrackChoice } from "../resources/track-duplicates";
import { loadStoryTrackCard, type StoryTrackCard, type StoryTrackCardLibrary } from "../ui/story-track-card";
import type { ReadyTrack } from "../timeattack/ready-flow";

type Score = {
  mp: number;
  peak: number;
  games: number;
  finishes: number;
  wins: number;
  streak: number;
  delta: number;
  rank: number;
  claimed: boolean;
};
export type TierRider = {
  name: string;
  mp: number;
  peak: number;
  wins: number;
  me: boolean;
  kart: number;
  club: string;
  mark: number;
  frame: number;
};
export type TierView = {
  board: {
    now: number;
    id: number;
    open: boolean;
    eligible: boolean;
    total: number;
    score: Score;
    rows: TierRider[];
  };
  prizes: {
    rewards: Record<number, Reward>;
    prizes: Record<
      number,
      { levels: { grade: number; stock: number; reach: number }[]; ranks: { rank: number; stock: number }[] }
    >;
  };
};
export const tierWindows = {
  ranks: "dialog2_/tierMatchingTopRank/tierMatchingTopRank@zz",
  rewards: "dialog2_/tierMatchingRewardInfo/tierMatchingRewardInfo@zz",
  result: "dialog2_/tierMatchingResultReward/tierMatchingResultReward@zz",
  track: "dialog2_/selectTrackEx/tierMatchingTrackThumbCard@zz",
};
export const tierFolders = [
  "stage_/mainMenu",
  "zeta_/cn/stage/mainMenu",
  "dialog2_/selectTrackEx",
  "stage_/mqTierMatchingReady",
  "stage_/mqReady",
  "stage_/gameReady",
  "dialog2_/tierMatchingTopRank",
  "etc_/clubMark",
  "etc_/clubMark/clubFrame",
];
const gradeName = ["주니어", "시니어", "아마추어", "프로", "마스터", "레전드"];
function gradeClass(grade: number) {
  return 5 - Math.ceil((grade - 1) / 5);
}
function gradeSub(grade: number) {
  return grade === 1 ? "" : String(((grade - 2) % 5) + 1);
}
function gradeTexture(grade: number) {
  return gradeName[gradeClass(grade)]!;
}
const percent = (v: TierView) =>
  v.board.total > 0 ? ((v.board.score.rank * 100) / v.board.total).toFixed(2) : "-";
const period = (s: TierSeason) => beijing(s.from) + " ~ " + beijing(s.until - 1);
function tag(u: Original, g: number, r: Rect, large = false) {
  const image = u.c.texture(
    large ? gradeTexture(g) + "등급" + (g === 1 ? "" : "_0" + gradeSub(g)) : "grade_" + gradeClass(g),
  );
  if (image) u.c.drawFitted(image, r);
}
function chrome(u: Original, enabled: boolean): LobbyChrome {
  return {
    context: u.ctx, enabled, hovered: u.c.hovered, pressed: u.c.pressed,
    get disposed() { return u.c.isDisposed; },
    render: () => u.queue(),
  };
}

function buttons(u: Original, activate: (key: string) => void): LobbyHit {
  return (key, rect, label, disabled) => u.c.addButton(key, rect, label, () => {
    u.options.play?.();
    activate(key);
  }, disabled);
}

export function drawTierNavigation(u: Original, mode: TierMode, choose: (key: string) => void, blocked: boolean) {
  const nav = createLobbyListUiState();
  selectLobbyCategory(nav, mode);
  drawLobbyNavigation(chrome(u, !blocked), nav, buttons(u, choose));
  // Keep the original taskbar visible even when this layer intercepts clicks during matching.
  const { title, width, height, visibleHeight } = LOBBY_LAYOUT;
  u.ctx.clearRect(0, visibleHeight, width, height - visibleHeight);
  text(u.ctx, tierName(mode), title.x + 2, title.y + title.height / 2, 28, "#ffffff", { shadow: true });
}

// The lobby and queue always show the same placement progress. A score
// does not confer a grade until all placement races have been completed.
export function tierPlacement(me: Pick<Score, "games" | "peak" | "mp">) {
  if (me.peak > 0) {
    const grade = tierGrade(me.mp);
    return { grade, title: tierLabel(grade), value: me.mp + " MP" };
  }
  const count = tiers.formula.PT.count;
  return { grade: 0, title: tr(me.games ? "定级中" : "尚未定级"), value: `${Math.min(me.games, count)} / ${count}` };
}

const centered = { align: "center" as const, shadow: true };
const pale = "rgba(219,234,255,.88)";
const { header, rows } = LOBBY_LAYOUT;
const center = header.x + header.width / 2;
const right = header.x + header.width;

function drawStanding(u: Original, v: TierView, columns: readonly string[]) {
  const { score } = v.board;
  const me = tierPlacement(score);
  const width = 346;
  const x = header.x + width / 2;
  drawHeader(u.ctx, [
    [columns[0]!, header.x, width],
    [columns[1]!, header.x + width, width],
    [columns[2]!, header.x + 2 * width, header.width - 2 * width],
  ]);
  drawLobbyBand(u.ctx, 0, 5);
  if (me.grade) tag(u, me.grade, { x: x - 61, y: rows.y + 12, width: 122, height: 124 }, true);
  else {
    const empty = gameLocale() === "zh-CN" && u.c.texture("등급없음_cn@zz");
    if (empty && !score.games) u.c.drawFitted(empty, { x: x - 98, y: rows.y + 59, width: 196, height: 60 });
    else text(u.ctx, me.title, x, rows.y + 86, 31, "#fff", centered);
  }
  text(u.ctx, me.grade ? me.title : tr("定级赛"), x, rows.y + 153, 22, pale, centered);
  text(u.ctx, me.value, x, rows.y + 194, 31, "#fff", centered);
  stat(u, 0, tr("参赛次数"), String(score.games));
  stat(u, 1, tr("完赛次数"), String(score.finishes));
  stat(u, 2, tr("胜利次数"), String(score.wins));
  stat(u, 3, tr("最高分数"), score.peak ? score.peak + " MP" : "—");
}

function stat(u: Original, i: number, title: string, value: string) {
  text(u.ctx, title, center - 171, rows.y + 41 + i * 52, 18, pale, { weight: 500, maxWidth: 140 });
  text(u.ctx, value, center + 72, rows.y + 41 + i * 52, 23, "#fff", { align: "right", maxWidth: 122 });
}

type TierActions = {
  join(): void;
  previous(): void;
  rank(): void;
  practice(): void;
  garage(): void;
  help(): void;
  claim(): void;
};

export function drawInfo(u: Original, v: TierView, s: TierSeason, actions: TierActions, busy: boolean, practice?: TrackPool) {
  const { score, now, open, eligible } = v.board;
  const host = chrome(u, !busy);
  const hit = buttons(u, key => actions[key as keyof TierActions]());
  const end = now >= s.until;
  const clock = end ? tr("赛季已结束") : open ? tr("开放中") : tr("暂未开放");
  const mode = s.mode as TierMode;
  text(u.ctx, clock, right, 174, 18, open ? "#a6efff" : pale, { align: "right" });
  if (practice) {
    practice.draw(u);
    drawLobbyButton(host, hit, "practice", tr("返回"), { ...LOBBY_LAYOUT.create, width: 144 });
    return;
  }

  drawStanding(u, v, [tr("我的等级"), tr("赛季成绩"), tr("赛季排名")]);
  const x = right - 215;
  text(u.ctx, tr(end ? "最终排名" : "预计排名"), x, rows.y + 64, 20, pale, centered);
  text(u.ctx, score.rank ? "#" + score.rank : "—", x, rows.y + 112, 42, "#fff", centered);
  text(u.ctx, score.rank ? tr("前 {0}%", { "0": percent(v) }) : tr("暂无排名"), x, rows.y + 172, 20, pale, centered);

  const levels = v.prizes.prizes[s.id]!.levels;
  const grade = score.peak ? tierGrade(score.peak) : 0;
  const next = levels[grade ? Math.max(0, grade - 2) : levels.length - 1];
  const current = grade ? levels[grade - 1] : undefined;
  const prizes = [
    [tr("当前等级奖励"), current, current?.stock],
    [tr("下一级奖励"), next, next?.stock],
    [tr("达成奖励"), next, next?.reach],
  ] as const;
  const reward = drawLobbyBand(u.ctx, 5, 3);
  for (const [i, [label, level, stock]] of prizes.entries()) {
    const x = reward.x + reward.width * (i + .5) / 3;
    const items = stock && v.prizes.rewards[stock]?.items || [];
    text(u.ctx, label, x, reward.y + 24, 17, pale, centered);
    text(u.ctx, level ? tierLabel(level.grade) : "—", x, reward.y + 58, 21, "#fff", centered);
    const step = Math.min(80, 335 / Math.max(items.length, 1));
    for (const [j, item] of items.entries()) {
      const ix = x + (j - (items.length - 1) / 2) * step;
      u.item(item, { x: ix - 32, y: reward.y + 76, width: 64, height: 54 });
      if (item.count > 1) text(u.ctx, "×" + item.count, ix + 18, reward.y + 120, 14, "#fff", centered);
    }
  }
  const dates = drawLobbyBand(u.ctx, 8);
  text(u.ctx, tr("赛季时间") + "    " + period(s), dates.x + 24, dates.y + 22, 17, "#fff", { weight: 500 });
  text(u.ctx, tr("每日开放") + `    ${s.dailyHour}:00 ~ 23:59`, right - 24, dates.y + 22, 17, pale, { align: "right" });
  const rewardsRow = drawLobbyBand(u.ctx, 9);
  text(u.ctx, tr("奖励领取时间") + "    " + beijing(s.reward.from) + " ~ " + beijing(s.reward.until - 1),
    rewardsRow.x + 24, rewardsRow.y + 22, 17, "#fff", { weight: 500 });
  const isPrevious = tiers.seasons.some(season => season.mode === mode && season.from > s.from && season.from <= now);
  if (tiers.seasons.some(other => other.mode === mode && other.id !== s.id && other.from <= now)) {
    const rect = { x: right - 204, y: rewardsRow.y, width: 180, height: rewardsRow.height };
    text(u.ctx, tr(isPrevious ? "当前赛季" : "上一赛季") + " »", right - 24, rect.y + 22, 18,
      host.hovered === "previous" ? "#fff" : "#cce6ff", { align: "right" });
    hit("previous", rect, tr("切换赛季"), busy);
  }
  const controls = [["rank", "前100名"], ["practice", "赛道练习"], ["garage", "我的道具"], ["help", "等级赛奖励一览"]] as const;
  controls.forEach(([key, title], i) => {
    drawLobbyButton(host, hit, key, tr(title), { ...LOBBY_LAYOUT.create, x: header.x + i * 181, width: 169 });
  });
  drawQuickStartButton(chrome(u, !busy && (open || eligible)), hit,
    tr(eligible ? "领取奖励" : "开始匹配"), "F5", eligible ? "claim" : "join");
}

export function drawQueue(u: Original, v: TierView, mode: TierMode, count: number, elapsed: number,
  cancel: () => void, busy: boolean, recovering = false) {
  drawStanding(u, v, [tr("我的等级"), tr("赛季成绩"), tr("匹配人数")]);
  const x = right - 215;
  text(u.ctx, tierName(mode), x, rows.y + 58, 19, pale, centered);
  text(u.ctx, recovering ? "…" : `${count} / 8`, x, rows.y + 112, 40, "#fff", centered);
  text(u.ctx, tr("随机赛道"), x, rows.y + 176, 18, pale, centered);
  const status = drawLobbyBand(u.ctx, 5, 5);
  text(u.ctx, tr(recovering ? "正在恢复匹配状态…" : "正在匹配"), center, status.y + 87, 30, "#fff", centered);
  const duration = [Math.floor(elapsed / 60), elapsed % 60].map(n => String(n).padStart(2, "0")).join(":");
  text(u.ctx, duration, center, status.y + 151, 32, "#a6efff", centered);
  drawQuickStartButton(chrome(u, !busy), buttons(u, cancel), tr("取消匹配"), "Esc", "cancel");
}

export class TrackPool {
  private cards = new Map<string, { card?: StoryTrackCard; difficulty: number }>();
  private catalog?: Promise<ReadyTrack[]>;
  private top = 0;
  constructor(
    readonly mode: TierMode,
    private level: number,
    readonly practice: (id: string) => void,
  ) {}
  private get ids() {
    const list = tiers.games[this.mode].levels;
    return list[Math.min(this.level, list.length - 1)]!;
  }
  private get max() {
    return Math.max(0, Math.ceil(this.ids.length / 4) - 2);
  }
  scroll(step: number) {
    this.top = Math.max(0, Math.min(this.max, this.top + step));
  }
  private load(u: Original, id: string) {
    const lib = u.options.library as unknown as StoryTrackCardLibrary & {
      timeAttackTrackCatalog(): Promise<ReadyTrack[]>;
    };
    if (!this.cards.has(id)) {
      this.cards.set(id, { difficulty: 0 });
      this.catalog ??= lib.timeAttackTrackCatalog();
      void this.catalog
        .then(async (all) => {
          const track = findTrackChoice(all, id);
          if (!track || u.c.isDisposed) return;
          const [card, meta] = await Promise.all([loadStoryTrackCard(lib, track), lib.trackMetadata(id)]);
          this.cards.set(id, { card, difficulty: meta?.difficulty ?? 0 });
          u.queue();
        })
        .catch(() => this.cards.delete(id));
    }
    return this.cards.get(id)!;
  }
  draw(u: Original) {
    const labels = ["黄铜", "白银", "黄金", "铂金", "钻石", "王者"];
    const w = header.width / labels.length;
    drawHeader(u.ctx, labels.map((label, i) => [tr(label), header.x + i * w, w]));
    labels.forEach((label, i) => {
      const key = "grade_" + i;
      const rect = { x: header.x + i * w, y: header.y, width: w, height: header.height };
      if (this.level === i || u.c.hovered === key) {
        u.ctx.fillStyle = this.level === i ? "#218cef" : "rgba(255,255,255,.18)";
        u.ctx.fillRect(rect.x, rect.y, w, rect.height);
        text(u.ctx, tr(label), rect.x + w / 2, rect.y + 16, 16, "#fff", centered);
      }
      u.c.addButton(key, rect, tr(label), () => {
        u.options.play?.();
        this.level = i;
        this.top = 0;
        u.render();
      });
    });
    const title = drawLobbyBand(u.ctx, 0);
    text(u.ctx, tr("赛道练习") + "   ·   " + this.ids.length, center, title.y + 22, 19, "#fff", centered);
    const area = drawLobbyBand(u.ctx, 1, 9);
    if (this.max) u.scroll({ x: right + 3, y: area.y, width: 16, height: area.height }, this.top, this.max, 2, t => {
      this.top = t;
      u.render();
    });
    const left = center - 2 * 270 + 19;
    for (const [i, id] of this.ids.slice(4 * this.top, 4 * this.top + 8).entries()) {
      const { card, difficulty } = this.load(u, id);
      const box = { x: left + (i % 4) * 270, y: area.y + 36 + Math.floor(i / 4) * 197, width: 232, height: 168 };
      const over = inside(box, u.pointer);
      u.draw(
        "track",
        {
          visible: (_n, key) =>
            key === "tracklist_over" ? over : key === "tracklist_press" ? false : undefined,
          label: (_n, key) =>
            key === "trackName"
              ? (card?.title ?? id)
              : key === "difficultyChar"
                ? Array.from({ length: 5 }, (_, j) => (j < difficulty ? "1" : "0")).join("")
                : undefined,
          after: (_n, key, rect) => {
            if (key !== "thumb" || !card) return;
            u.c.drawImage(card.image, offset(rect, 6, 25, 222, 109));
            if (card.themeIcon) u.c.drawFitted(card.themeIcon.image, offset(rect, 8, 102, 32, 32));
            if (card.reverseStamp)
              u.c.drawFitted(card.reverseStamp.image, offset(rect, 184, 96, 38, 38));
          },
          button: (_n, key) =>
            key === "thumb" ? btn(card?.title ?? id, () => this.practice(id), !card) : undefined,
        },
        box,
        undefined,
        "track" + i,
      );
    }
  }
}

export function drawPrizes(u: Original, v: TierView, s: TierSeason) {
  const { levels, ranks } = v.prizes.prizes[s.id]!;
  const goods = (i: number, reach = false) =>
    v.prizes.rewards[reach ? levels[i]!.reach : levels[i]!.stock]!.items;
  const num = (i: Goods) => i.count + "个";
  const rankText = ranks
    .map(({ rank, stock }) => "前" + rank + "名  " + goodsText(v.prizes.rewards[stock]!.items))
    .join("|");
  u.modal();
  u.draw("rewards", {
    label: (_n, k) => {
      if (k === "achieveReward" || k === "resultReward") {
        const g = goods(0, k === "achieveReward")[0]!;
        return g.name + " (" + num(g) + ")";
      }
      const m = /^(achieveReward|reward)Num(\d+)$/.exec(k);
      if (m) return num(goods(Number(m[2]), m[1] === "achieveReward")[0]!);
    },
    visible: (_n, k) => {
      const m = /^reward(Small)?(\d+)$/.exec(k);
      if (m) return goods(Number(m[2])).length === (m[1] ? 3 : 2);
    },
    draw: (n, k, r) => {
      if (k.startsWith("itembg")) {
        const i = Number(k.slice(6));
        u.item(goods(5 * (i % 6), i < 6)[0], r);
        return true;
      }
      const extra = /^reward(\d+)(?:_(\d))?$/.exec(k);
      if (extra) {
        const item = goods(Number(extra[1]))[Number(extra[2] ?? 0) + 1];
        if (item)
          u.draw(
            "rewards",
            {
              visible: () => true,
              after: (_child, name, rect) => {
                if (name === k) u.item(item, rect);
              },
              label: (_child, name) => (name === "itemName" ? item.name + "|" + num(item) : undefined),
            },
            {
              ...r,
              x: r.x - (Number(attr(n, "leftTopTex")?.split(" ")[0]) || 0),
              y: r.y - (Number(attr(n, "leftTopTex")?.split(" ")[1]) || 0),
            },
            n,
          );
        return true;
      }
      if (k === "resultRewardInfo") u.tooltip(r, rankText);
    },
  });
}

export function drawResult(u: Original, v: TierView, s: TierSeason, close: () => void) {
  const { score } = v.board,
    speed = s.mode === "tierSpeed";
  const peak = tierGrade(score.peak),
    grade = tierGrade(score.mp);
  const table = v.prizes.prizes[s.id]!;
  const bonus = table.ranks.find((x) => x.rank >= score.rank);
  const gifts = [
    ...v.prizes.rewards[table.levels[peak - 1]!.stock]!.items,
    ...(bonus ? v.prizes.rewards[bonus.stock]!.items : []),
  ];
  const words = (k: string) => u.string("result", k);
  const detail = (g: number) => words("grade_" + gradeClass(g)).replace("%d", gradeSub(g)) || tierLabel(g);
  const labels: Record<string, string> = {
    caption: words(speed ? "tierMatchingRewardSpeed" : "tierMatchingRewardItem"),
    guideText: words("guideText")
      .replace(
        "%s",
        u.options.session?.summary()?.account.nickname || v.board.rows.find((r) => r.me)?.name || "",
      )
      .replace("%s", speed ? "竞速" : "道具"),
    gradeDetail: detail(grade),
    higestDetail: detail(peak),
    gradeNum: gradeSub(grade),
    higestNum: gradeSub(peak),
    curMp: "分数" + score.mp,
    highestMp: "分数" + score.peak,
    curRank: score.rank + "名|(前" + percent(v) + "%)",
  };
  u.modal();
  u.draw("result", {
    visible: (_n, k) => {
      if (k === "speedIcon" || k === "itemIcon") return (k === "speedIcon") === speed;
      if (k === "guideText" || k === "guideTextDefault") return k === "guideText";
      if (/^reward\d$/.test(k)) return Number(k.at(-1)) < gifts.length;
    },
    label: (_n, k) => (k.startsWith("rewardNum") ? String(gifts[Number(k.at(-1))]?.count ?? "") : labels[k]),
    button: (_n, k) => (k === "ok" ? btn("确定", close) : undefined),
    image: (_n, k) =>
      k === "gradeIcon" || k === "higestIcon"
        ? u.c.texture("grade_" + gradeClass(k === "gradeIcon" ? grade : peak))
        : undefined,
    draw: (n, k, r) => {
      if (k !== "rewardBox") return;
      const box = offset(r, (-(gifts.length - 1) * 59) / 2, 0);
      for (const [i, item] of gifts.entries())
        u.draw(
          "result",
          {
            visible: () => true,
            after: (_n, name, rect) => {
              if (name === "reward" + i) u.item(item, rect);
            },
            label: (_n, name) => (name === "rewardNum" + i ? String(item.count) : undefined),
          },
          box,
          named(n, "reward" + i),
        );
      return true;
    },
  });
}

export class RankList {
  private readonly input = document.createElement("input");
  private page = 0;
  private rows: TierRider[] = [];
  private titles = new Map<number, string>();
  private loaded = false;
  constructor(readonly u: Original) {
    const input = this.input;
    input.setAttribute("aria-label", "请输入车手名称");
    input.maxLength = 24;
    input.autocomplete = "off";
    input.addEventListener("input", () => {
      this.page = 0;
      u.render();
    });
    input.addEventListener("focus", () => u.queue());
    input.addEventListener("blur", () => u.queue());
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        input.blur();
      }
    });
    u.c.element.append(input);
  }
  close() {
    this.input.remove();
  }
  clear() {
    this.page = 0;
    this.input.value = "";
  }
  step(n: number) {
    this.page = Math.min(this.pages - 1, Math.max(0, this.page + n));
    this.u.render();
  }
  private get pages() {
    return Math.max(1, Math.ceil(this.rows.length / 10));
  }
  draw(
    v: TierView,
    s: TierSeason,
    change: (mode: TierMode) => void,
    detail: (r: TierRider, kart?: boolean) => void,
    busy: boolean,
  ) {
    const u = this.u,
      me = v.board.score,
      g = tierGrade(me.mp),
      speed = s.mode === "tierSpeed";
    if (!this.loaded) {
      this.loaded = true;
      const lib = u.options.library as unknown as {
        timeAttackGarageCatalog(): Promise<{ karts: { itemId: number; title: string }[] }>;
      };
      void lib
        .timeAttackGarageCatalog()
        .then((d) => {
          for (const k of d.karts) this.titles.set(k.itemId, k.title);
          u.queue();
        })
        .catch(() => {
          this.loaded = false;
        });
    }
    const q = this.input.value.trim().toLowerCase();
    this.rows = v.board.rows.filter((row) => !q || row.name.toLowerCase().includes(q));
    this.page = Math.min(this.page, this.pages - 1);
    const labels: Record<string, string> = {
      seasonText: period(s),
      grade: me.peak ? tierLabel(g) : "-",
      gradeNum: me.peak ? gradeSub(g) : "",
      mp: me.peak ? String(me.mp) : "-",
      rank: me.rank ? me.rank + "名|前 " + percent(v) + "%" : "-名|前 -%",
      page: this.page + 1 + " / " + this.pages,
    };
    u.modal();
    u.draw("ranks", {
      label: (_n, k) => labels[k],
      visible: (n, k) => {
        if (n.name === "TabPage") return (k === "speedPage") === speed;
        if (k === "helpText") return !q && document.activeElement !== this.input;
        if (k === "gradeIcon" || k === "gradeNum") return me.peak > 0;
      },
      image: (_n, k) => (k === "gradeIcon" ? u.c.texture("grade_" + gradeClass(g)) : undefined),
      button: (n, k) => {
        if (k === "leftButton" || k === "rightButton") {
          const left = k === "leftButton";
          return btn(
            left ? "上一页" : "下一页",
            () => this.step(left ? -1 : 1),
            left ? !this.page : this.page >= this.pages - 1,
          );
        }
        if (n.name === "TextButton" && (k === "speedPage" || k === "itemPage")) {
          const race = k === "speedPage";
          return btn(
            race ? "竞速" : "道具",
            () => change(race ? "tierSpeed" : "tierItem"),
            busy,
            race === speed,
          );
        }
      },
      draw: (n, k, r) => {
        if (k === "ridEdit") {
          const input = this.input;
          Object.assign(input.style, {
            position: "absolute",
            left: (r.x / STAGE.width) * 100 + "%",
            top: (r.y / STAGE.height) * 100 + "%",
            width: (r.width / STAGE.width) * 100 + "%",
            height: (r.height / STAGE.height) * 100 + "%",
            color: attr(n, "textColor") ?? "white",
            font: `bold ${(16 * u.c.canvas.clientHeight) / STAGE.height}px "${u.c.shared.fontFamily}"`,
            margin: "0",
            padding: "0",
            border: "none",
            outline: "none",
            background: "transparent",
          });
          return true;
        }
        if (!/^ranking\d$/.test(k)) return;
        const i = Number(k.slice(7)),
          row = this.rows[this.page * 10 + i];
        if (row) {
          const rank = v.board.rows.indexOf(row) + 1,
            g = tierGrade(row.mp);
          const title = this.titles.get(row.kart) ?? "-";
          const fields: Record<string, string> = {
            ranking: String(rank),
            rid: row.name,
            gradeName: tierLabel(g),
            mpNum: String(row.mp),
            kartName: title,
            clubName: row.club || "-",
          };
          for (const child of n.children)
            u.draw(
              "ranks",
              {
                visible: (_n, key) =>
                  key === "rank_bg" ? rank <= 3 : key === "kartInfoButton" ? !!row.kart : undefined,
                image: (_n, key) =>
                  key === "rank_bg" ? u.c.texture("grade_popup_top100_grade" + rank) : undefined,
                label: (_n, key) => fields[key],
                draw: (_n, key, box) => {
                  if (key === "icon") {
                    tag(u, g, box);
                    return true;
                  }
                  if (key === "clubIcon" && row.club) {
                    u.image("clubMark_" + row.mark + "_s", box);
                    u.image("clubFrame_" + row.frame + "_s", box);
                    return true;
                  }
                  if (key === "kartName") u.tooltip(box, title);
                  if (key === "clubName") u.tooltip(box, row.club);
                },
                button: (_n, key) => {
                  if (key === "infoButton") return btn("车手信息 " + row.name, () => detail(row), busy);
                  if (key === "kartInfoButton")
                    return btn("赛车信息 " + title, () => detail(row, true), busy);
                },
              },
              r,
              child,
              k,
            );
        } else if (!this.rows.length && i === 0) {
          u.label(
            named(n, "gradeName"),
            q ? "未找到该车手" : u.string("ranks", "rankListEmpty") || "暂无排名",
            r,
          );
        }
        return true;
      },
    });
  }
}
