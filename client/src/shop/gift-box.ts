import type { BrowserAccountSession } from "../account/browser-session";
import { btn, inside, named, offset, Original, STAGE, type Rect } from "../season/original";
import { withAttributes, type BmlLibrary } from "../ui/bml-kit";
import { confirmGame } from "../ui/game-popups";
import { ensureFeatureResources } from "../ui/resource-panel";
import { Gifts, giftError, type Gift, type GiftAction } from "./gifts";
import { cachedShopCatalog, fetchShopCatalog } from "./shop-api";
import { formatDateTime, formatOfferTerm } from "./shop-model";

const folder = "stage_/giftBox";
type Options = {
  root: HTMLElement;
  session: BrowserAccountSession;
  library: BmlLibrary;
  close: () => void;
  changed?: () => void;
  play: () => void;
};
const title = (g: Gift) => g.name + " (" + formatOfferTerm(g) + ")";
// Do not interpret rider messages as BML formatting or line separators.
const plain = (s: string) => s.replaceAll("|", "｜").replaceAll("[", "［").replaceAll("]", "］");

export async function openGiftBox(o: Options) {
  const api = new Gifts(o.session);
  const [initial] = await Promise.all([api.list(), ensureFeatureResources(o.root, "gift")]);
  let box = initial,
    log = false,
    busy = false;
  const abort = new AbortController();
  const closed = () => abort.signal.aborted;
  const pages = () => Math.ceil(box.total / 8);
  const cancel = () => {
    if (!busy) o.close();
  };
  async function go(page: number) {
    if (closed() || busy || log || page < 0 || page >= pages()) return;
    busy = true;
    try {
      box = await api.list(page);
    } catch (e) {
      if (!closed()) u.toast(giftError(e));
    } finally {
      busy = false;
      if (!closed()) u.render();
    }
  }
  async function handle(g: Gift, action: GiftAction) {
    if (busy || closed()) return;
    busy = true;
    try {
      if (
        action === "drop" &&
        !(await confirmGame(
          u.string("box", "dropGift"),
          u.string("box", "askDropGift") + "|" + u.string("box", "dropGiftWarnMsg"),
          "确定",
          "取消",
          { ...o, signal: abort.signal, dim: true },
        ))
      )
        return;
      if (closed()) return;
      await api.resolve(g.id, action);
      o.changed?.();
      if (closed()) return;
      if (action !== "hide")
        u.toast(u.string("box", action === "receive" ? "receiveGiftSuccess" : "dropGiftSuccess"));
    } catch (e) {
      if (!closed()) u.toast(giftError(e));
    } finally {
      if (!closed()) {
        try {
          box = await api.list(box.page);
        } catch (e) {
          if (!closed()) u.toast(giftError(e));
        }
        busy = false;
        if (!closed()) u.render();
      }
    }
  }
  function details(u: Original, g: Gift) {
    if (!u.pointer) return;
    const item = cachedShopCatalog(o.session)?.items.find(
      (i) => i.category === g.category && i.itemId === g.itemId,
    );
    const values: Record<string, string> = {
      giftItemNameI: title(g),
      lblReceivedTime: formatDateTime(g.resolvedAt ?? g.createdAt),
      lblMessage: plain(g.message) || "-",
      lblGiftDesc: item?.desc ?? g.name,
    };
    const x = u.pointer.x > STAGE.width - 510 ? u.pointer.x - 496 : u.pointer.x + 16;
    const y = Math.max(0, Math.min(STAGE.height - 325, u.pointer.y + 16));
    // The runtime expands the tooltip to the height of its three containers.
    const desc = withAttributes(named(u.root("box"), "giftDesc"), {
      windowRect: "0 0 478 308",
      visible: "true",
    });
    u.draw(
      "box",
      {
        label: (_n, k) => values[k],
        draw: (n, k, r) => {
          if (k === "lblGiftDesc") {
            u.label(n, values[k]!, { ...r, width: r.width - 15, height: 96 }, true);
            return true;
          }
        },
      },
      offset(STAGE, x, y, 478, 308),
      desc,
      "description",
    );
  }
  function render(u: Original) {
    let hover: Gift | undefined;
    const turn = (key: boolean) => {
      log = key;
      u.render();
    };
    u.draw("box", {
      visible: (_n, k) => {
        if (k === "containerIncoming") return !log;
        if (k === "containerReceiveLog") return log;
        if (k === "giftDesc") return false;
      },
      label: (_n, k) => (k === "page" ? (pages() ? box.page + 1 : 0) + " / " + pages() : undefined),
      button: (_n, k) => {
        if (k === "Tab_Incoming") return btn("接收的礼物", () => turn(false), busy, !log);
        if (k === "Tab_ReceiveLog") return btn("已接受礼物", () => turn(true), busy, log);
        if (k === "prevPage") return btn("上一页", () => void go(box.page - 1), busy || !box.page);
        if (k === "nextPage")
          return btn("下一页", () => void go(box.page + 1), busy || box.page + 1 >= pages());
      },
      draw: (_n, k, r) => {
        if (k !== "giftGridSelector") return;
        const list = log ? box.history : box.incoming;
        const id = log ? "log" : "card";
        for (const [i, g] of list.entries()) {
          const h = log ? 76 : 86;
          const rect = offset(r, (i % 2) * 484, Math.floor(i / 2) * (h + 6), 478, h);
          if (inside(rect, u.pointer)) hover = g;
          const labels: Record<string, string> = {
            lblGiftTitleBody: title(g),
            lblRcvdGiftTitle: title(g),
            lblRider: u.string("box", "sender"),
            lblRiderBody: plain(g.sender),
            lblRcvdRider: plain(g.sender),
          };
          u.draw(
            id,
            {
              visible: (_n, k) => (k === "wndGiftBox" ? true : undefined),
              label: (_n, k) => labels[k],
              button: (_n, k) => {
                if (k === "btnReceive") return btn("接收", () => void handle(g, "receive"), busy);
                if (k === "btnDelete") return btn("丢弃", () => void handle(g, "drop"), busy);
                if (k === "btnRcvdRemove") return btn("删除记录", () => void handle(g, "hide"), busy);
              },
              after: (_n, k, q) => {
                if (k === "pnlGiftBoxIcon") u.item(g, q, "");
              },
            },
            rect,
            undefined,
            "gift" + i,
          );
        }
        return true;
      },
    });
    if (hover) details(u, hover);
  }
  const u = await Original.load({
    ...o,
    title: "礼物箱",
    folders: [folder],
    windows: { box: folder + "/mq_window@zz", card: folder + "/giftcard@zz", log: folder + "/receivelog@zz" },
    paint: render,
    cancel,
    wheel: (s) => void go(box.page + s),
    key: (e) => {
      if (busy) return;
      if (e.key === "PageUp" || e.key === "PageDown") void go(box.page + (e.key === "PageUp" ? -1 : 1));
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        log = e.key === "ArrowRight";
        u.render();
      }
    },
  });
  u.render();
  void fetchShopCatalog(o.session)
    .then(() => u.queue())
    .catch(() => {});
  return {
    dispose() {
      abort.abort();
      u.dispose();
    },
  };
}
