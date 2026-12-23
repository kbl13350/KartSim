import { tr } from "../i18n/locale";
import type { BatterySummary } from "../account/account-session";
import { formatAmount } from "./shop-model";

export function batteryBreakdown(b: BatterySummary, price = 0, gift = false) {
  const activity = gift ? b.activity : Math.max(0, b.activity - price);
  const paid = b.paid - (gift ? price : Math.max(price - b.activity, 0));
  return tr("活动 {0} / 付费 {1}", { "0": formatAmount(activity), "1": formatAmount(paid) });
}

/** The expiry in the shop's eCoinExpireAlt is the last Beijing calendar
 * date the balance can be used. The API sends the exclusive boundary. */
export function batteryTip(b: BatterySummary): string {
  const detail = batteryBreakdown(b);
  if (!b.expiring || !b.expiresAt) return detail;
  const end = new Date(b.expiresAt - 1 + 8 * 3600000);
  return (
    detail +
    "\n" +
    tr("其中有{0}个活动电池到期删除时间为{1}/{2}/{3} 23:59:59，请提前使用", {
      "0": formatAmount(b.expiring),
      "1": String(end.getUTCFullYear()),
      "2": String(end.getUTCMonth() + 1),
      "3": String(end.getUTCDate()),
    })
  );
}
