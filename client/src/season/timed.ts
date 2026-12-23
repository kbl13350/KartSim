import { dates, isOpen } from "./api";
import { attr, btn, goodsText, offset, STAGE, type Rect } from "./original";
import type { PageFactory } from "./window";

const two = (v: number) => String(v).padStart(2, "0");
const time = (minutes: number) => two(Math.floor(minutes / 60)) + ":" + two(minutes % 60);
const dayTime = (minute: number) => minute * 60_000;

export const onlineWindow: PageFactory = (h) => ({
  windows: { online: "dialog/addTime/mq_dialog@zz" },
  tick: h.render,
  paint(u) {
    const { catalog: d, account: a } = h.view,
      s = a.state,
      now = h.now();
    const event =
      d.online.find((e) => isOpen(e, now)) ?? d.online.find((e) => e.from > now) ?? d.online.at(-1)!;
    const count = s.onlineClaims[event.id] ?? 0,
      goal = event.minutes * 60_000;
    const total = s.online[event.id] ?? 0,
      reward = d.rewards[event.stocks[0]!]!;
    const active = isOpen(event, now);
    const until = Math.min(event.until, a.day + dayTime(event.end));
    const today = active && now >= a.day + dayTime(event.start) && now < until;
    const remaining = Math.max(0, Math.ceil((until - now) / 60000));
    const hour = two(Math.floor(remaining / 60));
    const first = Math.floor(count / 10) * 10;
    u.draw("online", {
      label: (n, k) => {
        if (attr(n, "text") === "#sb(addTimeEvent)") return event.title;
        if (k === "eventPeriod") return u.string("online", "addTimeEventPeriod") + dates(event);
        if (k === "totalAddTime") return Math.floor(total / 60000) + "分";
        if (k === "curAddTimeHour1") return hour[0];
        if (k === "curAddTimeHour2") return hour[1];
        if (k === "curAddTimeMin") return two(remaining % 60);
        if (attr(n, "text") === "#sb(addTimeEventPlayInfo)")
          return (
            "每天 " +
            time(event.start) +
            " ~ " +
            time(event.end) +
            "，在线每满 " +
            event.minutes +
            " 分钟可领取 " +
            goodsText(reward.items) +
            "。|" +
            (active
              ? today
                ? "点击已激活的领取按钮获得奖励，活动期间累计时间不会重置。"
                : "当前不在累计时段，活动期间可领取已解锁的奖励。"
              : now < event.from
                ? "活动尚未开始"
                : "活动已经结束。")
          );
      },
      draw: (node, k, r) => {
        const step = /^step(\d+)$/.exec(k);
        if (!step) return;
        const i = first + Number(step[1]);
        const claimed = i <= count,
          ready = total >= i * goal && active && !claimed;
        for (const child of node.children)
          u.draw(
            "online",
            {
              visible: (_n, name) => {
                if (/^getReward\d/.test(name)) return ready && i === count + 1;
                if (/^receiveDone/.test(name)) return claimed;
              },
              image: (_n, name) =>
                name === "panelType"
                  ? u.c.texture("playtime_itemslot_normal_" + (claimed ? "완료" : ready ? "활성" : "일반"))
                  : undefined,
              label: (_n, name) => {
                if (name === "needTime") return event.minutes * i + "分";
                if (name === "rewardStockName") return reward.name;
              },
              after: (_n, name, box) => {
                if (name === "rewardStockItem") u.item(reward.items[0], box);
              },
              button: (_n, name) =>
                /^getReward\d/.test(name)
                  ? btn("领取", () => void h.submit({ action: "online", index: event.id }), h.busy)
                  : undefined,
            },
            r,
            child,
            k,
          );
        return true;
      },
      button: (_n, k) => (k === "closeButton" ? btn("关闭", h.close) : undefined),
    });
  },
});

