import { activeBrowserSession } from "../account/account-runtime";
import { errorCode } from "../account/account-api";
import type { BrowserAccountSession } from "../account/browser-session";
import { tr } from "../i18n/locale";
import { place } from "../season/edit";
import { Original, btn, offset, STAGE, type Rect } from "../season/original";
import { formatSb, type BmlLibrary } from "../ui/bml-kit";
import { confirmGame, showGameMessage, showGameToast } from "../ui/game-popups";
import { ensureFeatureResources } from "../ui/resource-panel";
import type { CoupleEvent } from "./myroom-connection";

type Rider = { accountId: string; nickname: string; slot: number };
type CoupleState = {
  partner: { accountId: string; nickname: string; since: number } | null;
  riders: Rider[];
  proposal: { id: number; peer: Rider; out: boolean; message: string; until: number } | null;
};
type Options = {
  root: HTMLElement;
  library: BmlLibrary;
  signal: AbortSignal;
  rider?: string;
  item?: number;
  event?: CoupleEvent;
};
const endpoint = "/api/myroom/couple";
const folder = "dialog2_/couple/";
const errors: Record<string, string> = {
  COUPLE_ROOM_REQUIRED: "errorDeclareLoveAtMyRoom",
  COUPLE_PENDING: "declareLoveErrorMsg3",
  COUPLE_GONE: "errorDeclareeLoveTimeout",
  COUPLE_UNAVAILABLE: "declareLoveErrorMsg4",
  ITEM_NOT_ENOUGH: "errorNoHaveLoveCard",
  BLOCKED_TARGET: "declareLoveErrorMsg4",
  ALREADY_PAIRED: "declareLoveErrorMsg2",
  PARTNER_CHANGED: "msgServiceUnavailableBreakCouple",
};
const current = new WeakMap<
  BrowserAccountSession,
  { stop: () => void; proposal?: number; answering?: boolean }
>();
const plain = (s: string) => s.replaceAll("|", "｜").replaceAll("[", "［").replaceAll("#sb(", "＃sb(");
const base = { size: 14, align: "left", verticalAlign: "center", color: "rgb(42,55,80)" } as const;

