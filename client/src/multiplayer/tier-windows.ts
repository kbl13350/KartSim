import {
  attr,
  btn,
  goodsText,
  inside,
  named,
  offset,
  STAGE,
  type BmlHooks,
  type Node,
  type Original,
  type Rect,
} from "../season/original";
import { beijing, type Goods, type Reward } from "../season/api";
import {
  tierChannel,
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
  main: "stage_/mainMenu/mq_window@zz",
  info: "stage_/mainMenu/mqMpInfo@zz",
  close: "stage_/common/defaultCloseButton",
  ranks: "dialog2_/tierMatchingTopRank/tierMatchingTopRank@zz",
  rewards: "dialog2_/tierMatchingRewardInfo/tierMatchingRewardInfo@zz",
  result: "dialog2_/tierMatchingResultReward/tierMatchingResultReward@zz",
  queue: "stage_/mqTierMatchingReady/stage_window@zz",
  track: "dialog2_/selectTrackEx/tierMatchingTrackThumbCard@zz",
};
export const lobbyFolders = [
  "stage_/mainMenu",
  "zeta_/cn/stage/mainMenu",
  "stage_/mainMenu/clubRace",
  "stage_/mainMenu/rotationMode",
  "stage_/common/rotationMode",
  "stage_/common/rotationMode/modeButton",
];
export const tierFolders = [
  ...lobbyFolders,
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
function gradeHooks(u: Original, me: Score, page: "info" | "queue"): BmlHooks {
  const g = tierGrade(me.mp),
    key = gradeTexture(g),
    ranked = me.peak > 0;
  return {
    visible: (_n, k) => {
      // The queue template puts the placement count at the same position
      // as the unranked artwork. The lobby has two distinct slots.
      if (k === "currPTCount") return !ranked && (page === "info" || me.games > 0);
      if (k === "placementTestText") return !ranked && me.games > 0;
      if (k === "noneAttendText") return false;
      if (k === "currTierNoGameCountImageText") return !ranked && !me.games;
      if (k === "currTierNoGameCountImageBar") return page === "queue" && !ranked && !me.games;
      if (k === "currTierImageText" || k === "currTierImageText2") return ranked && g > 1;
      if (k === "currTierImageText3") return ranked && g === 1;
      if (k.startsWith("curMp_")) return ranked && k === "curMp_" + gradeClass(g);
    },
    draw: (_n, k, r) => {
      if ((k === "currTierIcon" || k === "mpGradeTag") && ranked) {
        tag(u, g, r, true);
        return true;
      }
    },
    image: (_n, k) => {
      if (k === "currTierImageText" || k === "currTierImageText3") return u.c.texture(key + "cnText");
      if (k === "currTierImageText2") return u.c.texture(gradeSub(g));
      if (k === "currTierNoGameCountImageText") return u.c.texture("등급없음_cn@zz");
    },
    label: (_n, k) => {
      if (k === "currentCount") return String(Math.min(me.games, tiers.formula.PT.count));
      if (k === "targetCount") return String(tiers.formula.PT.count);
      if (k.startsWith("curMp_")) return String(me.mp);
    },
  };
}
type TierActions = {
  join(): void;
  cancel(): void;
  previous(): void;
  rank(): void;
  practice(): void;
  garage(): void;
  help(): void;
  claim(): void;
};
export function drawInfo(
  u: Original,
  v: TierView,
  s: TierSeason,
  right: Rect,
  a: TierActions,
  busy: boolean,
  practice?: TrackPool,
) {
  const { score: me, now } = v.board,
    levels = v.prizes.prizes[s.id]!.levels;
  const grade = me.peak ? tierGrade(me.peak) : 0;
  const current = (grade && levels[grade - 1]) || undefined,
    next = levels[grade ? Math.max(0, grade - 2) : levels.length - 1]!;
  const prizes = (id: number | undefined) => (id ? v.prizes.rewards[id]?.items : undefined);
  const byKey = (k: string) => {
    const m = /^(next|cur|achieve)Item(?:Final)?_(?:num|bg)(\d*)$/.exec(k);
    return (
      m && prizes(m[1] === "cur" ? current?.stock : m[1] === "next" ? next.stock : next.reach)?.[Number(m[2])]
    );
  };
  const g = gradeHooks(u, me, "info"),
    end = now >= s.until;
  const days = Math.max(0, Math.ceil((s.until - now) / 86400000));
  const labels: Record<string, string> = {
    rankLabel: u.string("info", end ? "finalMpRank" : "curMpRank") || (end ? "最终排名" : "预计排名"),
    rankInfo: me.rank ? me.rank + "名(-)" : u.string("info", "mpRankInfoNone") || "-名(-)",
    percentInfo: "前 " + percent(v) + "%",
    seasonText:
      beijing(s.from).slice(0, 10) +
      " ~ " +
      beijing(s.until - 1).slice(0, 10) +
      (now >= s.from
        ? u.string("info", days <= 5 ? "mpDdayFive" : "mpDday").replace("%d", String(days))
        : ""),
    seasonTimeText: "开启时间: 每日 " + s.dailyHour + ":00 ~ 23:59",
    rewardTimeText: "赛季结束奖励发放时间: " + beijing(s.reward.from) + " ~ " + beijing(s.reward.until - 1),
    nextGradeText: tierLabel(next.grade),
    curGradeText: grade ? tierLabel(grade) : "-",
    nextAchieveGradeText: tierLabel(next.grade),
  };
  u.draw(
    "info",
    {
      visible: (n, k) => {
        if (k === "mpPractice") return false;
        if (k === "inSeason" || k === "outSeason") return (k === "outSeason") === end;
        if (k === "mpReward" || k === "mpReward_final") return (k === "mpReward_final") === (grade === 1);
        if (k === "curGrade" && !grade) return false;
        return g.visible?.(n, k);
      },
      label: (n, k) => {
        const i = byKey(k);
        if (i) return String(i.count);
        return labels[k] ?? g.label?.(n, k);
      },
      button: (_n, k) => {
        if (practice) return;
        if (k === "top100") return btn("前100名", a.rank, busy);
        if (k === "inSeason" || k === "outSeason") return btn("切换赛季", a.previous, busy);
        if (k === "mpReward" || k === "mpReward_final")
          return btn(
            v.board.eligible ? "领取赛季奖励" : "等级赛奖励一览",
            v.board.eligible ? a.claim : a.help,
            busy,
          );
      },
      after: (_n, k, r) => {
        const i = byKey(k);
        if (i && k.includes("_bg")) u.item(i, r);
      },
      draw: g.draw,
      image: (n, k) => {
        if (k === "curGrade" && grade) return u.c.texture(gradeTexture(grade));
        if (k === "nextGrade" || k === "nextAchieveGrade") return u.c.texture(gradeTexture(next.grade));
        return g.image?.(n, k);
      },
    },
    right,
  );
  if (practice) practice.draw(u, right);
  const controls: Record<string, ReturnType<typeof btn>> = {
    quickJoin_tier: v.board.eligible
      ? btn("领取赛季奖励", a.claim, busy)
      : btn("开始匹配", a.join, busy || !v.board.open),
    myItem_tier: btn("我的道具", a.garage, busy),
    mpHelp: btn("等级赛奖励一览", a.help, busy),
    tierPractice: btn("赛道练习", a.practice, busy, !!practice),
  };
  const menu = named(u.root("main"), "rightMenu");
  for (const [key, b] of Object.entries(controls))
    u.draw("main", { visible: () => true, button: () => b }, right, named(menu, key));
}

export function drawQueue(
  u: Original,
  v: TierView,
  mode: TierMode,
  count: number,
  elapsed: number,
  cancel: () => void,
  busy: boolean,
) {
  const g = gradeHooks(u, v.board.score, "queue");
  const labels: Record<string, string> = {
    gameType: tierName(mode),
    out_trackName: "随机赛道",
    gameSpeed: "",
    roomName: tierName(mode),
    sessionStateStr: "等待中",
    topLabel: "目前分数",
    bottomLabel: "目前等级",
    matching: "正在匹配",
    dotdotdot: ". ".repeat(1 + (elapsed % 3)),
  };
  u.draw("queue", {
    visible: (n, k) => {
      if (k === "bgImage" || attr(n, "image") === "Bg_TierMatching") return true;
      if (
        [
          "trackTheme",
          "recordingError",
          "복불복공지",
          "readyButtonCont",
          "teamReadyButtonCont",
          "chat",
          "채팅",
          "leftBg",
          "rightBg",
        ].includes(k) ||
        /^rider\d|^그랑프리/.test(k)
      )
        return false;
      return g.visible?.(n, k);
    },
    label: (n, k) => labels[k] ?? g.label?.(n, k),
    image: g.image,
    draw: (n, k, r) => {
      if (k === "트랙카드") {
        u.image("allRandom@zz", r);
        return true;
      }
      if (k === "matching") {
        u.label(
          n,
          "正在匹配" + ".".repeat(1 + (elapsed % 3)) + "    " + count + " / 8    " + elapsed + "秒",
          offset(r, -200, -8, 410, 42),
        );
        return true;
      }
      if (k === "dotdotdot") return true;
      return g.draw?.(n, k, r);
    },
    button: (_n, k) => (k === "goBackButton" ? btn("取消匹配", cancel, busy) : undefined),
  });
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
    return Math.max(0, Math.ceil(this.ids.length / 3) - 2);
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
  draw(u: Original, right: Rect) {
    u.draw(
      "info",
      {
        visible: (n, k) => {
          if (k === "mpPractice") return true;
          if (k === "thumbListBar") return this.max > 0;
          if (n.name === "TabPage" && k.startsWith("grade_")) return k === "grade_" + this.level;
        },
        button: (n, k) => {
          if (n.name === "ImageButton" && k.startsWith("grade_")) {
            const i = Number(k.slice(6));
            return btn(
              ["黄铜", "白银", "黄金", "铂金", "钻石", "王者"][i]!,
              () => {
                this.level = i;
                this.top = 0;
                u.render();
              },
              false,
              this.level === i,
            );
          }
        },
        label: (_n, k) => (k === "trackNum" ? String(this.ids.length) : undefined),
        draw: (_n, k, r) => {
          // The release places these strings with hard-coded blank spaces for its
          // own font. Flow the same phrases from the BML in the embedded font.
          const text = attr(_n, "text");
          if (text?.startsWith("等级包含")) {
            const words = text.trim().split(/\s+/);
            u.label(_n, words[0]!, r);
            u.label(_n, words[1]!, offset(r, 145, 0));
            u.label(_n, words[2]!, offset(r, 368, 0));
            return true;
          }
          if (text?.startsWith("个 ") && text.includes("点击下列")) {
            const words = text.split(/\s+/);
            u.label(_n, words[0]!, r);
            u.label(_n, words[1]!, offset(r, 90, 0));
            return true;
          }
          if (k === "thumbListBar") {
            u.scroll(r, this.top, this.max, 2, (t) => {
              this.top = t;
              u.render();
            });
            return true;
          }
          if (k !== "thumbList") return;
          for (const [i, id] of this.ids.slice(3 * this.top, 3 * this.top + 6).entries()) {
            const { card, difficulty } = this.load(u, id),
              box = offset(r, (i % 3) * 234, Math.floor(i / 3) * 170, 232, 168);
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
          return true;
        },
      },
      right,
      named(u.root("info"), "mpPractice"),
    );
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
