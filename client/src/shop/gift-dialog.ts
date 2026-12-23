import { tr } from "../i18n/locale";
import type { BrowserAccountSession } from "../account/browser-session";
import { MessengerApi } from "../messenger/messenger-api";
import { Original, btn, offset, attr, STAGE, type Node, type Rect } from "../season/original";
import { formatSb, type BmlLibrary, withAttributes } from "../ui/bml-kit";
import { myRoomHudColor, myRoomHudTextRender } from "../ui/my-room-hud";
import { ensureFeatureResources } from "../ui/resource-panel";
import { batteryBreakdown, batteryTip } from "./batteries";
import { Gifts, giftError } from "./gifts";
import type { ShopItem, ShopOffer } from "./shop-catalog";
import { formatAmount, formatOfferTerm, orderedOffers } from "./shop-model";

const folder = "dialog2_/giveGift",
  confirmation = "dialog2_/giveGiftConfirm";
const base = { size: 14, align: "left", verticalAlign: "center", color: "rgb(42,55,80)" } as const;
type Control = "cmbStock" | "cmbFriendList";
type Options = {
  root: HTMLElement;
  session: BrowserAccountSession;
  library: BmlLibrary;
  item: ShopItem;
  offer?: ShopOffer;
  play?: () => void;
  signal: AbortSignal;
  done(message?: string): void;
};

// Only the text caret and IME are native. DefaultEdit and all text geometry
// come from the mounted giveGift@zz edit controls.
function field(label: string) {
  const input = document.createElement("input");
  input.autocomplete = "off";
  input.setAttribute("aria-label", tr(label));
  input.spellcheck = false;
  return input;
}
function place(u: Original, n: Node, r: Rect, input: HTMLInputElement) {
  input.maxLength = Number(attr(n, "maxChar"));
  const size = myRoomHudTextRender(attr(n, "textRender")).size;
  const scale = u.c.canvas.clientHeight / STAGE.height;
  Object.assign(input.style, {
    position: "absolute",
    left: (100 * (r.x + 7)) / STAGE.width + "%",
    top: (100 * r.y) / STAGE.height + "%",
    width: (100 * (r.width - 14)) / STAGE.width + "%",
    height: (100 * r.height) / STAGE.height + "%",
    color: myRoomHudColor(attr(n, "textColor")),
    font: `bold ${size * scale}px "${u.c.shared.fontFamily}"`,
    border: "0",
    padding: "0",
    background: "transparent",
    outline: "none",
    margin: "0",
  });
}

