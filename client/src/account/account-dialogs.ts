/**
 * Small popups of the account flow: a status line, a message with one
 * button, a question and a short notice. They are the game's own windows
 * (ui/game-popups.ts) once startup has loaded the resources. Plain
 * overlays also keep sign-in usable when the window assets are missing.
 */
import {
  accountOverlayStyle, accountPanelStyle, styleAccountButtons,
} from "../multiplayer/account-ui-support";
import {
  confirmGame, gameRoot, gameWindowLibrary, showGameMessage, showGameStatus, showGameToast, type GameMessageOptions,
} from "../ui/game-popups";
import { tr } from "../i18n/locale";

export interface OverlayDocument {
  body: HTMLElement;
  createElement<K extends keyof HTMLElementTagNameMap>(tag: K): HTMLElementTagNameMap[K];
}

function overlay(document: OverlayDocument, title: string, message: string) {
  const element = document.createElement("div");
  element.style.cssText = accountOverlayStyle;
  element.dataset.kartsimAccount = "overlay";
  const panel = document.createElement("div");
  panel.style.cssText = accountPanelStyle;
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-modal", "true");
  const heading = document.createElement("h2");
  heading.textContent = title;
  heading.style.margin = "0";
  const text = document.createElement("div");
  text.textContent = message;
  text.style.cssText = "white-space:pre-line;line-height:1.5";
  panel.append(heading, text);
  element.append(panel);
  document.body.append(element);
  return { element, panel, text };
}

/** A blocking status line; `close` removes it. */
export function showAccountStatus(document: OverlayDocument, title: string,
  message: string): { close(): void; set(message: string): void } {
  const library = gameWindowLibrary();
  if (library) return showGameStatus(title, message, { library, root: gameRoot(document as Document), delayMs: 0 });
  const view = overlay(document, title, message);
  view.panel.setAttribute("role", "status");
  return { close: () => view.element.remove(), set: value => { view.text.textContent = value; } };
}

/** A blocking message with one button; resolves when it is pressed. */
export async function showAccountMessage(document: OverlayDocument, title: string,
  message: string, buttonText = tr("重试"), options: Pick<GameMessageOptions, "root" | "dim"> = {}): Promise<void> {
  const library = gameWindowLibrary();
  if (library) {
    try {
      await showGameMessage(title, message, { library, root: options.root ?? gameRoot(document as Document),
        dim: options.dim, yes: buttonText });
      return;
    } catch (error) {
      // Keep the original error and retry action even if the message box itself failed to load.
      console.warn("账号提示窗口打开失败，改用网页提示", error);
    }
  }
  const view = overlay(document, title, message);
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = buttonText;
  styleAccountButtons(button);
  view.panel.append(button);
  button.focus();
  return new Promise(resolve => {
    button.onclick = () => {
      view.element.remove();
      resolve();
    };
  });
}

/** A message with two choices; resolves true for the first. */
export function confirmAccountAction(document: OverlayDocument, title: string,
  message: string, accept: string, cancel = tr("取消")): Promise<boolean> {
  const library = gameWindowLibrary();
  if (library) return confirmGame(title, message, accept, cancel, { library, root: gameRoot(document as Document) });
  const view = overlay(document, title, message);
  const yes = document.createElement("button");
  const no = document.createElement("button");
  yes.type = no.type = "button";
  yes.textContent = accept;
  no.textContent = cancel;
  styleAccountButtons(yes, no);
  view.panel.append(yes, no);
  no.focus();
  return new Promise(resolve => {
    yes.onclick = () => { view.element.remove(); resolve(true); };
    no.onclick = () => { view.element.remove(); resolve(false); };
  });
}

/** A self-dismissing notice near the top of the game area (level ups, rewards). */
export function showAccountToast(document: OverlayDocument, message: string,
  durationMs = 4_000): void {
  const library = gameWindowLibrary();
  if (library) {
    showGameToast(message, durationMs, { library, root: gameRoot(document as Document) });
    return;
  }
  const toast = document.createElement("div");
  toast.setAttribute("role", "status");
  toast.dataset.kartsimAccount = "toast";
  toast.textContent = message;
  toast.style.cssText = "position:fixed;left:50%;top:12%;transform:translateX(-50%);z-index:10001;" +
    "padding:12px 22px;border-radius:8px;background:rgba(8,24,48,.92);color:#fff;" +
    "border:2px solid #ffd54a;box-shadow:0 8px 28px #0008;font:bold 20px sans-serif;" +
    "pointer-events:none;white-space:nowrap;text-shadow:0 1px 2px #000";
  document.body.append(toast);
  const timer = setTimeout(() => toast.remove(), durationMs);
  (timer as { unref?(): void }).unref?.();
}
