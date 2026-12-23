import { createShopPreview } from "../timeattack/shop-preview";
import type { ShopStage } from "../shop/shop-view";
import { withAttributes } from "../ui/bml-kit";
import { itemModelNames } from "../menus/item-icons";
import { isOpen, dates, type Offer, type Goods } from "./api";
import { attr, btn, offset, goodsText, inside, type Original, type Rect } from "./original";
import type { Host, PageFactory } from "./window";

const exchange = "stage_/boomhillExchange";
function offerState(h: Host, o: Offer) {
  const items = o.stocks.flatMap((id) => h.view.catalog.rewards[id]?.items ?? []);
  const held = h.view.account.usage[o.id] ?? 0;
  const limited = o.limit > 0 && held >= o.limit;
  const funded = o.costs.every((g) => h.balance(g) >= g.count);
  const open = isOpen(o, h.now());
  const reason = limited ? "已达兑换上限" : !open ? dates(o) : !funded ? "材料不足" : "";
  const name = goodsText(items);
  const limit = o.limit
    ? (o.reset === "daily" ? "每日" : o.reset === "weekly" ? "每周" : "本期") + " " + held + "/" + o.limit
    : "";
  return { name, items, reason, limit, ok: !reason && !h.busy };
}
export function preview(h: Pick<Host,"library"|"rider">) {
  const renderer = createShopPreview(h.library, h.rider);
  let stage: ShopStage | undefined, owner: HTMLDivElement | undefined, frame: HTMLCanvasElement | undefined;
  let selection = 0,
    ready = false;
  return {
    draw(u: Original, r: Rect) {
      if (!h.rider) return;
      if (!owner) {
        owner = document.createElement("div");
        Object.assign(owner.style, {
          position: "absolute",
          visibility: "hidden",
          pointerEvents: "none",
          inset: "0",
        });
        u.c.element.append(owner);
        stage = renderer.stage(owner);
        frame = owner.querySelector("canvas") ?? undefined;
        if (frame) Object.assign(frame.style, { width: r.width + "px", height: r.height + "px" });
        void stage?.ready
          ?.then(() => {
            ready = true;
            u.queue();
          })
          .catch(() => {});
      }
      if (ready && frame) {
        u.c.drawImage(frame, r);
        u.queue();
      }
    },
    async wear(item?: Goods) {
      const generation = ++selection;
      if (!item) {
        stage?.reset();
        return;
      }
      const models = await itemModelNames(h.library);
      if (generation !== selection || !stage) return;
      stage.tryOn({
        ...item,
        internalId: models.get(item.category + ":" + item.itemId) ?? "",
        size: "card",
        kind: "",
      });
    },
    dispose() {
      renderer.dispose();
      owner?.remove();
    },
  };
}
export const exchangeWindow: PageFactory = (h) => {
  const rider = preview(h);
  const offers = h.view.catalog.offers.filter((o) => o.group === "exchange");
  const tabs = new Map(offers.map((o) => [Number(o.id.split(".")[1]), o.label]));
  let shop = tabs.keys().next().value ?? 3,
    row = 0,
    selected = "",
    order: Offer | undefined;
  const list = () => offers.filter((o) => o.label === tabs.get(shop)).sort((a, b) => a.order - b.order);
  const rows = () => Math.max(0, Math.ceil(list().length / 4) - 3);
  const scroll = (value: number) => {
    row = Math.max(0, Math.min(value, rows()));
    h.render();
  };
  function leave() {
    if (h.busy) return;
    if (order) {
      order = undefined;
      h.render();
    } else h.close();
  }
  function buy(u: Original, o: Offer) {
    const { ok, name, items, reason } = offerState(h, o);
    const cost = o.costs[0]!,
      owned = h.balance(cost);
    u.modal();
    u.draw("purchase", {
      label: (_n, k) => {
        switch (k) {
          case "myKoin":
            return String(owned);
          case "afterKoin":
            return String(owned - cost.count);
          case "itemName":
            return items.map((i) => i.name).join("、");
          case "lblAskBuy":
            return reason || "要使用" + goodsText(o.costs) + "兑换" + name + "吗？";
        }
      },
      draw: (n, k, r) => {
        if (k === "afterKoin") {
          u.label(withAttributes(n, { textColor: "255 42 55 80" }), String(owned - cost.count), r);
          return true;
        }
      },
      after: (_n, k, r) => {
        if (k === "itemPanel") u.item(items[0], r, name);
        if (k === "cmbStock")
          u.c.drawRich(goodsText(o.costs), offset(r, 8, 0, r.width - 16), {
            size: 14,
            color: "rgb(42,55,80)",
            align: "left",
            verticalAlign: "center",
          });
      },
      button: (_n, k) => {
        if (k === "cancelButton") return btn("取消", leave, h.busy);
        if (k === "okButton")
          return btn(
            "确定",
            () =>
              void h.submit({ action: "exchange", key: o.id }).then((receipt) => {
                if (receipt) leave();
              }),
            !ok,
          );
      },
    });
  }
  function card(u: Original, o: Offer, rect: Rect) {
    const { items, name, reason, limit } = offerState(h, o);
    const key = o.id;
    const cost = o.costs[0]!;
    const hovered = [key + ".shopCard", key + ".buy"].includes(u.c.hovered ?? "");
    u.draw(
      "card",
      {
        visible: (_n, k) => {
          if (k === "buy") return hovered || selected === key;
          if (k === "exchangeTagWide") return !!limit;
          if (k === "notExchangeable" || k === "notExchangeable_eventBuyCount")
            return !!reason && reason !== "材料不足";
        },
        label: (_n, k) => {
          if (k === "shopCard") return null;
          if (k === "price") return String(cost.count);
          if (k === "exchangeTagLbl") return limit;
          if (k === "notExchangeable_eventBuyCount") return reason;
        },
        image: (_n, k) => (k === "priceType" ? u.c.texture("img_exchangeCoin_" + shop) : undefined),
        after: (n, k, r) => {
          if (k === "shopCard") {
            u.label(
              withAttributes({ ...n, name: "Label" }, { textAlign: "center" }),
              items[0]?.name ?? o.label,
              offset(r, 0, 2, r.width, 34),
            );
          }
          if (k === "item")
            u.item(items[0], r, name + "|" + goodsText(o.costs) + (limit ? " · " + limit : ""));
        },
        button: (_n, k) => {
          if (k === "shopCard")
            return btn(
              name,
              () => {
                selected = key;
                void rider.wear(items[0]);
                h.render();
              },
              h.busy,
              selected === key,
            );
          if (k === "buy")
            return btn(
              "兑换 " + name,
              () => {
                order = o;
                h.render();
              },
              h.busy,
            );
        },
      },
      rect,
      undefined,
      key,
    );
  }
  return {
    windows: {
      shop: exchange + "/stage_window@zz",
      card: exchange + "/shopCardBoomhillKoin@zz",
      purchase: "dialog2_/boomhillExchangeItem/boomhillExchangeItem@zz",
    },
    folders: [exchange, "stage_/mqShop"],
    dispose: () => rider.dispose(),
    leave,
    wheel: (step) => {
      if (!order) scroll(row + step);
    },
    key: (e) => {
      if (!order && ["ArrowUp", "ArrowDown"].includes(e.key)) {
        e.preventDefault();
        scroll(row + (e.key === "ArrowUp" ? -1 : 1));
      }
    },
    paint(u) {
      const all = list(),
        example = all[0]!;
      const hint = u.string("shop", "topGuideTxt_" + shop);
      u.draw("shop", {
        visible: (_n, k) => {
          if (k.startsWith("bg_") && k !== "bg_main") return k === "bg_" + shop;
          if (k === "itemListBar") return rows() > 0;
          if (k.startsWith("shopItemId")) return tabs.has(Number(k.slice(10)));
          if (k === "seasonPeriodDim") return !isOpen(example, h.now());
          if (["seasonRemainingDay", "seasonRemainingDayUnit", "seasonToTimeTxt"].includes(k))
            return !!example.until;
        },
        image: (_n, k) => (k === "priceType" ? u.c.texture("img_exchangeCoin_" + shop) : undefined),
        label: (_n, k) => {
          switch (k) {
            case "charName":
              return h.session.summary()?.account.nickname ?? "";
            case "curBoomhillKoin":
              return h.balance(example.costs[0]!).toLocaleString("zh-CN");
            case "seasonTitle_exchange":
              return tabs.get(shop);
            case "seasonGuideDetail":
              return hint;
            case "seasonToTimeTxt":
              return u.string("shop", "seasonToTimeTxt2");
            case "seasonRemainingDay":
              return String(Math.max(0, Math.ceil((example.until - h.now()) / 86400000)));
            case "seasonPeriod":
              return dates(example);
          }
        },
        after: (_n, k, r) => {
          if (k === "itemList") {
            for (const [i, o] of all.slice(row * 4, row * 4 + 12).entries())
              card(u, o, offset(r, (i % 4) * 230, Math.floor(i / 4) * 194, 230, 194));
          }
          if (k === "itemListBar") u.scroll(r, row, rows(), 3, scroll);
          if (k === "charKartPreview") rider.draw(u, r);
        },
        button: (_n, k) => {
          if (k.startsWith("shopItemId")) {
            const id = Number(k.slice(10));
            return btn(
              tabs.get(id)!,
              () => {
                shop = id;
                row = 0;
                selected = "";
                h.render();
              },
              h.busy,
              shop === id,
            );
          }
          if (k === "reset")
            return btn("初始状态", () => {
              selected = "";
              void rider.wear();
              h.render();
            });
          if (k === "goBackButton") return btn("退出", leave);
          if (k === "info") return btn("兑换说明", () => h.toast(hint.replace(/\[\/?color[^\]]*\]/g, "")));
        },
      });
      if (order) buy(u, order);
    },
  };
};

