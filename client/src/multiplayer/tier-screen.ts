import { activeBrowserSession } from "../account/account-runtime";
import { dates, seasonError, type Reward } from "../season/api";
import { action, competitionPanel, el, row, stat } from "../season/competition-panel";
import { formatMultiplayerError } from "./errors";
import { currentEquipmentField, requestWithOwnedEquipment, type LobbyControllerHost } from "./lobby-actions";
import {
  tierGrade,
  tierLabel,
  tierMapLevel,
  tierName,
  tierSeason,
  tiers,
  type TierMode,
  type TierQueue,
} from "./tier-rules";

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
type Board = {
  now: number;
  id: number;
  open: boolean;
  eligible: boolean;
  score: Score;
  rows: { name: string; mp: number; peak: number; wins: number; me: boolean }[];
};
type View = {
  board: Board;
  prizes: {
    rewards: Record<number, Reward>;
    prizes: Record<
      number,
      { levels: { grade: number; stock: number; reach: number }[]; ranks: { rank: number; stock: number }[] }
    >;
  };
};
type MatchState = Extract<TierQueue, { waiting: true }>;

export function mountTier(
  root: HTMLElement,
  host: LobbyControllerHost,
  initial: TierMode,
  closed: () => void,
  reason?: string,
) {
  const session = activeBrowserSession();
  if (!session) throw Error("登录后可参加等级赛");
  let mode = initial;
  let season = tierSeason(mode, Date.now());
  let state: View | undefined;
  let page: "board" | "rewards" | "tracks" = "board";
  let disposed = false,
    busy = false,
    waiting: MatchState | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let serverNow = Date.now();
  let recovering = false;
  let epoch = 0;
  const panel = competitionPanel(root, "个人等级赛", () => {
    if (!busy && !waiting && !recovering) dispose();
  });
  const { body, nav, footer, message, status } = panel;
  function dispose() {
    if (disposed) return;
    disposed = true;
    clearTimeout(timer);
    panel.dispose();
    if (!host.disposed) {
      host.busy = false;
      host.render();
    }
    closed();
  }
  function current() {
    if (disposed) return false;
    if (host.disposed || host.state.room || !host.connected || session !== activeBrowserSession()) {
      dispose();
      return false;
    }
    return true;
  }
  function showRank(v: View) {
    const wrap = el("div", "card");
    wrap.append(el("h3", "", "赛季排行榜 · 前 100 名"), row("head", "名次", "车手", "段位", "积分"));
    if (!v.board.rows.length)
      wrap.append(el("p", "hint", "还没有车手完成定级。完成 5 场并至少完赛一次后上榜。"));
    for (const [i, r] of v.board.rows.entries()) {
      wrap.append(row(r.me ? "me" : "", i + 1, r.name, tierLabel(tierGrade(r.mp)), r.mp));
    }
    return wrap;
  }
  function showPrizes(v: View) {
    const table = v.prizes.prizes[season.id]!;
    const wrap = el("div", "card");
    const name = (id: number, detail = false) => {
      const reward = v.prizes.rewards[id]!;
      const goods = reward.items
        .map((i) => i.name + " × " + i.count + (i.days ? " · " + i.days + " 天" : ""))
        .join("、");
      const label = el("span", "", detail ? goods : reward.name);
      label.title = goods;
      return label;
    };
    wrap.append(el("h3", "", "最终排名奖励"));
    let start = 1;
    for (const r of table.ranks) {
      wrap.append(
        row(
          "two",
          start === r.rank ? "第 " + start + " 名" : start + " – " + r.rank + " 名",
          name(r.stock, true),
        ),
      );
      start = r.rank + 1;
    }
    wrap.append(
      el("h3", "card", "段位奖励"),
      el("p", "hint", "定级后首次达到各档时自动发到奖励箱。赛季结束后按最高段位领取一档。"),
      row("head prize", "段位", "达成奖励", "赛季奖励"),
    );
    for (const r of table.levels) {
      wrap.append(
        row(
          v.board.score.peak && tierGrade(v.board.score.peak) === r.grade ? "prize me" : "prize",
          tierLabel(r.grade),
          name(r.reach),
          name(r.stock, true),
        ),
      );
    }
    return wrap;
  }
  function showTracks(mp: number) {
    const list = el("div", "card"),
      lvl = tierMapLevel(mp),
      tracks = tiers.games[mode].levels;
    list.append(
      el("h3", "", "等级赛随机赛道"),
      el("p", "hint", "每场按 8 位车手的平均积分确定赛道档位，服务器从已开放的赛道中随机抽取。"),
    );
    const library = (
      host.options as {
        library?: {
          trackMetadata?(
            id: string,
          ): Promise<{ cnTitle?: string; name?: string; title?: string } | undefined>;
        };
      }
    ).library;
    for (const [index, ids] of tracks.entries()) {
      const group = el("details", "card");
      group.open = index === lvl - 1;
      group.append(
        el(
          "summary",
          "",
          "第 " + (index + 1) + " 档  ·  " + ids.length + " 张" + (group.open ? "  ·  当前积分" : ""),
        ),
      );
      const lines = ids.map((id) => el("p", "hint", id));
      group.append(...lines);
      list.append(group);
      if (library?.trackMetadata)
        ids.forEach((id, i) => {
          void Promise.resolve(library.trackMetadata!(id))
            .then((m) => {
              const name = m?.cnTitle || m?.name || m?.title;
              if (name) lines[i]!.textContent = name;
            })
            .catch(() => undefined);
        });
    }
    return list;
  }
  function draw() {
    if (!current()) return;
    const locked = busy || !!waiting || recovering;
    panel.close.disabled = locked;
    nav.replaceChildren(
      ...(["tierSpeed", "tierItem"] as const).map((k) =>
        action(
          tierName(k),
          () => {
            mode = k;
            season = tierSeason(k, serverNow);
            page = "board";
            void read();
          },
          mode === k ? "on" : "",
          locked,
        ),
      ),
    );
    const seasons = tiers.seasons.filter((s) => s.mode === mode);
    const bar = el("div", "strip");
    for (const s of seasons)
      bar.append(
        action(
          "第 " + s.id + " 季",
          () => {
            season = s;
            void read();
          },
          season.id === s.id ? "on" : "",
          locked,
        ),
      );
    bar.append(el("span", "hint", "北京时间 · 每日 10:00 至 23:59"));
    body.replaceChildren(bar);
    footer.replaceChildren(status);
    if (!state || state.board.id !== season.id) {
      body.append(el("p", "card", busy ? "正在读取赛季信息…" : "暂时无法读取赛季数据。"));
      if (!busy) footer.append(action("重试", () => read()));
      return;
    }
    const { board } = state;
    const me = board.score;
    const split = el("div", "split"),
      left = el("div"),
      right = el("div");
    split.append(left, right);
    body.append(split);
    const card = el("div", "card hero");
    const rating = me.peak ? tierLabel(tierGrade(me.mp)) : "定级 " + Math.min(me.games, 5) + " / 5";
    card.append(
      el("p", "", tierName(mode) + "  ·  第 " + season.id + " 季"),
      el("b", "", rating),
      el("p", "", me.mp + " MP" + (me.games ? "   上局 " + (me.delta > 0 ? "+" : "") + me.delta : "")),
    );
    const facts = el("div", "facts");
    facts.append(
      stat("排名", me.rank || "—"),
      stat("最高段位", me.peak ? tierLabel(tierGrade(me.peak)) : "—"),
      stat("完赛", me.finishes + "/" + me.games),
      stat("冠军", me.wins),
    );
    card.append(facts);
    left.append(card);
    if (waiting) {
      const queue = el("div", "wait"),
        slots = el("div", "slots");
      for (let i = 0; i < 8; i++) slots.append(el("i", i < waiting.count ? "on" : ""));
      queue.append(
        el(
          "h3",
          "",
          "正在匹配  " + waiting.count + " / 8    ·    " + Math.floor(waiting.elapsedMs / 1000) + " 秒",
        ),
        slots,
      );
      left.append(queue);
    }
    const schedule = el("div", "card");
    schedule.append(
      el(
        "h3",
        "",
        board.open
          ? "赛季进行中"
          : board.now < season.from
            ? "尚未开始"
            : board.now >= season.until
              ? "赛季已结束"
              : "当前休赛",
      ),
      el("p", "hint", "比赛  " + dates(season)),
      el("p", "hint", "领奖  " + dates(season.reward)),
      el("p", "hint", "仅限 8 位登录车手。每 10 秒扩大匹配范围。满员后将自动开始，未完赛会扣分。"),
    );
    left.append(schedule);
    const tabs = el("div", "strip");
    tabs.style.marginTop = ".85em";
    for (const [id, label] of [
      ["board", "排行榜"],
      ["rewards", "奖励一览"],
      ["tracks", "赛道池"],
    ] as const)
      tabs.append(
        action(
          label,
          () => {
            page = id;
            draw();
          },
          id === page ? "on" : "",
        ),
      );
    left.append(tabs);
    right.append(
      page === "board" ? showRank(state) : page === "tracks" ? showTracks(me.mp) : showPrizes(state),
    );
    if (waiting || recovering) footer.append(action("取消匹配", () => cancel(), "stop", busy));
    else {
      footer.append(action("刷新", () => read(), "", busy));
      if (board.eligible || me.claimed)
        footer.append(
          action(me.claimed ? "已领取" : "领取赛季奖励", () => claim(), "go", busy || me.claimed),
        );
      else
        footer.append(action(board.open ? "开始匹配" : "暂未开放", () => join(), "go", busy || !board.open));
    }
  }
  async function read(sync = false, notice = "") {
    const seq = ++epoch;
    busy = true;
    draw();
    try {
      const x = (await session!.requestJson("/api/tier?season=" + season.id)) as View;
      if (!current() || seq !== epoch) return;
      if (x?.board?.id !== season.id || !x.prizes?.prizes?.[season.id] || !Array.isArray(x.board.rows))
        throw Error("invalid tier");
      serverNow = x.board.now;
      if (sync && tierSeason(mode, serverNow).id !== season.id) {
        season = tierSeason(mode, serverNow);
        return void read(false, notice);
      }
      state = x;
      message(
        notice ||
          (reason
            ? formatMultiplayerError(Error(reason))
            : x.board.eligible
              ? "赛季奖励可领取，领取后请到奖励箱查看。"
              : "定级赛共 5 场，赛季奖励按最高段位发放。"),
        !!reason,
      );
      reason = undefined;
    } catch (e) {
      if (current() && seq === epoch) message(seasonError(e), true);
    } finally {
      if (seq === epoch) {
        busy = false;
        draw();
      }
    }
  }
  async function claim() {
    if (busy || waiting || !state?.board.eligible) return;
    busy = true;
    draw();
    try {
      await session!.requestJson("/api/tier/claim", {
        method: "POST",
        body: JSON.stringify({ season: season.id }),
      });
      if (current()) await read(false, "已发放至奖励箱。");
    } catch (e) {
      message(seasonError(e), true);
    } finally {
      busy = false;
      draw();
    }
  }
  function poll() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!current() || (!waiting && !recovering) || busy) return;
      const serial = epoch;

      try {
        const response = await host.client.request({ type: "tier-status" });
        if (current() && serial === epoch) accept(response);
      } catch {
        if (current() && serial === epoch) {
          message("正在恢复匹配状态…", true);
          poll();
        }
      }
    }, 1000);
  }
  function accept(reply: unknown) {
    if (!current()) return;
    const q = reply as TierQueue | { type: "room" };
    if (q.type === "room") {
      host.receive(reply);
      return;
    }
    if (q.type !== "tier-queue") throw Error("TIER_LOBBY_REQUIRED");
    recovering = false;
    if (q.waiting) {
      const refresh = !!waiting && q.season === waiting.season;
      waiting = q;
      if (refresh && !busy) {
        const title = body.querySelector(".wait h3");
        if (title) {
          title.textContent =
            "正在匹配  " + q.count + " / 8    ·    " + Math.floor(q.elapsedMs / 1000) + " 秒";
          body.querySelectorAll(".slots i").forEach((v, i) => v.classList.toggle("on", i < q.count));
          message("满 8 人自动开赛，请勿离开大厅。");
          poll();
          return;
        }
      }
      message("满 8 人自动开赛，请勿离开大厅。");
      poll();
    } else {
      waiting = undefined;
      message(q.code ? formatMultiplayerError(Error(q.code)) : "已取消匹配。", !!q.code);
    }
    draw();
  }
  async function join() {
    if (busy || waiting || !current() || !state?.board.open) return;
    ++epoch;
    busy = true;
    draw();
    message("正在加入匹配…");
    try {
      accept(
        await requestWithOwnedEquipment(host, {
          type: "tier-join",
          season: season.id,
          ...currentEquipmentField(host.options),
        }),
      );
    } catch (e) {
      if (current()) {
        message(formatMultiplayerError(e), true);
        if (e instanceof Error && !/^[A-Z_]+$/.test(e.message)) {
          try {
            accept(await host.client.request({ type: "tier-cancel" }));
          } catch {
            recovering = true;
            message("连接中断，正在核对排队状态。", true);
            poll();
          }
        }
      }
    } finally {
      busy = false;
      draw();
    }
  }
  async function cancel() {
    if (!current() || (!waiting && !recovering) || busy) return;
    clearTimeout(timer);
    ++epoch;
    busy = true;
    draw();
    try {
      accept(await host.client.request({ type: "tier-cancel" }));
    } catch (e) {
      if (current()) {
        message(formatMultiplayerError(e), true);
        poll();
      }
    } finally {
      busy = false;
      draw();
    }
  }
  host.busy = true;
  host.render();
  void read(true);
  return { dispose };
}
