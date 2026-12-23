import { ItemIcons, type RewardLike } from "../menus/item-icons";
import type { RewardBox } from "../menus/menus-api";
import { kindIconMarkup } from "../shop/shop-icons";
import { drawFitted, type BmlLibrary } from "../ui/bml-kit";
import type { BrowserAccountSession } from "../account/browser-session";
import {
  beijing,
  dates,
  isOpen,
  levelOf,
  type Action,
  type BattlePlan,
  type Goods,
  type Range,
  type SeasonView,
} from "./api";

export const sections = {
  season: "活动任务",
  pass: "通行证",
  exchange: "繁荣兑换所",
  mix: "道具合成",
  attendance: "每日签到",
  return: "回归任务",
  online: "在线有礼",
  pixel: "娃娃机",
  battle: "战队挑战赛",
  box: "奖励箱",
};
export type Section = keyof typeof sections;
export const node = <T extends keyof HTMLElementTagNameMap>(tag: T, cls = "", value = "") => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (value) el.textContent = value;
  return el;
};
export function button(label: string, click: () => unknown, enabled = true, active = false) {
  const b = node("button", "", label);
  b.type = "button";
  b.disabled = !enabled;
  b.dataset.active = String(active);
  b.onclick = () => void click();
  return b;
}
const meta = (value: string) => node("p", "ks-meta", value);
const highlight = (value: string) => node("strong", "ks-highlight", value);
const row = (...children: HTMLElement[]) => {
  const line = node("div", "ks-row");
  line.append(...children);
  return line;
};
function progress(value: number, goal: number) {
  const p = node("progress");
  p.max = goal;
  p.value = Math.min(value, goal);
  p.setAttribute("aria-label", value + " / " + goal);
  return p;
}
function meter(amount: number) {
  return (amount / 1000).toLocaleString("zh-CN", { maximumFractionDigits: 3 }) + " km";
}
const resetText = (reset: string) => (reset === "daily" ? "每日" : reset === "weekly" ? "每周" : "本期");
const day = 86_400_000;
const iconKind: Record<number, string> = {
  1: "character",
  2: "kart",
  3: "plate",
  8: "headBand",
  9: "goggle",
  11: "balloon",
  16: "pet",
  26: "aura",
  52: "flyingPet",
};
export class RewardArt {
  private readonly icons: ItemIcons;
  private readonly pending = new Map<HTMLElement, RewardLike>();
  private observer?: IntersectionObserver;
  private visible = new Set<HTMLElement>();
  constructor(library: BmlLibrary, session: BrowserAccountSession) {
    this.icons = new ItemIcons(library, session, () => this.draw());
    if (typeof IntersectionObserver !== "undefined")
      this.observer = new IntersectionObserver((entries) => {
        for (const e of entries) {
          const el = e.target as HTMLElement;
          if (e.isIntersecting && this.pending.has(el)) this.visible.add(el);
          else this.visible.delete(el);
        }
        this.draw();
      });
  }
  add(item: RewardLike) {
    const el = node("span", "ks-art");
    el.innerHTML = kindIconMarkup(iconKind[item.category] ?? "etc");
    this.pending.set(el, item);
    if (this.observer) this.observer.observe(el);
    else {
      this.visible.add(el);
      this.draw();
    }
    return el;
  }
  private draw() {
    for (const el of this.visible) {
      const item = this.pending.get(el);
      if (!item) continue;
      const texture = this.icons.icon(item);
      if (!texture) continue;
      const c = node("canvas");
      c.width = 132;
      c.height = 112;
      drawFitted(c.getContext("2d")!, texture, { x: 0, y: 0, width: c.width, height: c.height });
      el.replaceChildren(c);
      this.pending.delete(el);
      this.visible.delete(el);
      this.observer?.unobserve(el);
    }
  }
  clear() {
    this.observer?.disconnect();
    this.pending.clear();
    this.visible.clear();
  }
  dispose() {
    this.clear();
    this.icons.dispose();
  }
}

export interface PanelState {
  section: Section;
  filters: Partial<Record<Section, string>>;
  track: string;
  timeline: string;
  battle?: BattlePlan;
}
type Controls = {
  redraw: () => void;
  submit: (input: Action, question?: string) => void;
  claim: (ids: number[]) => void;
  resume: () => void;
  battle?: (plan: BattlePlan) => void;
  go: (section: Section) => void;
};

