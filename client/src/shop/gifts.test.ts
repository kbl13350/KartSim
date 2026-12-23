import test from "node:test";
import assert from "node:assert/strict";
import { AccountServiceError, parseAccountSummary } from "../account/account-api";
import { batteryBreakdown, batteryTip } from "./batteries";
import { Gifts, giftError } from "./gifts";
import type { ShopOffer } from "./shop-catalog";
import { summary } from "./shop-test-fixtures";

const b = { paid: 50, activity: 100, expiring: 60, expiresAt: Date.parse("2027-01-01T00:00:00+08:00") };
test("电池明细不增加余额，普通兑换先抵扣活动电池，礼物只用付费部分", () => {
  const account = summary({ coupon: 150, lucci: 123, koin: 50 });
  assert.deepEqual(parseAccountSummary({ ...account, batteries: b }).batteries, b);
  assert.equal(parseAccountSummary({ ...account, batteries: { ...b, paid: 100 } }).batteries, undefined);
  assert.equal(parseAccountSummary({ ...account, batteries: { ...b, expiring: 101 } }).batteries, undefined);
  assert.equal(batteryBreakdown(b, 120), "活动 0 / 付费 30");
  assert.equal(batteryBreakdown(b, 30), "活动 70 / 付费 50");
  assert.equal(batteryBreakdown(b, 30, true), "活动 100 / 付费 20");
  assert.match(batteryTip(b), /60个活动电池到期删除时间为2026\/12\/31 23:59:59/);
});

test("发送礼物重试保留请求号，改变收件人、寄语或商品重新确认", async () => {
  const requests: { requestId: string }[] = [];
  let success = false,
    refreshes = 0,
    updates = 0;
  const api = new Gifts({
    requestJson: async (path, init) => {
      if (path.endsWith("/resolve")) return {};
      requests.push(JSON.parse(String(init?.body)));
      if (!success) throw new AccountServiceError("DATA_SERVICE_UNAVAILABLE");
      return { gift: { id: 5 }, summary: { ...summary({ coupon: 150, lucci: 0, koin: 0 }), batteries: b } };
    },
    refresh: async () => {
      refreshes++;
    },
    applySummary: (account) => {
      updates++;
      assert.deepEqual(account.batteries, b);
    },
  });
  const offer: ShopOffer = {
    offerId: "s4567",
    price: 20,
    days: 0,
    count: 50,
    currency: "coupon",
    source: "original",
  };
  for (let i = 0; i < 2; i++) await assert.rejects(api.send(offer, "测试车手", "圣诞快乐"));
  await assert.rejects(api.send(offer, "测试车手2", "圣诞快乐"));
  await assert.rejects(api.send(offer, "测试车手2", "加油"));
  success = true;
  assert.equal((await api.send({ ...offer, offerId: "s4568" }, "测试车手2", "加油")).id, 5);
  assert.equal(new Set(requests.map((r) => r.requestId)).size, 4);
  assert.deepEqual(requests[0], requests[1]);
  assert.equal(updates, 1);
  await api.resolve(5, "receive");
  await api.resolve(5, "hide");
  assert.equal(refreshes, 1);
  assert.equal(giftError(new AccountServiceError("PAID_BATTERY_REQUIRED")), "赠送功能仅可使用付费电池。");
});
