import { dates, isOpen, type PixelRound, type Result } from "./api";
import { pixelWindows, pixelGame } from "./pixel";
import { attr, btn } from "./original";
import type { PageFactory } from "./window";

export const pixelWindow: PageFactory = (h) => {
  let game: ReturnType<typeof pixelGame> | undefined, result: Result | undefined;
  function play(round: PixelRound) {
    if (game || h.signal.aborted) return;
    game = pixelGame(
      round,
      () => h.now(),
      () => h.render(),
      async (moves) => {
        const receipt = await h.submit({ action: "pixelEnd", key: round.key, moves }, undefined, true);
        if (!receipt) {
          if (h.now() > round.end + 90000) {
            game?.dispose();
            game = undefined;
            h.render();
          }
          throw Error("等待结算");
        }
        result = receipt;
        game?.dispose();
        game = undefined;
        h.render();
      },
      leave,
    );
  }
  async function start(index: number) {
    if (h.busy) return;
    const {
      account,
      catalog: { pixel },
    } = h.view;
    if (account.state.pixel && h.now() <= account.state.pixel.end + 90000) return play(account.state.pixel);
    if (!isOpen(pixel, h.now())) return h.toast("活动时间 " + dates(pixel));
    if (h.balance(pixel.cost) < pixel.cost.count)
      return h.toast("像素代币不足！参与活动或完成任务可获得像素代币哦！");
    const receipt = await h.submit({ action: "pixelStart", index }, undefined, true);
    if (receipt?.round) play(receipt.round);
  }
  function leave() {
    if (h.busy) return;
    if (!game) return h.close();
    void h.confirm("离开后倒计时仍会继续，可在当前标签页恢复。确定退出游戏吗？").then((yes) => {
      if (yes) h.close();
    });
  }
  const levels = ["easy", "normal", "hard"];
  return {
    windows: pixelWindows,
    ready() {
      const round = h.view.account.state.pixel;
      if (round && h.now() <= round.end + 90000) play(round);
    },
    paint(u) {
      if (game) return game.paint(u);
      const { catalog: d } = h.view;
      if (result) {
        const reward = d.rewards[result.stocks?.[0] ?? 0];
        u.draw("result", {
          visible: (n, k) => {
            if (k === "curScore") return true;
            if (k === "noResult") return !reward;
            if (
              k === "rewardStockItem" ||
              k === "rewardStockName" ||
              attr(n, "texture") === "imgRewardBg_win"
            )
              return !!reward;
          },
          label: (_n, k) => {
            if (k === "curScore") return String(result!.score ?? 0).padStart(4, "0");
            if (k === "rewardStockName") return reward?.name;
          },
          after: (_n, k, r) => {
            if (k === "rewardStockItem") u.item(reward?.items[0], r);
          },
          button: (_n, k) =>
            k === "ok"
              ? btn("确定", () => {
                  result = undefined;
                  h.render();
                })
              : undefined,
        });
        return;
      }
      u.draw("intro", {
        label: (_n, k) => {
          if (k === "userItemCount") return String(h.balance(d.pixel.cost));
          if (k.endsWith("ItemCount")) return String(d.pixel.cost.count);
        },
        button: (_n, k) => {
          if (k === "closeButton") return btn("关闭", leave);
          const index = levels.indexOf(k);
          if (index >= 0) return btn(u.string("intro", k), () => void start(index + 1), h.busy);
        },
      });
    },
    key: (e) => game?.key(e),
    leave,
    dispose: () => game?.dispose(),
  };
};
