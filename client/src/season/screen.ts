import { activeBrowserSession } from "../account/account-runtime";
import type { BrowserAccountSession } from "../account/browser-session";
import { menuErrorMessage, MenusApi, type RewardBox } from "../menus/menus-api";
import type { ReadyLotteryController } from "../timeattack/ready-lottery";
import { ImageCache, type BmlLibrary } from "../ui/bml-kit";
import { confirmGame, popupLayer, trapPopupKeys } from "../ui/game-popups";
import { ensureFeatureResources } from "../ui/resource-panel";
import { beijing, SeasonApi, seasonError, type Action, type PixelRound, type SeasonView } from "./api";
import { button, node, renderPanel, RewardArt, sections, type PanelState, type Section } from "./panels";
import { mountPixel } from "./pixel";
import type { ReadyHomeController } from "../timeattack/ready-home";
import { launchCampaign } from "./campaign";
import { seasonStyles } from "./styles";

export async function openSeason(host: ReadyLotteryController, initial: Section) {
  if (host.disposed || host.activeLottery || host.lotteryOpening) return;
  const session = activeBrowserSession();
  if (!session) {
    host.activeHome?.showNotice("登录后可参加活动");
    return;
  }
  const library = host.host.getLibrary() as BmlLibrary | undefined;
  if (!library) return;
  host.lotteryOpening = true;
  const home = host.activeHome;
  try {
    await ensureFeatureResources(host.host.root, "season");
    if (host.disposed || host.activeHome !== home || session !== activeBrowserSession()) return;
    host.activeLottery = mountSeason(
      host.host.root,
      library,
      session,
      initial,
      () => {
        host.activeLottery = undefined;
      },
      () => host.host.getInterfaceAudio?.()?.playClick(),
      host as unknown as ReadyHomeController,
    );
  } catch (error) {
    host.activeHome?.showNotice(error instanceof Error ? error.message : "活动资源载入失败");
  } finally {
    host.lotteryOpening = false;
  }
}