export async function openGiftDialog(o: Options) {
  const { session, item, signal } = o;
  const offers = orderedOffers(item).filter((x) => x.currency === "coupon");
  let offer = offers.find((x) => x.offerId === o.offer?.offerId) ?? offers[0];
  if (!offer) return o.done(tr("赠送功能仅可使用付费电池。"));
  const api = new Gifts(session);
  const rider = field("接收人"),
    message = field("寄语");
  const names = new MessengerApi(session)
    .state()
    .then((x) => x.friends.map((f) => f.nickname))
    .catch(() => []);
  await Promise.all([ensureFeatureResources(o.root, "gift"), session.refresh()]);
  if (signal.aborted) return;
  let busy = false,
    confirm = false,
    combo: Control | undefined,
    first = 0;
  let friends: string[] = [];
  const cancel = () => {
    if (busy) return;
    if (combo) {
      combo = undefined;
      u.render();
      return;
    }
    if (confirm) {
      confirm = false;
      u.render();
      return;
    }
    o.done();
  };
  const submit = async () => {
    if (signal.aborted || busy || !offer || combo) return;
    if (!confirm) {
      const name = rider.value.trim();
      if (!name) {
        rider.focus();
        return u.toast(u.string("gift", "invalidRider"));
      }
      if (name === session.summary()?.account.nickname) return u.toast(u.string("gift", "selfGiftError"));
      const b = session.summary()?.batteries;
      if (!b || b.paid < offer.price) return u.toast(u.string("gift", "giftPaidBatteryOnlyGuide"));
      rider.blur();
      message.blur();
      confirm = true;
      u.render();
      return;
    }
    busy = true;
    u.render();
    try {
      const receipt = await api.send(offer, rider.value, message.value);
      if (!signal.aborted)
        o.done(
          u
            .string("gift", "giveGiftSuccessMsgFormat")
            .replace("%1!s!", receipt.recipient)
            .replace("%2!s!", receipt.name),
        );
    } catch (err) {
      if (signal.aborted) return;
      busy = false;
      confirm = false;
      u.toast(giftError(err));
      u.render();
      void session.refresh().catch(() => {});
    }
  };
  const price = (x: ShopOffer) => formatOfferTerm(x, item) + "  " + formatAmount(x.price) + tr("电池");
  const values = (id: Control) => (id === "cmbStock" ? offers.map(price) : friends);
  function toggle(id: Control) {
    if (busy || confirm) return;
    combo = combo === id ? undefined : id;
    first = 0;
    if (!values(id).length) {
      combo = undefined;
      u.toast("好友列表为空，请输入接收人。");
    }
    u.render();
  }
  const pageSize = (id: Control) => (id === "cmbStock" ? 4 : 6);
  function select(id: Control, i: number) {
    if (id === "cmbStock") offer = offers[i]!;
    else rider.value = friends[i]!;
    combo = undefined;
    u.render();
  }
  function list(u: Original, id: Control, r: Rect) {
    const names = values(id),
      count = Math.min(names.length, pageSize(id));
    const box = offset(r, 0, r.height, r.width, 12 + count * 22);
    u.modal();
    u.c.addButton("dismiss", STAGE, "收起", cancel);
    u.c.drawFrame("DefaultEdit", 0, box);
    const overflow = names.length > count;
    if (overflow)
      u.scroll(
        offset(box, box.width - 16, 4, 12, box.height - 8),
        first,
        names.length - count,
        count,
        (v) => {
          first = v;
          u.render();
        },
      );
    for (let row = 0; row < count; row++) {
      const i = row + first;
      const text = names[i]!;
      const rect = offset(box, 6, 6 + row * 22, box.width - (overflow ? 24 : 12), 22);
      const key = "choice" + i;
      u.c.drawFrame("ComboSelectButton", u.c.state(key), rect);
      u.c.drawRich(text, offset(rect, 6, 0), base);
      u.c.addButton(key, rect, text, () => select(id, i));
    }
  }
  function draw(u: Original) {
    const user = session.summary(),
      wallet = user?.wallet,
      b = user?.batteries,
      unit = offer!;
    const after = (wallet?.coupon ?? 0) - unit.price;
    const labels: Record<string, string> = {
      itemName: item.name,
      myCash: formatAmount(wallet?.coupon ?? 0),
      afterCash: formatAmount(after),
      myCashDetail: b ? batteryBreakdown(b) : "",
      afterCashDetail: b ? batteryBreakdown(b, unit.price, true) : "",
      myLucci: formatAmount(wallet?.lucci ?? 0),
      afterLucci: formatAmount(wallet?.lucci ?? 0),
      lblStockString: item.name,
      lblPriceString: price(unit),
      lblAlertString1: u.string("verify", "giveGiftAlert1"),
      lblAlertString2: formatSb(u.string("verify", "giveGiftAlert2"), rider.value.trim()),
    };
    rider.hidden = message.hidden = confirm || !!combo;
    const which = confirm ? "verify" : "gift";
    let dropdown: Rect | undefined;
    u.draw(which, {
      label: (n, k) =>
        n.name === "CaptionWindow"
          ? u.string(which, confirm ? "giftConfirmCaption" : "giveGift")
          : k === "txtRiderId"
            ? combo
              ? rider.value
              : ""
            : k === "txtGiftMessage"
              ? combo
                ? message.value
                : ""
              : labels[k],
      button: (_n, k) => {
        if (k === "okButton") return btn(confirm ? "确定" : "赠送礼物", () => void submit(), busy);
        if (k === "cancelButton") return btn("取消", cancel, busy);
        if (k === "cashButton")
          return btn("电池兑换", () => u.toast(u.string("gift", "giftPaidBatteryOnlyGuide")), busy);
        if (k === "cmbStock" || k === "cmbFriendList")
          return btn(k === "cmbStock" ? "选择期限" : "赠送给好友", () => toggle(k));
      },
      after: (n, k, r) => {
        if (k === "itemPanel") u.item({ ...item, count: unit.count, days: unit.days }, r);
        if (k === "txtRiderId") place(u, n, r, rider);
        if (k === "txtGiftMessage") place(u, n, r, message);
        if (k === "myCashDetail" && b) u.tooltip({ ...r, width: 270 }, batteryTip(b));
        if (k === "listStock")
          u.c.drawRich(
            item.name + "   " + formatOfferTerm(unit, item),
            offset(r, 10, 6, r.width - 20, 22),
            base,
          );
        if (k === "cmbStock" || k === "cmbFriendList") {
          if (combo === k) dropdown = r;
          u.c.drawRich(
            k === "cmbStock" ? price(unit) : u.string("gift", "addFromFriendList"),
            offset(r, 8, 0, r.width - 32),
            base,
          );
          const arrow = offset(r, r.width - 23, 3, 20, 20);
          u.c.drawFrame("ComboInnerDropDownButton", u.c.state("gift." + k), arrow);
          const icon = u.c.texture("dropDownButton");
          if (icon) u.ctx.drawImage(icon, 0, 0, 16, 16, arrow.x + 2, arrow.y + 2, 16, 16);
        }
      },
      draw: (n, k, r) => {
        // In giveGift the client uses two-pixel right/left anchors. These
        // labels intentionally extend beyond their declared label width.
        if (n.name === "Label" || n.name === "ColorLabel") {
          const value = labels[k] ?? u.string(which, /^#sb\((.+)\)$/.exec(attr(n, "text") ?? "")?.[1] ?? "");
          if (value && r.width <= 7) {
            const right = attr(n, "textAlign")?.includes("right");
            u.c.drawLabel(
              withAttributes(n, { textColor: attr(n, "textColor") ?? "255 42 55 80" }),
              value,
              offset(r, right ? r.width - 300 : 0, 0, 300, 20),
            );
            return true;
          }
        }
      },
    });
    if (combo && dropdown) list(u, combo, dropdown);
  }
  const u = await Original.load({
    library: o.library,
    root: o.root,
    session,
    title: "赠送礼物",
    folders: [folder, confirmation],
    windows: { gift: folder + "/giveGift@zz", verify: confirmation + "/giveGiftConfirm@zz" },
    cancel,
    play: o.play,
    key: (e) => {
      if (e.key === "Enter" && !e.repeat && !e.isComposing) {
        e.preventDefault();
        if (combo) select(combo, first);
        else if (e.target === rider) message.focus();
        else void submit();
      }
    },
    wheel: (step) => {
      if (!combo) return;
      first = Math.max(0, Math.min(values(combo).length - pageSize(combo), first + step));
      u.render();
    },
    paint: draw,
  });
  if (signal.aborted) {
    u.dispose();
    return;
  }
  u.c.element.append(rider, message);
  const unsubscribe = session.subscribe(() => u.queue());
  signal.addEventListener(
    "abort",
    () => {
      unsubscribe();
      u.dispose();
    },
    { once: true },
  );
  void names.then((rows) => {
    if (!signal.aborted) {
      friends = rows;
      u.queue();
    }
  });
  u.render();
  rider.focus();
}