export const jackpotWindow: PageFactory = (h) => ({
  windows: {
    notice: "dialog/jackpotNoticeDialog/jackpotNoticeDialog@zz",
    prize: "dialog/jackpotRewardDialog/jackpotRewardDialog@zz",
  },
  folders: ["dialog/jackpotNoticeDialog"],
  tick: h.render,
  paint(u) {
    const { account: a, catalog: d } = h.view,
      j = d.jackpot;
    const now = h.now(),
      start = Math.max(j.from, a.day + dayTime(j.start)),
      end = Math.min(j.until, a.day + dayTime(j.end));
    const countdown = Math.max(0, Math.ceil((now < start ? start - now : end - now) / 1000));
    const rewards = (ids: number[]) => ids.flatMap((id) => d.rewards[id]?.items ?? []);
    const items = rewards(a.jackpot <= j.winners ? [...j.all, ...j.stocks] : j.all);
    const exit = (_n: unknown, k: string) => (k === "okButton" ? btn("确定", h.close) : undefined);
    if (a.jackpot > 0) {
      u.draw("prize", {
        after: (_n, k, r) => {
          if (k === "itemList")
            items.forEach((g, i) =>
              u.item(g, offset(r, (r.width - items.length * 200) / 2 + i * 200, 0, 200)),
            );
        },
        label: (_n, k) =>
          k === "systemMsg"
            ? "天降财神第 " + a.jackpot + " 名|" + goodsText(items) + "|请在奖励箱中确认。"
            : undefined,
        button: exit,
      });
      return;
    }
    const status =
      now >= j.until
        ? "活动已结束"
        : a.jackpot === 0
          ? now >= end
            ? "正在开奖"
            : "今日已参加，等待开奖"
          : now < start
            ? "距开始"
            : "今天未参加";
    u.draw("notice", {
      draw: (n, k, r) => {
        if (k !== "curPoint") return;
        const str = String(countdown).padStart(8, "0");
        u.digits(n, str, r);
        return true;
      },
      label: (_n, k) => {
        if (k === "titleMsg") return "你是幸运儿吗！大奖在等着你哦！";
        if (k === "systemMsg")
          return [
            status + (countdown ? "（剩余秒数）" : ""),
            dates(j),
            "每天 " + time(j.start) + " ~ " + time(j.end) + " 期间在线可参加。",
            "前 " + j.winners + " 名 " + goodsText(rewards(j.stocks)),
            "参与奖励 " + goodsText(rewards(j.all)),
          ].join("|");
      },
      button: exit,
    });
  },
});