export function mountSeason(
  root: HTMLElement,
  library: BmlLibrary,
  session: BrowserAccountSession,
  initial: Section,
  onClose: () => void,
  play: () => void,
  controller?: ReadyHomeController,
) {
  const layer = popupLayer(root, { dim: true, zIndex: 9900 });
  const ui: PanelState = { section: initial, filters: {}, track: "normal", timeline: "" };
  const api = new SeasonApi(session),
    menus = new MenusApi(session);
  const art = new RewardArt(library, session),
    images = new ImageCache(library, () => {});
  const abort = new AbortController();
  const panel = node("section", "ks-season");
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-modal", "true");
  panel.setAttribute("aria-label", "活动中心");
  const previousFocus = document.activeElement;
  const style = node("style", "", seasonStyles);
  const header = node("header"),
    nav = node("nav"),
    main = node("main"),
    footer = node("footer");
  const clock = node("time", "ks-meta"),
    balance = node("span", "ks-coins");
  const foot = node("span", "ks-grow");
  foot.setAttribute("role", "status");
  const say = (text: string, error = false) => {
    foot.className = "ks-grow" + (error ? " ks-warn" : "");
    foot.textContent = text;
    foot.title = text;
  };
  let view: SeasonView | undefined, box: RewardBox | undefined;
  let loaded = 0,
    busy = false,
    closed = false,
    crane: ReturnType<typeof mountPixel> | undefined;
  const now = () => (view ? view.account.now + performance.now() - loaded : Date.now());
  const tick = () => {
    clock.textContent = "北京时间  " + beijing(Math.floor(now()));
  };
  function close() {
    if (closed) return;
    closed = true;
    abort.abort();
    clearInterval(timer);
    release();
    crane?.dispose();
    art.dispose();
    layer.dispose();
    if (previousFocus instanceof HTMLElement && previousFocus.isConnected)
      previousFocus.focus({ preventScroll: true });
    onClose();
  }
  function leave() {
    if (!crane) {
      close();
      return;
    }
    if (busy) return;
    void exclusive(async () => {
      if (
        await confirmGame(
          "像素娃娃机",
          "离开后倒计时仍会继续。可在本标签页恢复，结束后需在 90 秒内提交。",
          "离开",
          "继续游戏",
          { library, root, signal: abort.signal, dim: true },
        )
      )
        close();
    });
  }
  const exit = button("关闭 ×", leave);
  const refresh = button("刷新", () => void exclusive(() => read(true)));
  const openBox = button("奖励箱", () => go("box"));
  header.append(node("h2", "", "活动中心"), node("span", "ks-grow"), clock, balance, refresh, exit);
  footer.append(foot, openBox);
  panel.append(header, nav, main, footer);
  layer.element.append(style, panel);
  nav.setAttribute("aria-label", "活动分类");
  panel.addEventListener(
    "click",
    (e) => {
      if ((e.target as Element)?.closest("button")) play();
    },
    true,
  );
  const navigation = new Map<Section, HTMLButtonElement>();
  for (const [i, key] of (Object.keys(sections) as Section[]).entries()) {
    const b = button(sections[key], () => go(key));
    b.prepend(node("small", "", String(i + 1).padStart(2, "0")));
    nav.append(b);
    navigation.set(key, b);
  }
  function go(section: Section) {
    if (busy || closed || crane) return;
    ui.section = section;
    ui.timeline = "";
    draw(false);
    if (section === "online" || section === "box") void exclusive(() => read(false));
  }
  const release = trapPopupKeys(panel, { cancel: leave, key: (e) => crane?.key(e) });
  function lock(value: boolean) {
    busy = value;
    panel.setAttribute("aria-busy", String(value));
    refresh.disabled = value || !!crane;
    nav.inert = value || !!crane;
    footer.inert = value || !!crane;
  }
  async function exclusive(run: () => Promise<unknown>) {
    if (busy || closed) return;
    lock(true);
    try {
      await run();
    } catch (err) {
      if (!closed) say(seasonError(err), true);
    } finally {
      lock(false);
    }
  }
  function draw(preserve = true) {
    if (!view || closed || crane) return;
    const scroll = preserve ? main.scrollTop : 0;
    const focus = main.contains(document.activeElement);
    for (const [key, b] of navigation) {
      b.dataset.active = String(key === ui.section);
      b.setAttribute("aria-current", b.dataset.active);
    }
    balance.textContent = view.account.wallet.coupon.toLocaleString("zh-CN") + " 电池";
    openBox.textContent = box ? "奖励箱 · " + box.entries.length : "奖励箱";
    art.clear();
    main.replaceChildren();
    renderPanel(
      main,
      art,
      view,
      box,
      ui,
      {
        redraw: () => draw(false),
        submit,
        claim,
        go,
        battle: (plan) => {
          if (!controller || !view) return say("请从主菜单的活动中心进入挑战赛", true);
          const rules = view.catalog.campaign;
          void exclusive(async () => {
            say("准备战队和赛道中…");
            try {
              await launchCampaign(controller, api, rules, plan, abort.signal, close);
            } catch (error) {
              if (!closed)
                say(
                  error instanceof Error && /[一-龥]/.test(error.message)
                    ? error.message
                    : seasonError(error),
                  true,
                );
            }
          });
        },
        resume: () => {
          const round = view?.account.state.pixel;
          if (round) start(round);
        },
      },
      now(),
    );
    if (focus) navigation.get(ui.section)?.focus({ preventScroll: true });
    main.scrollTop = scroll;
    tick();
  }
  async function read(pulse = false) {
    if (pulse) await session.requestJson("/api/season/pulse", { method: "POST" }).catch(() => undefined);
    if (closed) return;
    const boxRead = menus.rewardBox().catch(() => undefined);
    const next = await api.read(),
      at = performance.now(),
      rewards = await boxRead;
    if (closed) return;
    view = next;
    box = rewards;
    loaded = at;
    draw();
    if (pulse) say("奖励发往奖励箱，领取后即可在背包中使用。");
  }
  async function after(text: string) {
    say(text);
    void session.refresh().catch(() => undefined);
    try {
      await read();
    } catch {
      say(text + " · 数据刷新失败，请点击刷新", true);
    }
  }
  function claim(ids: number[]) {
    void exclusive(async () => {
      try {
        const result = await menus.claimRewardBox(ids);
        await after(
          "已领取 " +
            result.claimed.length +
            " 件  ·  " +
            result.items.map((i) => i.name + " ×" + i.count).join("、"),
        );
      } catch (err) {
        say(menuErrorMessage(err), true);
        await read();
      }
    });
  }
  function start(round: PixelRound) {
    if (closed || crane) return;
    art.clear();
    main.replaceChildren();
    say("每局 45 秒 · 请在结束后 90 秒内完成结算");
    crane = mountPixel(main, {
      round,
      now,
      images,
      finish: async (moves) => {
        if (busy || closed) throw Error("busy");
        lock(true);
        try {
          const result = await api.submit({ action: "pixelEnd", key: round.key, moves });
          if (closed) return;
          crane?.dispose();
          crane = undefined;
          if (view) delete view.account.state.pixel;
          draw(false);
          await after(result.message + (result.stocks?.length ? "，奖励已放入奖励箱" : "，未达到奖励分数"));
        } catch (err) {
          say(seasonError(err), true);
          throw err;
        } finally {
          lock(false);
        }
      },
    });
    lock(busy);
  }
  function submit(input: Action, question?: string) {
    void exclusive(async () => {
      if (
        question &&
        !(await confirmGame(sections[ui.section], question, "确定", "取消", {
          library,
          root,
          signal: abort.signal,
          dim: true,
        }))
      )
        return;
      if (closed) return;
      const result = await api.submit(input);
      if (closed) return;
      if (result.round) {
        if (view) view.account.state.pixel = result.round;
        void session.refresh().catch(() => undefined);
        start(result.round);
        return;
      }
      await after(result.message + (result.stocks?.length ? "，奖励已存入奖励箱" : ""));
    });
  }
  let lastUpdate = performance.now();
  const timer = setInterval(() => {
    tick();
    if (!crane && !busy && ui.section === "online" && performance.now() - lastUpdate > 30000) {
      lastUpdate = performance.now();
      void exclusive(() => read(true));
    }
  }, 1000);
  exit.focus();
  say("正在加载活动与背包…");
  void exclusive(() => read(true));
  return { close };
}
