import { beijing, isOpen, type Task } from "./api";
import { btn, offset, goodsText, type Rect } from "./original";
import type { PageFactory } from "./window";

const folder = "dialog/returnUserEvent/";
const day = 86400_000;

export const returnWindow: PageFactory = (h) => {
  let promise = !h.view.account.state.returnAt,
    preview = 0,
    choice = 0,
    claim = 0,
    stock = 0;
  const leave = () => {
    if (preview || claim) {
      preview = claim = stock = 0;
      h.render();
    } else h.close();
  };
  let refreshAt = 0;
  return {
    windows: {
      frame: folder + "returnUserEvent@zz",
      missions: folder + "returnUserMission",
      card: folder + "returnUserMissionCard",
      slot: folder + "returnUserMissionRewardSlot",
      extra: folder + "returnUserMissionAddMissionRewardSlot",
      select: folder + "returnUserMissionRewardSelect",
      pick: folder + "returnUserMissionRewardSelectSlot",
      promise: folder + "promiseEvent",
      preview: folder + "promiseEventRewardPopup",
      plan8: folder + "promiseRewardSlot8",
      plan15: folder + "promiseRewardSlot15",
      plan20: folder + "promiseRewardSlot20",
      bonus: folder + "promiseRewardSlot_special",
    },
    leave,
    tick() {
      const now = h.now(),
        a = h.view.account;
      if (
        now >= refreshAt &&
        (now >= a.day + day || (a.state.wishes.day > 0 && now >= a.state.wishes.day + day))
      ) {
        refreshAt = now + 30000;
        claim = stock = 0;
        void h.refresh().catch(() => undefined);
      } else if (a.state.wishes.cards?.some((c) => c.complete && !c.stock)) h.render();
    },
    paint(u) {
      const { account: a, catalog: d } = h.view,
        s = a.state,
        w = s.wishes,
        b = d.back,
        now = h.now();
      const task = (id: number) => d.tasks.find((q) => q.group === "return" && q.id === id);
      const sb = (key: string, ...values: (string | number)[]) =>
        u.string("frame", key).replace(/%[sd]/g, () => String(values.shift() ?? ""));
      const period = (key: string, time: number) => {
        const [date, clock] = beijing(time - 1).split(" ");
        return sb(key, Math.max(0, Math.ceil((time - now) / day)), ...date!.split("-"), ...clock!.split(":"));
      };
      const active = !!s.returnAt && isOpen(b, now) && !!w.cards?.length;
      const offer = d.promises.find((p) =>
        s.promiseTarget
          ? p.target === s.promiseTarget
          : p.target === "return"
            ? !!s.returnAt
            : isOpen(p, a.createdAt),
      );
      const target = offer ?? d.promises[0]!;
      const plan = target.choices.find((c) => c.stages.length === s.promiseDays);
      const signed = !!s.claimed["promise." + a.day];
      const end = plan
        ? Math.min(
            target.until,
            Math.floor((s.promiseAt + 28800000) / day) * day - 28800000 + plan.days * day,
          )
        : target.until;
      const eligible = !!offer && isOpen(target, now) && now < end;
      const check = eligible && !!plan && !signed && s.promiseCount < s.promiseDays;
      const pending = w.cards?.some((c) => c.complete && !c.stock);
      const openReward = (id: number) => {
        claim = id;
        stock = 0;
        h.render();
      };
      const key = String(w.day);
      const pay = async (q: Task, skip: boolean) => {
        const price = w.changed ? b.cost.count : 0;
        const message = sb("ask" + (price ? "Paid" : "Free") + "Mission" + (skip ? "Complete" : "Reroll"));
        const result = await h.submit(
          { action: skip ? "wishComplete" : "wishChange", key, index: q.id, price },
          message + (price ? "|" + b.cost.name + " " + h.balance(b.cost) + " / " + price : ""),
        );
        if (result && skip && q.stocks.length > 1) openReward(q.id);
      };
      const slots = (box: Rect, q: Task, large: boolean, awarded = 0) => {
        const n = large ? 90 : 60,
          gap = large ? 10 : 5;
        const start = (box.width - n * q.stocks.length - gap * (q.stocks.length - 1)) / 2;
        q.stocks.forEach((id, i) => {
          const item = d.rewards[id]!,
            g = item.items[0]!;
          u.draw(
            large ? "pick" : "slot",
            {
              label: (_n, k) => (k === "itemCount" ? (g.count > 1 ? "x" + g.count : "") : undefined),
              after: (_n, k, r) => {
                if (k === "itemPanel") u.item(g, r, goodsText(item.items));
              },
              visible: (_n, k) => (k === "rewardCheck" ? (large ? stock : awarded) === id : undefined),
              button: (_n, k) =>
                large && k === "rewardSlotName"
                  ? btn(
                      item.name,
                      () => {
                        stock = id;
                        h.render();
                      },
                      h.busy,
                    )
                  : undefined,
            },
            offset(box, start + i * (n + gap), 0, n, n),
            undefined,
            (large ? "pick" : "slot") + q.id + "." + id,
          );
        });
      };
      const missions = (box: Rect) => {
        u.draw(
          "missions",
          {
            label: (_n, k) => {
              if (k === "addCount") return sb("addMissionCountTotal", w.total);
              if (k === "missionPeriodLast") return period(k, b.until);
              if (k === "diziniGuide_Desc1" && !active)
                return s.returnAt ? "今日心愿已结束" : "离线" + b.offline + "天后回归的车手可参加。";
            },
            draw: (_n, k, r) => {
              if (k === "addCountProgressBarCover") {
                const n = b.stages.filter((x) => w.total >= x.level).length;
                const next = b.stages[n]?.level ?? w.total,
                  last = b.stages[n - 1]?.level ?? 0;
                const height = Math.max(
                  0,
                  Math.min(
                    r.height,
                    Math.round((n - 1 + (w.total - last) / Math.max(1, next - last)) * 77 + 10),
                  ),
                );
                if (height) u.clip({ ...r, height }, () => u.image("returnUser_bar", r));
                return true;
              }
              if (k.startsWith("missionCardAttach")) {
                const i = Number(k.slice(-1)),
                  c = w.cards?.[i],
                  q = c && task(c.id);
                if (!c || !q) return true;
                const canSelect = c.complete && !c.stock;
                u.draw(
                  "card",
                  {
                    visible: (_e, name) => {
                      if (name === "missionClearBg") return c.complete;
                      if (name === "missionClear_Click") return canSelect;
                      if (name.startsWith("selectReward_Blink"))
                        return canSelect && Number(name.slice(-1)) === 1 + (Math.floor(now / 1000) % 2);
                    },
                    label: (_e, name) => {
                      if (name === "diziniLine") return sb("diziniLine" + q.id);
                      if (name === "missionDesc")
                        return q.desc + (q.goal > 1 ? "|" + c.progress + " / " + q.goal : "");
                      if (name === "rewardTitle")
                        return sb(
                          q.stocks.length > 1 ? "missionRewardType_Select" : "missionRewardType_Single",
                        );
                      if (name === "missionClear_Guide")
                        return sb(canSelect ? "missionClear_RewardNotSelect" : "missionClear_CheckRewardBox");
                    },
                    after: (_e, name, slot) => {
                      if (name === "rewardSlotCon") slots(slot, q, false, c.stock);
                    },
                    button: (_e, name) => {
                      const locked = h.busy || !active || c.complete;
                      if (name === "missionShorcut")
                        return btn(sb("missionShortCut"), () => h.shortcut(q), locked);
                      if (name === "missionPaidComplete")
                        return btn(sb("paidComplete"), () => void pay(q, true), locked);
                      if (name === "missionChange")
                        return btn(sb("missionReroll"), () => void pay(q, false), locked);
                      if (name === "missionClear_Click")
                        return btn(sb("claimReward"), () => openReward(q.id), h.busy || !active);
                    },
                  },
                  r,
                  undefined,
                  k,
                );
                return true;
              }
              if (k.startsWith("addCountRewardCon")) {
                const index = Number(k.slice(-1)) - 1,
                  stage = b.stages[index]!,
                  reward = d.rewards[stage.stocks[0]!]!,
                  g = reward.items[0]!;
                u.draw(
                  "extra",
                  {
                    visible: (_e, name) => {
                      if (name === "addCountSlotCheck") return w.total >= stage.level;
                      if (name === "addCountSlotCurrent")
                        return w.total < stage.level && w.total >= (b.stages[index - 1]?.level ?? 0);
                    },
                    label: (_e, name) => {
                      if (name === "addCountNum") return sb("addMissionCountEach", stage.level);
                      if (name === "itemCount") return g.count > 1 ? "x" + g.count : "";
                    },
                    after: (_e, name, slot) => {
                      if (name === "itemPanel") u.item(g, slot, goodsText(reward.items));
                    },
                  },
                  r,
                  undefined,
                  k,
                );
                return true;
              }
            },
          },
          { ...box, height: 570 },
        );
      };
      const rewards = (days: number, special: boolean, r: Rect) => {
        const select = target.choices.find((c) => c.days === days)!;
        const stages = select.stages.filter((x) => !special || x.upgrade?.length);
        const id = special ? "bonus" : "plan" + days;
        const many = select.stages.length;
        const width = special ? 184 : 203,
          height = special ? 156 : 540 / (many / 5) - 6;
        stages.forEach((x, index) => {
          const item = d.rewards[(special ? x.upgrade! : x.stocks)[0]!]!;
          const slot = offset(
            r,
            special ? 0 : (index % 5) * (width + 6),
            special ? index * (height + 6) : Math.floor(index / 5) * (height + 6),
            width,
            height,
          );
          const ready = !preview && !special && check && x.level === s.promiseCount + 1;
          u.draw(
            id,
            {
              visible: (_n, k) => (k === "complete" ? !preview && x.level <= s.promiseCount : undefined),
              label: (_n, k) => {
                if (k === "daysLbl") return sb(special ? "promiseSpecialDays" : "promiseDays", x.level);
                if (k === "stockNameLbl") return item.name;
              },
              after: (_n, k, rect) => {
                if (k === "rewardSlotName") {
                  const size = Math.min(145, rect.height - 78);
                  u.item(
                    item.items[0],
                    offset(rect, (rect.width - size) / 2, (rect.height - size) / 2, size, size),
                    goodsText(item.items),
                  );
                  u.tooltip(rect, goodsText(item.items));
                }
              },
              button: (_n, k) =>
                k === "rewardSlotName" && ready
                  ? btn(sb("claimReward"), () => void h.submit({ action: "checkin" }), h.busy)
                  : undefined,
            },
            slot,
            undefined,
            id + "." + index,
          );
        });
      };
      const promises = (box: Rect) => {
        u.draw(
          "promise",
          {
            visible: (_n, k) => {
              if (k === "promiseRewardWnd") return !!plan;
              if (k === "promiseSelectWnd") return !plan;
            },
            label: (_n, k) => {
              if (k === "promisePeriod") return period(k, end);
              if (k === "loginDaysLbl") return sb("promiseLoginDays", s.promiseCount);
            },
            draw: (node, k, r) => {
              if (k === "rewardAttachdWnd" && plan) {
                rewards(plan.days, false, r);
                return true;
              }
              if (k === "specialAttachWnd" && plan) rewards(plan.days, true, r);
              if (k === "promiseType") {
                for (const child of node.children) {
                  const name = child.attributes.find((x) => x.name === "name")?.value ?? "";
                  const days = Number(name.replace("promiseType", "")),
                    c = target.choices.find((x) => x.days === days);
                  if (!c) continue;
                  const item = d.rewards[c.stages.at(-1)!.stocks[0]!]!;
                  u.draw(
                    "promise",
                    {
                      visible: (_child, id) =>
                        id === "effectImg"
                          ? choice === days
                          : id === "shadowImg"
                            ? choice !== 0 && choice !== days
                            : undefined,
                      button: (_child, id) => {
                        if (id === name)
                          return btn(
                            c.stages.length + "天",
                            () => {
                              choice = days;
                              h.render();
                            },
                            h.busy,
                            choice === days,
                          );
                        if (id === "previewBtn" + days)
                          return btn(c.stages.length + "天奖励预览", () => {
                            preview = days;
                            h.render();
                          });
                      },
                      after: (_child, id, rect) => {
                        if (id === "itemAttachWnd")
                          u.item(item.items[0], offset(rect, 81, 102, 112, 104), goodsText(item.items));
                      },
                      label: (_child, id) => (id === "stockNameLbl" ? item.name : undefined),
                    },
                    r,
                    child,
                    name,
                  );
                }
                return true;
              }
            },
            button: (_n, k) => {
              if (k === "promiseSelectTypeBtn") {
                const n = target.choices.find((c) => c.days === choice)?.stages.length;
                return btn(
                  sb("promiseSelectOpenDays"),
                  () => void h.submit({ action: "promise", index: n }, "确定与黑妞约定登录" + n + "天吗？"),
                  !n || !eligible || h.busy,
                );
              }
            },
          },
          box,
        );
      };
      u.draw("frame", {
        visible: (_n, k) => {
          if (k === "showNotice1") return !!pending;
          if (k === "showNotice2") return eligible && (!plan || check);
        },
        draw: (_n, k, r) => {
          if (k === "missionAttachWnd") {
            if (!promise) missions(r);
            return true;
          }
          if (k === "promiseAttachWnd") {
            if (promise) promises(r);
            return true;
          }
        },
        button: (_n, k) => {
          if (k === "exitBtn") return btn("关闭", leave);
          if (k === "tabbtn1" || k === "tabbtn2") {
            const second = k === "tabbtn2";
            return btn(
              sb(second ? "promiseEvent" : "diziniMission"),
              () => {
                promise = second;
                h.render();
              },
              h.busy || (!second && !s.returnAt),
              promise === second,
            );
          }
        },
      });
      if (preview) {
        u.modal();
        u.draw("preview", {
          visible: (_n, k) => (k === "promiseEventReward" ? true : undefined),
          after: (_n, k, r) => {
            if (k === "popupRewardAttachdWnd") rewards(preview, false, r);
            if (k === "popupSpecialAttachWnd") rewards(preview, true, r);
          },
          button: (_n, k) => (k === "exitBtn" ? btn("关闭", leave) : undefined),
        });
      }
      const q = claim && task(claim);
      if (q) {
        u.modal();
        u.draw("select", {
          label: (_n, k) => (k === "missionRewardSelectGuide1" ? sb(k, q.desc) : undefined),
          after: (_n, k, r) => {
            if (k === "rewardSelectSlotCon") slots(r, q, true);
          },
          button: (_n, k) => {
            if (k === "cancel") return btn("关闭", leave);
            if (k === "ok")
              return btn(
                sb("claimReward"),
                () =>
                  void h.submit({ action: "wishClaim", key, index: claim, stock }).then((r) => {
                    if (r) leave();
                  }),
                !stock || h.busy,
              );
          },
        });
      }
    },
  };
};
