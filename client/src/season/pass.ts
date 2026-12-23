import { dates, isOpen, levelOf, type Track, type Stage, type Reward } from "./api";
import { attr, btn, goodsText, named, offset, type Rect, type Windows } from "./original";
import { preview } from "./trade";
import type { PageFactory } from "./window";

const folder = "stage_/kartPass/",
  content = "zeta_/cn/content/kartPass";
const types = [0, 3, 5] as const;
const passKinds = { 0: "normal", 3: "premium", 5: "special" } as const;
const labels = { 0: "普通通行证", 3: "豪华通行证", 5: "特殊通行证" } as const;
type Kind = (typeof types)[number];
type Award = { type: Kind; stage: Stage; reward: Reward };

export const passWindow: PageFactory = (h) => {
  const renderer = preview(h),
    d = h.view.catalog,
    p = d.pass;
  const track = (type: Kind) => p.tracks.find((t) => t.kind === passKinds[type])!;
  const normal = track(0),
    special = track(5);
  const final = (t: Track) => t.stages.at(-1)!;
  const award = (type: Kind, stage: Stage): Award => ({ type, stage, reward: d.rewards[stage.stocks[0]!]! });
  const prize = award(3, final(track(3)));
  const windows: Windows = {
    main: folder + "stage_window@zz",
    board: folder + "stage_type0",
    close: "stage_/common/defaultCloseButton",
    buy: ["dialog/kartPassBuy/mq_dialog@zz", "dialog_stringBag"],
    up: ["dialog/kartPassLevelUp/mq_dialog@zz", "dialog_stringBag"],
    reward: ["dialog/kartPassReward/rewardWindow", "dialog_stringBag"],
    list: ["dialog/kartPassReward/rewardListWindow", "dialog_stringBag"],
    row: ["dialog/kartPassReward/rewardSlot", "dialog_stringBag"],
    confirm: ["dialog/seasonPassConfirm/mq_dialog@zz", "dialog_stringBag"],
  };
  for (const type of types) {
    windows["slot" + type] = folder + "slotCard" + type;
    windows["last" + type] = folder + "lastSlotCard" + type;
  }
  let modal: "reward" | "list" | "buy" | "up" | "confirm" | undefined;
  let buying: 3 | 5 = 3,
    receipt: Award[] = [],
    row = 0,
    wearing = false;
  let start = 0,
    startSpecial = 0;
  const locate = () => {
    const s = h.view.account.state;
    start = Math.max(0, Math.min(normal.stages.length - 5, levelOf(normal, s.passPoints) - 2));
    startSpecial = Math.max(0, Math.min(special.stages.length - 5, levelOf(special, s.specialPoints) - 2));
  };
  locate();
  const leave = () => {
    if (h.busy) return;
    if (modal) {
      modal = undefined;
      h.render();
    } else h.close();
  };
  const scroll = (step: number, y?: number) => {
    const move = (value: number, end: number) => Math.max(0, Math.min(end, value + step));
    if (modal === "list") row = move(row, receipt.length - 12);
    else if (!modal) {
      if (y === undefined || y < 590) start = move(start, normal.stages.length - 5);
      if (y === undefined || y >= 590) startSpecial = move(startSpecial, special.stages.length - 5);
    }
    h.render();
  };
  return {
    windows,
    folders: [folder.slice(0, -1), content, content + "/kartPassShop"],
    leave,
    key(e) {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") scroll(e.key === "ArrowLeft" ? -1 : 1);
      if (!modal && e.key === "F1") {
        e.preventDefault();
        h.toast("用[鼠标滚轮][键盘左/右方向键]来滚动等级");
      }
    },
    wheel: (step, p) => scroll(step, p.y),
    dispose: () => renderer.dispose(),
    paint(u) {
      const { account: a } = h.view,
        s = a.state,
        now = h.now(),
        active = isOpen(p, now);
      const level = levelOf(normal, s.passPoints),
        max = level === normal.stages.length;
      const extra = max && s.premium;
      const current = extra && s.special ? special : normal;
      const points = current === special ? s.specialPoints : s.passPoints;
      const lv = levelOf(current, points),
        next = current.stages[lv],
        base = current.stages[lv - 1]?.points ?? 0;
      const fraction = next ? (points - base) / Math.max(1, next.points - base) : 1;
      const ticketCount = a.holdings["23:96"] ?? 0;
      const spend = Math.min(ticketCount, (normal.stages[level]?.points ?? s.passPoints) - s.passPoints);
      const day = Math.floor((now - p.from) / 86400_000);
      const completed = (p.days[day] ?? []).filter((_q, i) => s.claimed["dailyPass." + day + "." + i]).length;
      const unlocked = (type: Kind) => type === 0 || (type === 3 ? s.premium : s.special);
      const earned = (type: Kind, stage: Stage) =>
        stage.points <= (type === 5 ? s.specialPoints : s.passPoints);
      const claimed = (type: Kind, stage: Stage) => s.claimed["pass." + passKinds[type] + "." + stage.level];
      const available = (type: Kind, stage: Stage) =>
        active && unlocked(type) && earned(type, stage) && !claimed(type, stage);
      const all = types.flatMap((type) =>
        track(type)
          .stages.filter((x) => available(type, x))
          .map((x) => award(type, x)),
      );
      const sb = (key: string, ...values: (number | string)[]) =>
        u.string("main", key).replace(/%[sd]/g, () => String(values.shift() ?? ""));
      const claim = async (one?: Award) => {
        const result = await h.submit(
          one ? { action: "pass", key: passKinds[one.type], index: one.stage.level } : { action: "passAll" },
          undefined,
          true,
        );
        if (!result) return;
        const granted = [...(result.stocks ?? [])];
        receipt = one
          ? [one]
          : all.filter((x) => {
              const i = granted.indexOf(x.reward.stockId);
              if (i < 0) return false;
              granted.splice(i, 1);
              return true;
            });
        if (!receipt.length || (!one && granted.length)) {
          h.toast(result.message);
          return;
        }
        row = 0;
        modal = one ? "reward" : "list";
        h.render();
      };
      const upgrade = async () => {
        if (spend <= 0) {
          h.toast(max ? "已达到最高等级" : "没有通行证升级券。");
          return;
        }
        if (
          await h.submit(
            { action: "level", key: "normal", index: spend },
            "使用 " + spend + " 张通行证升级券，增加 " + spend + " 积分？",
            true,
          )
        ) {
          if (levelOf(normal, h.view.account.state.passPoints) > level) modal = "up";
          else h.toast("已使用通行证升级券");
          locate();
          h.render();
        }
      };
      const openBuy = (type: 3 | 5) => {
        if (type === 5 && !extra) {
          h.toast(
            sb(!s.premium && !max ? "disableType5_1" : !max ? "disableType5_2" : "disableType5_3").replace(
              /\[\/?color[^\]]*\]/g,
              "",
            ),
          );
          return;
        }
        buying = type;
        modal = "buy";
        h.render();
      };
      const slot = (type: Kind, column: number, box: Rect) => {
        const finalSlot = column === 4,
          t = track(type);
        const stage = finalSlot ? final(t) : t.stages[(type === 5 ? startSpecial : start) + column]!;
        const id = (finalSlot ? "last" : "slot") + type;
        const own = !!claimed(type, stage),
          ready = available(type, stage);
        const current = levelOf(t, type === 5 ? s.specialPoints : s.passPoints) === stage.level;
        const info = award(type, stage),
          item = info.reward.items[0]!;
        const text = goodsText(info.reward.items);
        const receive = () => {
          if (ready) void claim(info);
          else if (!unlocked(type) && type !== 0) openBuy(type);
        };
        u.draw(
          id,
          {
            visible: (_n, k) => {
              if (k === "rewardStockItem") return true;
              if (k === "checked") return own;
              if (k === "closed") return !earned(type, stage) || !unlocked(type);
              if (k === "rewardCountStr") return item.count > 1;
              if (k === "effect") return ready;
              if (k === "locked") return !unlocked(type);
              if (k === "now") return current;
              if (k === "btn_reward") return ready;
            },
            label: (_n, k) => {
              if (k === "step")
                return finalSlot
                  ? sb("kartPassLastLvFormat", stage.level)
                  : sb("kartPassLvFormat_" + (current ? "now_" : "") + type, stage.level);
              if (k === "rewardCountStr") return "x" + item.count;
              if (k === "btn_reward") return "领取";
              if (k === "rewardInfo") return "";
            },
            after: (_n, k, r) => {
              if (k === "rewardStockItem") {
                const size = ready ? 93 : 116;
                u.item(
                  item,
                  offset(r, (r.width - size) / 2, (r.height - size) / 2 - (ready ? 9 : 0), size, size),
                  text,
                );
              }
              if (k === "stepInfo") u.tooltip(r, text);
            },
            button: (_n, k) => {
              if (k === "btn_reward") return btn("领取", receive, h.busy);
              if (k === "reward") return btn(labels[type] + " " + stage.level, receive, h.busy, ready);
            },
          },
          box,
          undefined,
          id + "." + stage.level,
        );
      };
      const board = (box: Rect) => {
        u.draw(
          "board",
          {
            visible: (_n, k) => {
              if (k === "pointWnd") return true;
              if (k === "lastRewardStockItem") return !h.rider;
              if (k === "lastRewardKarttem") return !!h.rider;
              if (k === "slot4" || k.startsWith("slot4")) return false;
              if (k === "disableType3" || k === "ableType3") return k.startsWith("able") === s.premium;
              if (k === "disableType5" || k === "ableType5") return k.startsWith("able") === s.special;
              if (k === "btn_buyPopup3" || k === "btn_buyPopup5") return false;
            },
            label: (node, k) => {
              if (k === "lastRewardTitle")
                return u.string("board", "kartPassPremiumPassLastReward") || "豪华通行证最终奖励";
              if (k === "lastRewardStockName") return prize.reward.items[0]!.name;
              if (k === "userPoint") return String(points);
              if (k === "levelPoint") return "/ " + (next?.points ?? base);
              for (const type of types)
                if (attr(node, "text") === "#sb(kartPassType" + type + ")")
                  return u.string("board", "kartPassType" + type) || labels[type];
            },
            draw: (_n, k, r) => {
              const m = /^slot([035])([0-4])$/.exec(k);
              if (m) {
                slot(Number(m[1]) as Kind, Number(m[2]), r);
                return true;
              }
            },
            after: (_n, k, r) => {
              if (k === "lastRewardStockItem") u.item(prize.reward.items[0], offset(r, 12, 66, 338, 236));
              if (k === "lastRewardKarttem") {
                renderer.draw(u, r);
                if (!wearing) {
                  wearing = true;
                  void renderer.wear(prize.reward.items[0]).catch(() => undefined);
                }
              }
              if (k === "btn_buyItem") u.tooltip(r, "通行证升级券 ×" + ticketCount);
            },
            button: (_n, k) => {
              if (k === "btn_buyItem")
                return btn("通行证升级券", () => void upgrade(), !active || h.busy || max);
              if (k === "btn_rewardAll0")
                return btn(sb("rewardAll"), () => void claim(), !all.length || h.busy);
              if (k === "disableType5") return btn("特殊通行证", () => openBuy(5), h.busy);
            },
          },
          box,
        );
        if (!s.premium || (!s.special && max)) {
          const type = !s.premium ? 3 : 5,
            name = "btn_buyPopup" + type;
          const parent = type === 3 ? box : offset(box, -150, 183);
          u.draw(
            "board",
            {
              visible: () => true,
              button: () => btn(sb("buy_passType" + type), () => openBuy(type), !active || h.busy),
            },
            parent,
            named(u.root("board"), name),
          );
        }
      };
      u.draw("main", {
        visible: (_n, k) => {
          if (k === "passType1") return false;
          if (k === "nextLv" || k === "helpProgressBar" || k === "progressBar") return !!next;
          if (k === "userLvSpecialTag" || k === "nextLvSpecialTag") return current === special;
          if (k === "promotionSpecialPass") return true;
        },
        label: (_n, k) => {
          if (k === "kartPassSeasonTitle") return p.name;
          if (k === "questCount") return sb("questCountFormat", completed, p.days[0]!.length);
          if (k === "dDay") return String(Math.max(0, Math.ceil((p.until - now) / 86400_000)));
          if (k === "openPeriod") return dates(p);
        },
        draw: (_n, k, r) => {
          if (k === "typeWnd") {
            board(r);
            return true;
          }
          if (k === "progressBar") {
            u.clip({ ...r, width: r.width * fraction }, () => u.image("kartPass_common_levelGuage", r));
            return true;
          }
        },
        image: (_n, k) => {
          if (k === "userLv" || k === "nextLv")
            return u.c.texture("kartPass_main_levelNum_" + (lv + (k === "nextLv" ? 1 : 0)));
          if (k === "promotionSpecialPass") return u.c.texture("스페셜패스배너");
        },
        after: (_n, k, r) => {
          if (k === "kartPassCtn") u.draw("close", { button: () => btn("关闭", leave) }, offset(r, 0, 71));
        },
        button: (_n, k) => {
          if (k === "questCount") return btn(sb("kartPassQuestStr"), () => h.go("season"));
          if (k === "passType0")
            return btn(
              sb("kartPass"),
              () => {
                locate();
                h.render();
              },
              false,
              true,
            );
          if (k === "promotionSpecialPass" && !s.special)
            return btn("特殊通行证", () => openBuy(5), !active || h.busy);
        },
      });
      if (!modal) return;
      u.modal();
      const ok = () => btn("确定", leave, h.busy);
      if (modal === "up" || modal === "confirm") {
        const upgrading = modal === "up";
        u.draw(modal, {
          label: (_n, k) => {
            if (k === "confirmLabel") return labels[buying] + "已激活！|请领取奖励！";
            if (k === "labelWnd")
              return (
                u
                  .string("up", "kartPassLevelUpType0")
                  .replace("%s", p.name.split("跑跑")[0] ?? "")
                  .replace("%d", String(level)) + u.string("up", "kartPassLevelUpStr")
              );
          },
          button: (_n, k) => (k === (upgrading ? "okButton" : "closeButton") ? ok() : undefined),
        });
      } else if (modal === "buy") {
        const t = track(buying),
          held = (a.holdings["23:" + t.item] ?? 0) > 0;
        const purchase = async () => {
          const result = await h.submit(
            { action: "activate", key: t.kind, price: held ? 0 : t.price },
            "确定使用" +
              (held ? labels[buying] + "兑换券" : t.price + " 电池") +
              "兑换" +
              labels[buying] +
              "吗？",
            true,
          );
          if (result) {
            modal = "confirm";
            h.render();
          }
        };
        u.draw("buy", {
          visible: (_n, k) => {
            if (k.startsWith("btn_Banner")) return k === "btn_Banner0" || k === "btn_Banner11";
          },
          label: (_n, k) => {
            if (k === "descLabel")
              return buying === 3
                ? "兑换豪华通行证，可领取豪华通行证阶段奖励。"
                : "只有跑跑通行证达到满级，且激活豪华通行证才可兑换特殊通行证。";
            if (k === "addDescLabel")
              return buying === 3
                ? "[color:255 255 105 105]豪华通行证，豪华通行证礼包，奢豪礼包中仅限兑换1个商品。[/color]"
                : "[color:255 255 105 105]特殊通行证等级只有在已持有特殊通行证状态下进行升级。[/color]";
          },
          draw: (_n, k, r) => {
            if (k === "imageWnd") {
              if (buying === 5) {
                const ratio = Math.min(1, r.width / 386);
                u.image(
                  "스페셜패스배너",
                  offset(
                    r,
                    (r.width - 386 * ratio) / 2,
                    (r.height - 141 * ratio) / 2,
                    386 * ratio,
                    141 * ratio,
                  ),
                );
              } else
                u.image(
                  r.width > 500 ? "kartPass_shop_infoMain1_1@cn" : "kartPass_shop_infoBannerLong1_1@cn",
                  r,
                );
              return true;
            }
          },
          button: (_n, k) => {
            if (k === "closeButton") return btn("关闭", leave);
            if (k === "okButton") return btn("兑换", () => void purchase(), h.busy);
          },
        });
      } else if (modal === "reward") {
        const award = receipt[0]!;
        u.draw("reward", {
          visible: (_n, k) => (k === "rewardItem" ? true : undefined),
          after: (_n, k, r) => {
            if (k === "rewardItem") u.item(award.reward.items[0], r);
          },
          label: (_n, k) =>
            k === "rewardStr"
              ? u.string("reward", "rewardStrFormat").replace("%s", award.reward.name)
              : undefined,
          button: (_n, k) => (k === "ok" ? ok() : undefined),
        });
      } else {
        u.draw("list", {
          label: (_n, k) =>
            k === "rewardListStr"
              ? u.string("list", "rewardListStrFormat").replace("%d", String(receipt.length))
              : undefined,
          draw: (_n, k, r) => {
            if (k !== "rewardList") return;
            receipt.slice(row, row + 12).forEach(({ type, stage, reward }, i) => {
              const box = offset(r, 0, i * 35, r.width - 9, 32);
              u.image("kartPass_popup_rewardAllSlot", box);
              u.draw(
                "row",
                {
                  image: (_e, name) =>
                    name === "passType" ? u.c.texture("kartpassPopup_listTag_" + type + "@zz") : undefined,
                  label: (_e, name) =>
                    name === "step"
                      ? u.string("row", "rewardStepFormat" + type).replace("%d", String(stage.level))
                      : name === "reward"
                        ? reward.name
                        : undefined,
                },
                box,
              );
            });
            u.scroll(
              offset(r, r.width - 6, 0, 6),
              row,
              receipt.length - 12,
              12,
              (v) => {
                row = v;
                h.render();
              },
              "Mix",
            );
            return true;
          },
          button: (_n, k) => (k === "ok" ? ok() : undefined),
        });
      }
    },
  };
};
