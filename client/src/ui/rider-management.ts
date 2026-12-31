import { validateNickname } from "../account/account-api";
import { managementError, type KartEntry } from "../account/account-management";
import { tr } from "../i18n/locale";
import type { AccountPanelHandle } from "./account-panel";
import { trapPopupKeys } from "./game-popups";

const styles = `
.ks-rider-dialog{box-sizing:border-box;width:min(484px,95vw);max-height:92vh;max-height:92dvh;margin:auto;
 padding:0;overflow:auto;overscroll-behavior:contain;touch-action:pan-y;background:#f2f8ff;color:#19365a;
 border:2px solid #5d9bd9;border-radius:14px;box-shadow:0 12px 44px #061f40aa;font:16px/1.45 system-ui,sans-serif}
.ks-rider-dialog::backdrop{background:#071932aa}
.ks-rider-dialog h2{margin:0;background:linear-gradient(#3485d2,#205da9);color:white;padding:11px 18px;font-size:19px}
.ks-rider-dialog section{display:grid;gap:12px;padding:16px;overflow-wrap:anywhere}
.ks-rider-dialog p{margin:0}
.ks-rider-dialog input{width:100%;box-sizing:border-box;border:1px solid #7da9d0;padding:9px;border-radius:6px;
 background:white;color:#132f54;font:inherit;user-select:text;touch-action:manipulation}
.ks-rider-dialog button{min-height:44px;background:#e0eefc;color:#1c5084;border-radius:8px;border:1px solid #91b7d9;
 padding:7px 12px;cursor:pointer;font:bold 15px/1.35 system-ui,sans-serif;touch-action:manipulation}
.ks-rider-dialog button.primary{background:#1966b0;border-color:#1b598f;color:white}
.ks-rider-dialog button.danger{background:#b83138;border-color:#95282e;color:white}
.ks-rider-dialog button:disabled{opacity:.6;cursor:default}
.ks-rider-dialog footer,.ks-rider-dialog article{display:flex;gap:10px;align-items:center;justify-content:space-between}
.ks-rider-dialog footer button{flex:1}
.ks-rider-dialog article{padding:9px 0;border-top:1px solid #c4d8ef}
.ks-rider-dialog article button{flex:none}
.ks-rider-dialog small{display:block;font-size:13px;color:#486384}
.ks-rider-dialog [role=status]:empty{display:none}
.ks-rider-dialog [role=status]{color:#056842;font-weight:600}
.ks-rider-dialog [role=alert]{color:#a1212b;font-weight:600}
.ks-rider-dialog button:focus-visible,.ks-rider-dialog input:focus-visible{outline:3px solid #e49100;outline-offset:1px}
`;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return node;
}

function input(name: string, type = "text"): HTMLInputElement {
  const field = el("input");
  field.type = type;
  field.setAttribute("aria-label", name);
  field.placeholder = name;
  field.autocomplete = "off";
  field.autocapitalize = "none";
  field.spellcheck = false;
  return field;
}

type Action = () => void | Promise<void>;
function riderDialog(title: string, onClose: () => void) {
  const element = el("dialog");
  element.className = "ks-rider-dialog";
  element.setAttribute("aria-label", title);
  const body = el("section");
  const message = el("p");
  const headline = el("h2", title);
  element.append(el("style", styles), headline, body);
  document.body.append(element);
  let busy = false;
  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    release();
    element.close();
    element.remove();
    onClose();
  }
  const cancel = () => { if (!busy) close(); };
  const release = trapPopupKeys(element, { cancel });
  element.addEventListener("cancel", event => { event.preventDefault(); cancel(); });
  element.showModal();

  function feedback(text: string, error = false) {
    message.setAttribute("role", error ? "alert" : "status");
    message.textContent = text;
    if (text) message.scrollIntoView({ block: "nearest" });
  }
  function render(...nodes: HTMLElement[]) {
    feedback("");
    body.replaceChildren(...nodes, message);
    element.scrollTop = 0;
    body.querySelector("button")?.focus({ preventScroll: true });
  }
  function button(text: string, action: Action, style = ""): HTMLButtonElement {
    const control = el("button", text);
    control.type = "button";
    control.className = style;
    control.onclick = async () => {
      if (busy || closed) return;
      busy = true;
      const controls = [...body.querySelectorAll<HTMLInputElement | HTMLButtonElement>("input:enabled,button:enabled")];
      controls.forEach(c => { c.disabled = true; });
      try { await action(); }
      catch (error) { feedback(managementError(error), true); }
      finally { busy = false; controls.forEach(c => { c.disabled = false; }); }
    };
    return control;
  }
  function actions(...buttons: HTMLButtonElement[]): HTMLElement {
    const row = el("footer");
    row.append(...buttons);
    return row;
  }
  return { element, close, render, button, actions, feedback };
}