// The socket delivers the resolution to both players. It can arrive before
// the answering HTTP request completes. Keep only one prompt per account.
export async function openCouple(o: Options) {
  const session = activeBrowserSession();
  if (!session || o.signal.aborted) return;
  const { event } = o;
  const old = current.get(session);
  if (old && !event) return;
  if (event && event.id && old?.proposal && event.id < old.proposal) return;
  const dismissed = old?.answering && old.proposal === event?.id && event?.event !== "accepted";
  old?.stop();
  if (dismissed) return;
  const controller = new AbortController();
  const { signal } = controller;
  const stop = () => controller.abort();
  const view: { stop: () => void; proposal?: number; answering?: boolean } = { stop, proposal: event?.id };
  current.set(session, view);
  o.signal.addEventListener("abort", stop, { once: true });
  let ui: Original | undefined;
  signal.addEventListener(
    "abort",
    () => {
      o.signal.removeEventListener("abort", stop);
      ui?.dispose();
      if (current.get(session) === view) current.delete(session);
    },
    { once: true },
  );
  const closeOnAbort = new Promise<void>((resolve) =>
    signal.addEventListener("abort", () => resolve(), { once: true }),
  );
  const popup = { root: o.root, library: o.library, signal, dim: true };
  const send = async (body: Record<string, unknown>) =>
    (await session.requestJson(endpoint, { method: "POST", body: JSON.stringify(body) })) as CoupleState;
  const refresh = () => session.refresh().catch(() => undefined);
  let page: "select" | "request" | "accept" | "broken" = "select";
  const sb = (k: string) => ui!.string(page, k);
  let state: CoupleState = { riders: [], partner: null, proposal: null };
  let visible = false;
  let selected: Rider | undefined,
    busy = false,
    combo = false,
    first = 0,
    label = "";
  const message = document.createElement("textarea");
  message.setAttribute("aria-label", tr("爱的告白"));
  message.spellcheck = false;
  const fail = (error: unknown) => {
    if (!signal.aborted)
      showGameToast(
        (ui && sb(errors[errorCode(error) ?? ""] ?? "")) || "操作失败，请稍后再试。",
        2700,
        popup,
      );
  };
  function showAccepted(name: string) {
    visible = true;
    page = "accept";
    label = formatSb(sb("acceptMsg"), plain(name), 1);
    ui!.render();
    void refresh();
  }
  async function submit(yes: boolean) {
    if (busy || signal.aborted) return;
    if (combo) {
      combo = false;
      ui!.render();
      return;
    }
    if (page !== "request" && (!yes || page !== "select")) {
      stop();
      return;
    }
    busy = true;
    ui!.render();
    try {
      if (page === "request") {
        const p = state.proposal!;
        view.answering = true;
        const result = await send({ action: yes ? "accept" : "decline", id: p.id });
        if (signal.aborted) return;
        if (yes && result.partner) showAccepted(result.partner.nickname);
        else stop();
      } else if (selected) {
        const result = await send({
          action: "send",
          accountId: selected.accountId,
          message: message.value.trim(),
        });
        if (signal.aborted) return;
        view.proposal = result.proposal?.id;
        ui!.toast(sb("declareLoveErrorMsg1"));
        stop();
      }
    } catch (err) {
      fail(err);
      if (page === "request") stop();
    } finally {
      busy = false;
      if (!signal.aborted) ui!.render();
    }
  }
  const cancel = () => void submit(false);
  function list(u: Original, r: Rect) {
    const rows = state.riders,
      count = Math.min(6, rows.length);
    const box = offset(r, 0, r.height, r.width, count * 22 + 12);
    u.modal();
    u.c.addButton("dismiss", STAGE, "收起", cancel);
    u.c.drawFrame("DefaultEdit", 0, box);
    if (rows.length > count)
      u.scroll(offset(box, box.width - 16, 4, 12, box.height - 8), first, rows.length - count, count, (v) => {
        first = v;
        u.render();
      });
    rows.slice(first, first + count).forEach((row, i) => {
      const key = "rider-" + row.slot;
      const rect = offset(box, 6, 6 + 22 * i, box.width - (rows.length > count ? 24 : 12), 22);
      u.c.drawFrame("ComboSelectButton", u.c.state(key, false, selected === row), rect);
      u.c.drawRich(plain(row.nickname), offset(rect, 6, 0), base);
      u.c.addButton(key, rect, row.nickname, () => {
        selected = row;
        combo = false;
        u.render();
        message.focus();
      });
    });
  }
  function paint(u: Original) {
    if (!visible) return;
    message.hidden = page !== "select" || combo;
    message.disabled = busy;
    let dropdown: Rect | undefined;
    u.draw(page, {
      label: (_, k) =>
        k === "lblMsg" ? label : k === "message" ? (combo ? plain(message.value) : "") : undefined,
      button: (_, k) => {
        if (k === "okButton")
          return btn(
            page === "request" ? "接受告白" : page === "select" ? "爱的告白" : "确定",
            () => void submit(true),
            busy,
          );
        if (k === "cancelButton") return btn(page === "request" ? "拒绝告白" : "取消", cancel, busy);
        if (k === "cmbItemList")
          return btn(
            "选择车手",
            () => {
              combo = !combo;
              first = 0;
              u.render();
            },
            busy,
          );
      },
      after: (n, k, r) => {
        if (n.name === "ItemWindow") u.item({ name: "情侣对戒", category: 23, itemId: 5, count: 1 }, r);
        if (k === "message") place(u, n, r, message);
        if (k === "cmbItemList") {
          u.c.drawFrame("DefaultEdit", 0, r);
          u.c.drawRich(plain(selected?.nickname ?? ""), offset(r, 7, 0, r.width - 30), base);
          const arrow = offset(r, r.width - 21, 1, 20, 20);
          u.c.drawFrame("ComboInnerDropDownButton", u.c.state("select." + k), arrow);
          const icon = u.c.texture("dropDownButton");
          if (icon) u.ctx.drawImage(icon, 0, 0, 16, 16, arrow.x + 2, arrow.y + 2, 16, 16);
          if (combo) dropdown = r;
        }
      },
    });
    if (combo && dropdown) list(u, dropdown);
  }
  try {
    await ensureFeatureResources(o.root, "couple");
    if (signal.aborted) return;
    const needsState = !event || event.event === "letter";
    if (needsState) {
      state = (await session.requestJson(endpoint)) as CoupleState;
      if (event && state.proposal?.id !== event.id) return;
      if (signal.aborted) return;
      await refresh();
    }
    if (signal.aborted) return;
    ui = await Original.load({
      library: o.library,
      root: o.root,
      session,
      title: "情侣",
      folders: [folder.slice(0, -1)],
      windows: {
        select: [folder + "mqSelectRider@zz", "selectRider_stringBag"],
        request: [folder + "mqRequesting@zz", "requesting_stringBag"],
        accept: [folder + "mqAccept@zz", "accept_stringBag"],
        broken: [folder + "mqBroken@zz", "accept_stringBag"],
      },
      cancel,
      paint,
      wheel: (step) => {
        if (combo) {
          first = Math.max(0, Math.min(first + step, state.riders.length - 6));
          ui?.render();
        }
      },
    });
    if (signal.aborted) {
      ui.dispose();
      return;
    }
    ui.c.element.append(message);
    message.hidden = true;
    if (event?.event === "accepted") showAccepted(event.nickname ?? "");
    else if (event?.event === "broken" || event?.event === "declined") {
      visible = true;
      page = "broken";
      label =
        event.event === "declined"
          ? sb("declineCoupleMsg")
          : formatSb(sb("brokenCoupleMsgFormat"), plain(event.nickname ?? ""));
      ui.render();
      void refresh();
    } else if (event?.event === "expired" || event?.event === "cancelled") {
      ui.toast(sb(event.event === "expired" ? "declareLoveErrorMsg8" : "declareLoveErrorMsg4"));
      return;
    } else if (state.proposal) {
      const p = state.proposal;
      view.proposal = p.id;
      if (p.out) {
        if (await confirmGame(sb("declareLove"), sb("declareLoveErrorMsg1"), "取消告白", "返回", popup)) {
          view.answering = true;
          await send({ action: "cancel", id: p.id });
        }
        return;
      }
      page = "request";
      const name = plain(p.peer.nickname);
      label = formatSb(sb("declareLoveMsgFormat"), name, name);
      if (p.message) await showGameMessage(name, plain(p.message), popup);
      if (signal.aborted) return;
      visible = true;
      ui.render();
    } else if (o.item === 5) {
      const partner = state.partner;
      if (!partner) {
        ui.toast(sb("errorInvalidRider"));
        return;
      }
      if (
        await confirmGame(
          sb("breakCoupleCaption"),
          plain(partner.nickname) + "|" + sb("warnBreakCouple"),
          "确定",
          "取消",
          popup,
        )
      ) {
        await send({ action: "break", accountId: partner.accountId, since: partner.since });
        await refresh();
        if (!signal.aborted) ui.toast(sb("msgSucceedToBreakCouple"));
      }
      return;
    } else {
      selected = o.rider ? state.riders.find((r) => r.accountId === o.rider) : state.riders[0];
      const problem = state.partner
        ? "declareLoveErrorMsg2"
        : !session.owns(23, 4)
          ? "errorNoHaveLoveCard"
          : !selected
            ? o.rider
              ? "errorInvalidRider"
              : state.riders.length
                ? "errorEmptyCandidatesOfLove"
                : "errorDeclareLoveAtMyRoom"
            : undefined;
      if (problem) {
        ui.toast(sb(problem));
        return;
      }
      visible = true;
      ui.render();
      message.focus();
    }
    await closeOnAbort;
  } catch (err) {
    fail(err);
  } finally {
    stop();
  }
}