export function renderPanel(
  main: HTMLElement,
  art: RewardArt,
  view: SeasonView,
  box: RewardBox | undefined,
  ui: PanelState,
  controls: Controls,
  now: number,
) {
  const { catalog: d, account: a } = view,
    s = a.state;
  const { section } = ui;
  const title = (name: string, desc: string, extra?: HTMLElement) => {
    const row = node("div", "ks-top");
    const t = node("div", "ks-title");
    t.append(node("h2", "", name), meta(desc));
    row.append(t);
    if (extra) row.append(extra);
    main.append(row);
  };
  const status = (r: Range) => (isOpen(r, now) ? "进行中" : r.from > now ? "即将开放" : "已结束");
  const schedule = (r: Range) => status(r) + "  ·  " + dates(r);
  const goods = (g: Goods & RewardLike) => {
    const el = node("span", "ks-good");
    const text = g.name + (g.count > 1 ? " ×" + g.count : "") + (g.days ? " · " + g.days + " 天" : "");
    el.title = text;
    el.append(art.add(g), node("span", "", text));
    return el;
  };
  const loot = (ids: number[], emblem?: number) => {
    const el = node("div", "ks-loot");
    for (const id of ids) for (const g of d.rewards[id]?.items ?? []) el.append(goods(g));
    if (emblem)
      el.append(
        goods({
          category: 0,
          itemId: 0,
          name: (emblem === 8880 ? "熊猫脚印" : "红羊之年") + "徽章",
          emblem,
          count: 1,
        }),
      );
    return el;
  };
  const card = (parent: HTMLElement, style = "") => {
    const c = node("article", "ks-card " + style);
    parent.append(c);
    return c;
  };
  const grid = () => {
    const g = node("div", "ks-list");
    main.append(g);
    return g;
  };
  const action = (label: string, input: Action, ok: boolean, question?: string) => {
    const b = button(label, () => controls.submit(input, question), ok);
    if (ok) b.className = "ks-action";
    return b;
  };
  const tabs = (labels: string[], active: string, choose: (name: string) => void) => {
    const line = node("div", "ks-tabs");
    for (const label of labels)
      line.append(
        button(
          label,
          () => {
            choose(label);
            controls.redraw();
          },
          true,
          active === label,
        ),
      );
    main.append(line);
  };
  const balance = (g: Goods) => a.holdings[g.category + ":" + g.itemId] ?? 0;
  const timeFilter = <T extends Range>(items: T[]) => {
    const labels = ["进行中", "即将开放", "已结束"].filter((label) => items.some((v) => status(v) === label));
    const active = labels.includes(ui.timeline) ? ui.timeline : (labels[0] ?? "");
    if (labels.length > 1) tabs(labels, active, (value) => (ui.timeline = value));
    return items.filter((v) => status(v) === active);
  };
  if (section === "season" || section === "return") {
    const returning = section === "return";
    const tasks = d.tasks.filter((t) => t.group === (returning ? "return" : "event"));
    const complete = tasks.filter((t) => (a.tasks[t.id] ?? 0) >= t.goal).length;
    title(
      sections[section],
      returning ? schedule(d.back) : "完成任务后道具自动送入奖励箱，徽章直接入账。",
      highlight("完成 " + complete + " / " + tasks.length),
    );
    if (returning) {
      const c = card(main, "ks-banner");
      c.append(
        node("h3", "", s.returnAt ? "欢迎回来！  " + beijing(s.returnAt) + " 回归" : "回归条件"),
        meta("离线满 " + d.back.offline + " 天后，在活动期内重新登录。"),
        row(
          highlight("累计登录 " + s.returnDays + " / " + d.back.days + " 天"),
          button("黑妞的约定", () => controls.go("attendance")),
        ),
        progress(s.returnDays, d.back.days),
      );
    }
    const list = timeFilter(tasks),
      g = grid();
    for (const q of list) {
      const value = a.tasks[q.id] ?? 0,
        done = value >= q.goal;
      const c = card(g, done ? "ks-done" : "");
      const locked =
        q.pre && list.some((other) => other.id === q.pre && (a.tasks[other.id] ?? 0) < other.goal);
      c.append(
        row(
          node("h3", "", returning ? "任务 " + String(q.id).padStart(2, "0") : q.name),
          done
            ? highlight("已达成")
            : meta(locked ? "请先完成任务 " + q.pre : resetText(q.reset) + " · " + q.id),
        ),
        node("div", "", q.desc),
        ...(((q.group === "event" && q.kind === 6) || (returning && [7, 8, 9].includes(q.kind))) && !done
          ? [button("前往战队挑战赛", () => controls.go("battle"))]
          : []),
        loot(q.stocks, q.emblem),
        row(
          meta(returning && !s.returnAt ? "待回归" : dates(q)),
          highlight(q.kind === 3 ? meter(value) + " / " + meter(q.goal) : value + " / " + q.goal),
        ),
        progress(value, q.goal),
      );
    }
  } else if (section === "exchange" || section === "mix") {
    const all = d.offers.filter((t) => t.group === section);
    const name = section === "exchange" ? "兑换" : "合成";
    title(
      sections[section],
      name + "成功后请在奖励箱中领取，持有数量只统计背包内道具。",
      highlight(all.length + " 项"),
    );
    const labels = [...new Set(all.map((o) => o.label))];
    const current = ui.filters[section] ?? all.find((o) => isOpen(o, now))?.label ?? labels[0]!;
    tabs(labels, current, (label) => {
      ui.filters[section] = label;
      ui.timeline = "";
    });
    const list = timeFilter(all.filter((t) => t.label === current));
    const g = grid();
    for (const o of list.sort((a, b) => a.order - b.order)) {
      const count = a.usage[o.id] ?? 0,
        limit = o.limit > 0 && count >= o.limit;
      const funded = o.costs.every((cost) => balance(cost) >= cost.count);
      const ok = funded && !limit && isOpen(o, now);
      const c = card(g, ok ? "ks-live" : "");
      c.append(loot(o.stocks), meta(dates(o)));
      for (const cost of o.costs)
        c.append(
          row(
            node("span", "", cost.name + " ×" + cost.count),
            node("span", balance(cost) < cost.count ? "ks-warn" : "ks-highlight", "持有 " + balance(cost)),
          ),
        );
      c.append(
        row(
          meta(o.limit ? resetText(o.reset) + "限购 " + count + " / " + o.limit : "不限次数"),
          action(
            !isOpen(o, now) ? status(o) : limit ? "已达上限" : funded ? name : "材料不足",
            { action: section, key: o.id },
            ok,
            "消耗" +
              o.costs.map((v) => v.name + " ×" + v.count).join("、") +
              "，" +
              name +
              o.stocks.map((k) => d.rewards[k]?.name).join("、") +
              "？",
          ),
        ),
      );
    }
  } else if (section === "pass") {
    const p = d.pass,
      open = isOpen(p, now);
    title(p.name, schedule(p), highlight("第 " + p.id + " 季"));
    const today = Math.floor((now - p.from) / day),
      daily = p.days[Math.min(Math.max(today, 0), p.days.length - 1)] ?? [];
    const banner = card(main, "ks-banner");
    const tickets = a.holdings["23:96"] ?? 0;
    const normal = p.tracks.find((t) => t.kind === "normal")!,
      max = normal.stages.at(-1)!.points;
    const next = normal.stages.find((t) => t.points > s.passPoints);
    const spend = Math.min(tickets, (next?.points ?? max) - s.passPoints);
    banner.append(
      row(
        node("h3", "", "普通 / 高级  " + s.passPoints + " 分   ·   特殊  " + s.specialPoints + " 分"),
        action(
          "升级券 ×" + tickets,
          { action: "level", key: "normal", index: spend },
          open && spend > 0,
          "使用 " + spend + " 张升级券，增加 " + spend + " 积分？",
        ),
      ),
      meta((open ? "今日任务" : "每日任务预览") + "  ·  按顺序完成，每日早上 6 点重置"),
    );
    const quests = node("div", "ks-row");
    daily.forEach((q, i) => {
      const one = node("div", "ks-grow");
      const value = open ? (a.daily[i] ?? 0) : 0;
      one.append(
        meta(q.desc + "  +" + q.points + " 分"),
        row(progress(value, q.goal), highlight(value + " / " + q.goal)),
      );
      quests.append(one);
    });
    banner.append(quests);
    const names: Record<string, string> = { normal: "普通", premium: "高级", special: "特殊" };
    const track = p.tracks.find((t) => t.kind === ui.track) ?? normal;
    tabs(
      p.tracks.map((t) => names[t.kind]!),
      names[track.kind]!,
      (name) => (ui.track = p.tracks.find((t) => names[t.kind] === name)!.kind),
    );
    const special = track.kind === "special",
      owned = track === normal || (special ? s.special : s.premium);
    const points = special ? s.specialPoints : s.passPoints;
    const level = levelOf(track, points);
    const bar = row(highlight("等级 " + level + " / " + track.stages.length + "   ·   " + points + " 积分"));
    if (!owned) {
      const price = (a.holdings["23:" + track.item] ?? 0) > 0 ? 0 : track.price;
      const allowed = !special || (s.premium && s.passPoints >= max);
      const cost = price ? price + " 电池" : "激活券 ×1";
      bar.append(
        action(
          allowed ? "激活  ·  " + cost : "高级满级后可激活",
          { action: "activate", key: track.kind, price },
          open && allowed && a.wallet.coupon >= price,
          "消耗 " + cost + " 激活" + names[track.kind] + "通行证？",
        ),
      );
    }
    main.append(bar);
    if (special) main.append(meta("特殊通行证从激活后开始独立累计每日任务积分。"));
    const g = grid();
    for (const stage of track.stages) {
      const taken = s.claimed["pass." + track.kind + "." + stage.level];
      const claim = open && owned && !taken && level >= stage.level;
      const c = card(g, taken ? "ks-done" : claim ? "ks-live" : "");
      c.append(
        row(node("h3", "", "等级 " + stage.level), highlight(stage.points + " 分")),
        loot(stage.stocks),
        action(
          taken ? "已领取" : !open ? status(p) : !owned ? "未激活" : claim ? "领取" : "未解锁",
          { action: "pass", key: track.kind, index: stage.level },
          claim,
        ),
      );
    }
  } else if (section === "attendance") {
    const t = d.attend,
      today = s.lastVisit >= a.day;
    const can = isOpen(t, now) && !today && s.attendance < t.stages.length;
    title(
      "任务签到 · 第 " + t.id + " 期",
      schedule(t),
      action(
        today ? "今日已签到" : s.attendance >= t.stages.length ? "签到完成" : "今日签到",
        { action: "attend" },
        can,
      ),
    );
    const distance = s.progress["distance." + a.day] ?? 0;
    const goal = t.goals[Math.max(0, s.attendance - 1)] ?? 0;
    const banner = card(main, "ks-banner");
    banner.append(
      row(
        node("h3", "", "已签到 " + s.attendance + " / " + t.stages.length + " 次"),
        highlight("今日多人里程 " + meter(distance)),
      ),
    );
    if (goal)
      banner.append(
        meta("签到当天完成 " + meter(goal) + " 多人里程，下次签到额外领取升级奖励。"),
        progress(distance, goal),
      );
    const lastGoal = t.goals[s.attendance - 1];
    if (can && lastGoal && (s.progress["distance." + s.lastVisit] ?? 0) >= lastGoal)
      banner.append(highlight("本次签到奖励已升级"));
    const g = grid();
    for (const r of t.stages) {
      const c = card(g, r.level <= s.attendance ? "ks-done" : r.level === s.attendance + 1 ? "ks-live" : "");
      c.append(
        row(node("h3", "", "第 " + r.level + " 次"), meta(r.level <= s.attendance ? "已签到" : "")),
        loot(r.stocks),
      );
      if (r.level > 1 && r.upgrade?.length) c.append(meta("升级奖励"), loot(r.upgrade));
    }
    for (const promise of d.promises) {
      const active = promise.target === "return" ? !!s.returnAt : isOpen(promise, a.createdAt);
      if (!active && s.promiseTarget !== promise.target) continue;
      title("黑妞的约定 · " + (promise.target === "return" ? "回归" : "新手"), schedule(promise));
      const choices = grid();
      for (const plan of promise.choices) {
        const n = plan.stages.length;
        if (s.promiseDays && (s.promiseDays !== n || s.promiseTarget !== promise.target)) continue;
        const c = card(choices);
        c.append(node("h3", "", plan.days + " 天内累计签到 " + n + " 次"));
        const signed = s.claimed["promise." + a.day];
        const end = Math.floor((s.promiseAt + 28800000) / day) * day - 28800000 + plan.days * day;
        if (s.promiseDays) {
          c.append(
            meta("已签到 " + s.promiseCount + " 次，截止 " + beijing(Math.min(promise.until || end, end))),
            action(
              signed ? "今天已履约" : s.promiseCount >= n ? "约定完成" : now >= end ? "已结束" : "履行约定",
              { action: "checkin" },
              !signed && isOpen(promise, now) && now < end && s.promiseCount < n,
            ),
          );
        } else
          c.append(
            action(
              "选择 " + n + " 次约定",
              { action: "promise", index: n },
              isOpen(promise, now),
              "选择在 " + plan.days + " 天内签到 " + n + " 次？确认后本期无法更换约定。",
            ),
          );
        for (const st of plan.stages)
          c.append(row(meta("第 " + st.level + " 次"), loot([...st.stocks, ...(st.upgrade ?? [])])));
      }
    }
  } else if (section === "online") {
    title("在线有礼", "北京时间，每次领取后可继续累计。");
    const hh = (v: number) =>
      String(Math.floor(v / 60)).padStart(2, "0") + ":" + String(v % 60).padStart(2, "0");
    for (const event of [...d.online].reverse()) {
      const elapsed = s.online[event.id] ?? 0,
        count = s.onlineClaims[event.id] ?? 0,
        goal = event.minutes * 60000;
      const can = isOpen(event, now) && elapsed >= (count + 1) * goal;
      const c = card(main, "ks-banner");
      c.append(
        row(node("h3", "", event.title), meta(schedule(event))),
        meta(
          "每日 " + hh(event.start) + " – " + hh(event.end) + "  ·  每 " + event.minutes + " 分钟可领一次",
        ),
        loot(event.stocks),
        progress(elapsed - count * goal, goal),
        row(
          highlight(
            "已领 " + count + " 次  ·  当前 " + Math.floor((elapsed - count * goal) / 60000) + " 分钟",
          ),
          action("领取", { action: "online", index: event.id }, can),
        ),
      );
    }
    const j = d.jackpot;
    title(
      "天降财神",
      schedule(j),
      highlight(
        a.jackpot === -1
          ? "今天未参与"
          : a.jackpot === 0
            ? "已参与 · 待开奖"
            : a.jackpot <= j.winners
              ? "恭喜中奖"
              : "今日已开奖",
      ),
    );
    main.append(
      meta("每日 " + hh(j.start) + " 至 " + hh(j.end) + " 登录在线自动参与，结束时开奖，奖励发往奖励箱。"),
    );
    const g = grid();
    card(g).append(node("h3", "", "参与奖励"), loot(j.all));
    card(g, "ks-live").append(node("h3", "", "幸运大奖 · 每日 " + j.winners + " 名"), loot(j.stocks));
  } else if (section === "battle") {
    const c = d.campaign;
    const plan = (ui.battle ??= {
      team: isOpen(c, now) ? c.id : c.teams[0]!.id,
      track: c.courses[0]!.id,
      difficulty: 1,
    });
    const team = c.teams.find((v) => v.id === plan.team)!;
    const course = c.courses.find((v) => v.id === plan.track)!;
    const bp = s.battlePoints ?? 0;
    const level = Math.min(c.thresholds.length, c.thresholds.filter((n) => bp >= n).length + 1);
    title(
      "战队挑战赛",
      "4 对 4 道具赛 · 第一名所属的队伍获胜，冲线后记录完赛。",
      highlight("战斗等级 " + level + "  ·  " + bp + " 积分"),
    );
    const stage = card(main, "ks-banner");
    const target = d.tasks.find((q) => q.id === 2195);
    const start = button("开始挑战", () => controls.battle?.({ ...plan }), isOpen(team, now));
    start.className = "ks-action";
    stage.append(
      row(node("h3", "", team.title), highlight(course.title + " · " + course.laps + " 圈"), start),
      row(
        node("span", "", "蓝队  你、宝宝、皮蛋、黑妞"),
        meta(
          "完赛 " +
            (s.progress["campaign.finished"] ?? 0) +
            " 回 · 胜 " +
            (s.progress["campaign.won"] ?? 0) +
            " 回",
        ),
      ),
      node("span", "", "红队  " + team.riders.map((r) => r.name).join("、")),
    );
    if (team.from || team.until) stage.append(meta(schedule(team)));
    if (target && target.target === team.id)
      stage.append(
        row(meta(target.desc), highlight((a.tasks[target.id] ?? 0) + " / " + target.goal)),
        meta(schedule(target)),
        loot(target.stocks),
      );
    const difficulties = ["简单", "普通", "困难"];
    tabs(
      difficulties,
      difficulties[plan.difficulty]!,
      (name) => (plan.difficulty = difficulties.indexOf(name)),
    );
    const options = (label: string, children: HTMLElement[]) => {
      const group = node("div", "ks-season-tools");
      group.append(node("strong", "", label), ...children);
      main.append(group);
    };
    options(
      "赛道",
      c.courses.map((t) =>
        button(
          t.title,
          () => {
            plan.track = t.id;
            controls.redraw();
          },
          true,
          plan.track === t.id,
        ),
      ),
    );
    options(
      "战队",
      [...c.teams]
        .sort((a, b) => Number(b.id === c.id) - Number(a.id === c.id))
        .map((t) =>
          button(
            t.title + (isOpen(t, now) ? "" : " · " + status(t)),
            () => {
              plan.team = t.id;
              controls.redraw();
            },
            true,
            t.id === team.id,
          ),
        ),
    );
  } else if (section === "pixel") {
    const p = d.pixel;
    title("像素娃娃机", schedule(p), highlight("最佳 " + (s.progress.pixelBest ?? 0) + " 分"));
    const c = card(main, "ks-banner");
    c.append(
      node("h3", "", "每局 45 秒 · " + p.cost.name + " ×" + p.cost.count + "  ·  持有 " + balance(p.cost)),
      meta("左右键移动，↓ 或空格抓取。夹爪需要 0.4 秒落下，礼盒换位前看准时机。每局只发放达到的最高档奖励。"),
    );
    const line = node("div", "ks-season-tools");
    if (s.pixel && now < s.pixel.end + 90000)
      line.append(button(now < s.pixel.end ? "继续游戏" : "继续结算", controls.resume));
    else
      for (const [i, name] of ["简单 ×1", "普通 ×1.5", "困难 ×2"].entries()) {
        line.append(
          action(
            name,
            { action: "pixelStart", index: i + 1 },
            isOpen(p, now) && balance(p.cost) >= p.cost.count,
            "消耗 " + p.cost.name + " ×" + p.cost.count + " 开始" + name + "？离开页面倒计时仍继续。",
          ),
        );
      }
    c.append(line);
    const g = grid();
    for (const st of p.stages) card(g).append(highlight(st.points + " 分"), loot(st.stocks));
  } else {
    const all = box?.entries ?? [],
      page = all.slice(0, box?.page ?? 0);
    title(
      "奖励箱",
      box ? "共 " + all.length + " 件，奖励保留 " + box.days + " 天。" : "读取奖励箱失败，请刷新后重试。",
      button("领取前 " + page.length + " 件", () => controls.claim(page.map((e) => e.id)), page.length > 0),
    );
    if (box && !all.length)
      card(main, "ks-banner").append(
        node("h3", "", "奖励已全部领取"),
        meta("可以返回活动任务查看下一份奖励。"),
      );
    const g = grid();
    for (const entry of all) {
      const c = card(g);
      c.append(
        meta(entry.message),
        goods(entry),
        row(
          meta(beijing(entry.expiresAt) + " 到期"),
          button("领取", () => controls.claim([entry.id])),
        ),
      );
    }
  }
}