export const attendanceWindow: PageFactory = (h) => {
  const main = "dialog/missionAttend/missionAttend",
    reward = "dialog/missionAttendReward/";
  const today = () =>
    Math.min(
      h.view.catalog.attend.stages.length,
      h.view.account.state.attendance + (h.view.account.state.lastVisit >= h.view.account.day ? 0 : 1),
    );
  let center = today(),
    list = false,
    row = 0;
  const leave = () => {
    if (list) {
      list = false;
      h.render();
    } else h.close();
  };
  function turn(step: number) {
    if (list) row = Math.max(0, Math.min(h.view.catalog.attend.stages.length - 10, row + step));
    else center = Math.min(h.view.catalog.attend.stages.length, Math.max(1, center + step));
    h.render();
  }
  return {
    windows: {
      main: main + "@zz",
      rewards: reward + "missionAttendReward@zz",
      row: reward + "labelTemplate",
    },
    leave,
    wheel: turn,
    key: (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        turn(e.key === "ArrowRight" ? 1 : -1);
      }
    },
    paint(u) {
      const { account: a, catalog: d } = h.view,
        s = a.state,
        t = d.attend;
      const can = !h.busy && s.lastVisit < a.day && isOpen(t, h.now()) && s.attendance < t.stages.length;
      const distance = s.progress["distance." + a.day] ?? 0,
        goal = t.goals[Math.max(0, s.attendance - 1)];
      const success = !!goal && distance >= goal && s.lastVisit >= a.day;
      const goods = (ids?: number[]) => ids?.flatMap((id) => d.rewards[id]?.items ?? []) ?? [];
      const title = (day: number) => u.string("main", "attendCount").replace("%d", String(day));
      const labels = (k: string, day: number) => {
        const stage = t.stages[day - 1];
        if (!stage) return "";
        if (k === "attendCount") return title(day);
        if (k === "normalRewardName") return goodsText(goods(stage.stocks));
        if (k === "upgradeRewardName") return day === 1 ? "" : goodsText(goods(stage.upgrade));
      };
      const sign = () =>
        void h.submit({ action: "attend" }).then((receipt) => {
          if (receipt) {
            center = today();
            h.render();
          }
        });
      u.draw("main", {
        visible: (_n, k) => {
          if (k === "slotFirst") return center === 1;
          if (k === "slotLast") return center === t.stages.length;
          if (k === "missionSuccessStar" || k === "missionSuccessStr") return success;
          if (k === "upgradeRewardName") return false;
        },
        label: (_n, k) => {
          if (k === "eventDate_allUser") return dates(t);
          if (k === "lblMissionTitle")
            return success
              ? u.string("main", "complete")
              : !goal
                ? u.string("main", "lastDayQuestNotice")
                : "多人游戏累计行驶 " + goal / 1000 + " 公里";
          if (k === "lblMissionCount")
            return goal ? (distance / 1000).toFixed(2) + " / " + goal / 1000 + " km" : "";
        },
        draw: (n, k, r) => {
          const slot = /^slot_(\d)$/.exec(k);
          if (!slot) return;
          const day = center + Number(slot[1]) - 2,
            stage = t.stages[day - 1];
          if (!stage) return true;
          const claimed = day <= s.attendance;
          const current = day === today();
          const pastGoal = t.goals[day - 2],
            upgrade =
              day > 1 &&
              !!pastGoal &&
              ((day === s.attendance + 1 && (s.progress["distance." + s.lastVisit] ?? 0) >= pastGoal) ||
                !!s.claimed["attendUpgrade." + day]);
          u.draw(
            "main",
            {
              label: (_n, name) => labels(name, day),
              visible: (_n, name) => {
                if (name === "today") return current;
                if (name === "tomorrow") return day === today() + 1;
                if (name === "normal") return true;
                if (name === "upgrade" || name === "rewardItemTypeUpgrade") return day > 1;
                if (name === "alreadyGetRewardNormal") return claimed;
                if (name === "alreadyGetRewardUpgrade") return claimed && upgrade;
                if (name === "missionFail") return day > 1 && claimed && !upgrade;
                if (name === "missionProgressUpgrade") return day > 1 && !claimed && !upgrade;
                if (name === "missionSuccess") return false;
              },
              after: (_n, name, box) => {
                if (name === "normal" || name === "upgrade") {
                  const items = goods(name === "normal" ? stage.stocks : stage.upgrade);
                  u.item(items[0], offset(box, 0, 14, box.width, 108), goodsText(items));
                }
                if (name === "rewardItemTypeUpgrade" && day === 1)
                  u.label(_n, u.string("main", "firstDayNotice"), box);
              },
            },
            STAGE,
            {
              ...n,
              attributes: n.attributes
                .filter((a) => !["windowSize", "adjust", "align"].includes(a.name))
                .concat({ name: "leftTopWH", value: [r.x, r.y, r.width, r.height].join(" ") }),
            },
            k,
          );
          if (day === 1)
            u.c.drawRich(u.string("main", "firstDayNotice"), offset(r, 0, 285, r.width, 82), {
              size: 14,
              color: "rgb(64,75,95)",
              align: "center",
              verticalAlign: "center",
            });
          if (current && can) {
            const box = offset(r, 10, 186, r.width - 20, 36);
            const image = u.c.seriesSprite("button_", u.c.state("attend"));
            if (image) u.c.drawImage(image, box);
            u.c.drawRich(u.string("main", "getAttendReward"), box, {
              size: 16,
              color: "rgb(95,76,16)",
              align: "center",
              verticalAlign: "center",
            });
            u.c.addButton("attend", box, "领取道具", sign);
          }
          return true;
        },
        button: (_n, k) => {
          if (k === "leftBtn") return btn("上一次", () => turn(-1), center === 1);
          if (k === "rightBtn") return btn("下一次", () => turn(1), center === t.stages.length);
          if (k === "missionAttendReward_allUser")
            return btn("签到奖励", () => {
              list = true;
              h.render();
            });
          if (k === "ok") return btn("关闭", leave);
        },
      });
      if (!list) return;
      u.modal();
      u.draw("rewards", {
        after: (_n, k, r) => {
          if (k !== "listRewardItems") return;
          t.stages.slice(row, row + 10).forEach((stage, i) =>
            u.draw(
              "row",
              {
                visible: (_node, key) => (key === "todayRewardBG" ? stage.level === today() : undefined),
                label: (_node, key) => labels(key, stage.level),
              },
              offset(r, 0, i * 42, 912, 32),
              undefined,
              "row" + i,
            ),
          );
          u.scroll(offset(r, 900, 0, 12, 410), row, t.stages.length - 10, 10, (v) => turn(v - row));
        },
      });
    },
  };
};