/** There is no account inventory or server login in a local-only game. */
export function openLocalRider(name: string, save: (value: string) => void, onClose: () => void): AccountPanelHandle {
  const dialog = riderDialog(tr("本地车手"), onClose);
  const nickname = input(tr("游戏昵称"));
  nickname.value = name;
  const rename = dialog.button(tr("修改昵称"), () => {
    const problem = validateNickname(nickname.value);
    if (problem) return dialog.feedback(tr(problem), true);
    if (nickname.value === name) return dialog.feedback(tr("昵称没有变化。"), true);
    save(nickname.value);
    name = nickname.value;
    dialog.feedback(tr("昵称已修改。"));
  }, "primary");
  dialog.render(el("p", tr("未登录线上账号。昵称只保存在此浏览器，本地公用车辆不能删除。")),
    nickname, dialog.actions(dialog.button(tr("关闭"), dialog.close), rename));
  return dialog;
}

export function openDeleteAccount(username: string, remove: (name: string, password: string) => Promise<void>,
  onClose: () => void): AccountPanelHandle {
  const dialog = riderDialog(tr("永久删除账号"), onClose);
  const account = input(tr("账号名"));
  const password = input(tr("密码"), "password");
  account.maxLength = 24;
  password.maxLength = 128;
  const warning = el("p", tr("永久删除线上账号「{name}」及游戏进度、余额和物品。无法恢复，所有设备将退出登录。",
    { name: username }) + " " + tr("共享聊天、战绩、已发布地图和审计记录会保留。"));
  const back = () => dialog.render(warning, account, password,
    dialog.actions(dialog.button(tr("取消"), dialog.close), dialog.button(tr("下一步"), confirm, "primary")));
  function confirm() {
    if (account.value !== username || !password.value)
      return dialog.feedback(tr("请输入当前账号名和密码。"), true);
    dialog.render(warning, dialog.actions(dialog.button(tr("取消"), dialog.close),
      dialog.button(tr("确认永久删除"), async () => {
        dialog.feedback(tr("正在删除…"));
        try { await remove(account.value, password.value); }
        catch (error) { back(); throw error; }
        finally { password.value = ""; }
      }, "danger")));
  }
  back();
  return dialog;
}

export function openKartManager(options: {
  load(): Promise<KartEntry[]>;
  remove(kart: KartEntry): Promise<"deleted" | "reload">;
  onClose(): void;
}): AccountPanelHandle {
  const d = riderDialog(tr("车辆管理"), options.onClose);
  const search = input(tr("搜索车辆名称或编号"), "search");
  const list = el("div");
  const close = d.button(tr("关闭"), d.close);
  let entries: KartEntry[] = [];
  function draw() {
    const query = search.value.trim().toLowerCase();
    const rows = entries.filter(k => k.title.toLowerCase().includes(query) || String(k.itemId).includes(query));
    list.replaceChildren(...rows.map(kart => {
      const row = el("article");
      const label = el("div", kart.title);
      label.append(el("small", "#" + kart.itemId + " · × " + kart.quantity));
      const action = d.button(kart.protected ? tr("受保护") : tr("删除车辆"), () => confirm(kart));
      action.disabled = kart.protected;
      row.append(label, action);
      return row;
    }));
    if (!rows.length) list.append(el("p", tr("没有符合条件的车辆。")));
  }
  function show() {
    d.render(search, el("small", tr("基础、已装备、锁定、展示或探险中的车辆不能删除。")), close, list);
    draw();
  }
  function confirm(kart: KartEntry) {
    d.render(el("p", tr("确定删除 1 辆「{name}」吗？当前持有 {count} 辆。无法恢复，不返还货币。",
      { name: kart.title + " #" + kart.itemId, count: String(kart.quantity) })),
    d.actions(d.button(tr("取消"), show), d.button(tr("确认删除车辆"), async () => {
      d.feedback(tr("正在删除…"));
      try {
        const result = await options.remove(kart);
        if (result === "reload") {
          d.render(el("p", tr("车辆已删除。请重新加载游戏以同步车库。")),
            d.button(tr("重新加载"), () => window.location.reload(), "primary"));
          return;
        }
        kart.quantity--;
        entries = entries.filter(k => k.quantity > 0);
        show();
        d.feedback(tr("车辆已删除。"));
      } catch (error) {
        d.render(d.button(tr("关闭"), d.close));
        throw error;
      }
    }, "danger")));
  }
  search.oninput = draw;
  d.render(el("p", tr("正在加载车辆…")), close);
  void options.load().then(items => {
    if (!d.element.isConnected) return;
    entries = items;
    show();
  }).catch(error => {
    if (!d.element.isConnected) return;
    d.render(close);
    d.feedback(managementError(error), true);
  });
  return d;
}
