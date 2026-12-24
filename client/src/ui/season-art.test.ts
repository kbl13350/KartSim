import assert from "node:assert/strict";
import test from "node:test";
import { lobbyAnnouncement, lobbyIllustrations, loadingArt, startupIllustration } from "./season-art";

test("启动、比赛和主界面使用同一期客户端插图，跨北京时间六点按秒切换", () => {
  const start = Date.parse("2026-12-17T06:00:00+08:00");
  const close = Date.parse("2027-01-07T06:00:00+08:00");
  assert.equal(lobbyAnnouncement(start - 1), undefined);
  assert.equal(lobbyAnnouncement(start)?.name, "20261217_판다테마이벤트팝업");
  assert.equal(lobbyAnnouncement(close - 1)?.name, "20261217_판다테마이벤트팝업");
  assert.equal(lobbyAnnouncement(close), undefined);
  for (const width of [1400, 1600, 1920]) {
    assert.equal(loadingArt(start, width), `2026판다_로딩페이지_${width}`);
    assert.equal(loadingArt(close - 1, width), `2026판다_로딩페이지_${width}`);
    assert.equal(loadingArt(close, width), `default_${width}`);
  }
  assert.equal(startupIllustration(start), "/ui/loading/panda-1600.png");
});

test("三期轮播沿用客户端顺序，到期图不重复出现", () => {
  const change = Date.parse("2026-12-24T06:00:00+08:00");
  const first = lobbyIllustrations(change - 1),
    second = lobbyIllustrations(change);
  assert.equal(first.length, 9);
  assert.equal(second.length, 11);
  assert.equal(second[0], "판다 테마 업데이트 프로모션");
  assert.equal(second.includes("크리스마스 선물 꾸러미 프로모션"), true);
  assert.equal(first.includes("크리스마스 선물 꾸러미 프로모션"), false);
  assert.equal(new Set(second).size, second.length);
  assert.deepEqual(lobbyIllustrations(Date.parse("2027-03-05T06:00:00+08:00")), ["붐힐 교환소"]);
  assert.deepEqual(lobbyIllustrations(Date.parse("2027-04-22T10:00:00+08:00")), []);
});
