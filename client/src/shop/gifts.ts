import { errorCode, parseAccountSummary } from "../account/account-api";
import type { BrowserAccountSession } from "../account/browser-session";
import { tr } from "../i18n/locale";
import { newRequestId } from "./shop-api";
import type { ShopOffer } from "./shop-catalog";

export interface Gift {
  id: number;
  sender: string;
  recipient: string;
  message: string;
  name: string;
  offerId: string;
  price: number;
  category: number;
  itemId: number;
  count: number;
  days: number;
  createdAt: number;
  state: "pending" | "received" | "dropped";
  resolvedAt?: number;
}
export interface GiftBox {
  incoming: Gift[];
  history: Gift[];
  total: number;
  page: number;
}
export type GiftAction = "receive" | "drop" | "hide";

export function giftError(error: unknown): string {
  const messages: Record<string, string> = {
    PAID_BATTERY_REQUIRED: "赠送功能仅可使用付费电池。",
    DUPLICATE_GIFT: "对方车手的车库或礼品盒中已拥有此商品",
    SELF_GIFT: "不能自己给自己送礼物",
    PLAYER_NOT_FOUND: "不存在或已删除的车手",
    GIFT_NOT_FOUND: "未找到该礼物，请刷新礼物箱。",
    GIFT_RESOLVED: "该礼物已经处理过了。",
    BLOCKED_TARGET: "无法向该车手赠送礼物。",
    QUANTITY_LIMIT: "道具数量已达上限。",
    EXP_REQUIRED: "经验不足，无法赠送。",
    PRICE_CHANGED: "价格已变化，请刷新商店后重试。",
    VEHICLE_DISABLED: "当前车辆已下架。",
    OFFER_NOT_FOUND: "当前商品已下架。",
    REQUEST_ID_CONFLICT: "本次操作的内容已经变更，请重新确认。",
    LOGIN_REQUIRED: "请重新登录。",
  };
  return tr(messages[errorCode(error) ?? ""] ?? "暂时无法确认操作结果，请重试。");
}

const path = "/api/shop/gifts";
export class Gifts {
  constructor(
    private readonly session: Pick<BrowserAccountSession, "requestJson" | "applySummary" | "refresh">,
  ) {}
  private pending?: { key: string; id: string };
  async list(page = 0) {
    return (await this.session.requestJson(path + "?page=" + page)) as GiftBox;
  }
  async send(offer: ShopOffer, recipient: string, message: string) {
    const data = {
      recipient: recipient.trim(),
      message: message.trim(),
      offerId: offer.offerId,
      expectedPrice: offer.price,
    };
    const key = JSON.stringify(data);
    if (key !== this.pending?.key) this.pending = { key, id: newRequestId() };
    const body = JSON.stringify({ ...data, requestId: this.pending.id });
    const result = (await this.session.requestJson(path + "/send", { method: "POST", body })) as {
      gift: Gift;
      summary: unknown;
    };
    this.session.applySummary(parseAccountSummary(result.summary));
    this.pending = undefined;
    return result.gift;
  }
  async resolve(id: number, action: GiftAction) {
    await this.session.requestJson(path + "/resolve", {
      method: "POST",
      body: JSON.stringify({ id, action }),
    });
    if (action === "receive") await this.session.refresh().catch(() => {});
  }
}