export const mixWindow: PageFactory = (h) => {
  const offers = h.view.catalog.offers.filter((o) => o.group === "mix");
  const groups = [...new Set(offers.map((o) => o.label))];
  let selected = offers.find((o) => isOpen(o, h.now())) ?? offers[0]!;
  function choose(o: Offer) {
    selected = o;
    h.render();
  }
  return {
    windows: {
      mix: "dialog/mix/mq_dialog@zz",
      tab: "dialog/mix/mixGroupBtn",
      slot: "gui_/windowTemplate/mixEntityCard",
      cost: "gui_/windowTemplate/mixRequireItemCard",
    },
    folders: ["dialog/mix", "gui_/windowTemplate"],
    paint(u) {
      const { items, name, reason, ok, limit } = offerState(h, selected);
      const list = offers.filter((o) => o.label === selected.label).sort((a, b) => a.order - b.order);
      u.draw("mix", {
        visible: (_n, k) => {
          if (k === "acquirePossible") return !reason;
          if (k === "acquireConditional") return reason === "材料不足";
          if (k === "acquireImpossible") return !!reason && reason !== "材料不足";
          if (k === "mixImpossibleLabel") return !!reason;
          if (k === "mixPossibleLabel" || k === "possiblePanel") return !reason;
        },
        label: (_n, k) => {
          if (k === "periodLabel") return dates(selected);
          if (k === "seletedItemNameLabel") return items[0]?.name;
          if (k === "mixImpossibleLabel") return reason === "材料不足" ? reason : "不可组合";
        },
        after: (_n, k, r) => {
          if (k === "mixNameList")
            groups.forEach((title, i) => {
              const group = offers.filter((o) => o.label === title);
              u.draw(
                "tab",
                {
                  visible: (_node, key) =>
                    key === "mixable" ? group.some((o) => offerState(h, o).ok) : undefined,
                  label: (_node, key) => (key === "mixNameLabel" ? null : undefined),
                  after: (n, key, box) => {
                    if (!key)
                      u.label(
                        withAttributes({ ...n, name: "Label" }, { textAlign: "left;vcenter" }),
                        title,
                        offset(box, 16, 0, box.width - 30),
                      );
                  },
                  button: (_node, key) =>
                    !key ? btn(title, () => choose(group[0]!), h.busy, selected.label === title) : undefined,
                },
                offset(r, 0, i * 53, 246, 52),
                undefined,
                "tab" + i,
              );
            });
          if (k === "itemSelector")
            list.forEach((o, i) => {
              const choice = offerState(h, o),
                rect = offset(r, (i % 3) * 188, Math.floor(i / 3) * 168, 188, 168);
              u.draw(
                "slot",
                {
                  visible: (_node, key) => (key === "possiblePanel" ? choice.ok : undefined),
                  image: (_node, key) =>
                    key === "mixEntityCard"
                      ? u.c.seriesSprite(
                          "mix_img_slotBG_",
                          o.id === selected.id ? 2 : inside(rect, u.pointer) ? 1 : 0,
                        )
                      : undefined,
                  after: (node, key, box) => {
                    if (key === "shopItemContainer") u.item(choice.items[0], box, choice.name);
                    if (key === "itemNameContainer")
                      u.c.drawRich(choice.items[0]?.name ?? "", box, {
                        size: 14,
                        color: "white",
                        align: "center",
                        verticalAlign: "center",
                      });
                  },
                  label: (_n, key) => (key === "itemNameLabel" ? null : undefined),
                  button: (_n, key) =>
                    key === "mixEntityCard" ? btn(choice.name, () => choose(o), h.busy) : undefined,
                },
                rect,
                undefined,
                o.id,
              );
            });
          if (k === "resultItem") u.item(items[0], r, [name, limit, reason].filter(Boolean).join("|"));
          if (k === "requireItemList")
            selected.costs.forEach((cost, i) => {
              u.draw(
                "cost",
                {
                  after: (_node, key, box) => {
                    if (key === "shopItemContainer")
                      u.item(cost, box, cost.name + "|持有 " + h.balance(cost) + " / " + cost.count);
                    if (key === "itemNameContainer")
                      u.c.drawRich(h.balance(cost) + " / " + cost.count, box, {
                        size: 14,
                        color: h.balance(cost) >= cost.count ? "white" : "#ff7269",
                        align: "center",
                        verticalAlign: "center",
                      });
                  },
                  label: (_node, key) => (key === "itemNameLabel" ? null : undefined),
                },
                offset(r, (i % 4) * 114, Math.floor(i / 4) * 116, 104, 106),
                undefined,
                "cost" + i,
              );
            });
          if (k === "okButton") u.tooltip(r, reason || limit);
        },
        button: (_n, k) =>
          k === "okButton"
            ? btn(
                "开始组合",
                () =>
                  void h.submit(
                    { action: "mix", key: selected.id },
                    "消耗" + goodsText(selected.costs) + "，组合" + name + "？",
                  ),
                !ok,
              )
            : undefined,
      });
    },
  };
};
