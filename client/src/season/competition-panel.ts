import { popupLayer, trapPopupKeys } from "../ui/game-popups";

const style = `
.ks-league{--ink:#102844;--blue:#075dd7;--cyan:#16d3ee;display:grid;place-items:center;background:linear-gradient(135deg,#05112788,#021837c7);font:600 clamp(13px,1.1vw,17px)/1.5 "Microsoft YaHei","PingFang SC",sans-serif;color:var(--ink);pointer-events:auto;user-select:none}
.ks-league *{box-sizing:border-box}
.ks-league article{width:min(1056px,95%);height:min(714px,93%);background:#f3f7fc;border-radius:22px;box-shadow:0 28px 108px #02153888;display:grid;grid-template-rows:auto 1fr auto;overflow:hidden}
.ks-league :is(header,footer,nav,.strip){display:flex;gap:.6em;align-items:center;flex-wrap:wrap}
.ks-league :is(header,footer){padding:1em 1.4em;background:#fff}
.ks-league header{background:linear-gradient(115deg,#09215b,#134bbb 72%,#097db0);color:white}
.ks-league :is(h2,h3,p){margin:0}
.ks-league h2{font-size:1.36em;letter-spacing:.04em}
.ks-league h3{font-size:1em;margin-bottom:.5em}
.ks-league :is(header h2,footer p){flex:1;min-width:9em}
.ks-league button{appearance:none;background:#e1ecfd;color:#1254a3;border:0;border-radius:.65em;padding:.55em 1em;font:inherit;cursor:pointer;white-space:nowrap}
.ks-league header button{color:#fff;background:#ffffff1c}
.ks-league button:focus-visible{outline:3px solid #13bdcb;outline-offset:2px}
.ks-league button:hover:not(:disabled){filter:brightness(1.08);box-shadow:inset 0 0 0 2px #239eda88}
.ks-league button:disabled{cursor:default;opacity:.52}
.ks-league button.on{background:#074cbd;color:white}
.ks-league header button.on{background:#ecf7ff;color:#034598}
.ks-league button.go{font-size:1.07em;background:#ffcc32;color:#322200;font-weight:900;padding:.65em 2em}
.ks-league button.stop{background:#ffe0da;color:#882e19}
.ks-league section{padding:1em 1.35em;overflow:auto;min-height:0;scrollbar-width:thin;overscroll-behavior:contain}
.ks-league .split{display:grid;grid-template-columns:minmax(0,.94fr) minmax(0,1.4fr);gap:1em;align-items:start}
.ks-league .card{border-radius:1em;background:white;border:1px solid #d5e2f4;padding:1em;margin-top:.85em;overflow-wrap:anywhere}
.ks-league .hero{color:white;border:none;background:linear-gradient(115deg,#1b54a0,#102955);position:relative;overflow:hidden}
.ks-league .hero b{color:#9ef7ff;font-size:1.85em}
.ks-league .hero em{color:#fcd33c;font-style:normal}
.ks-league .hero p{color:#d8ecff}
.ks-league .facts{display:flex;flex-wrap:wrap;gap:1em;justify-content:space-between;margin-top:.8em}
.ks-league .facts small{display:block;opacity:.8;font-size:.82em}
.ks-league .facts span{font-weight:800;font-variant-numeric:tabular-nums}
.ks-league .hint{font-weight:500;font-size:.9em;color:#465e81}
.ks-league p+p{margin-top:.44em}
.ks-league .row{display:grid;grid-template-columns:1fr 2fr 1fr 1fr;padding:.5em;gap:.4em;align-items:center;border-top:1px solid #e2eaf5;font-size:.91em;font-variant-numeric:tabular-nums}
.ks-league .row>*{min-width:0;overflow-wrap:anywhere}
.ks-league .row.me{background:#dbf6ff;color:#0155aa;border-radius:.5em}
.ks-league .row.prize{grid-template-columns:.8fr 1.3fr 1.7fr}
.ks-league .row.two{grid-template-columns:1fr 3fr}
.ks-league .row.head{font-size:.84em;color:#566b8d;border:0}
.ks-league .wait{color:#215fa9;background:#e6f4ff;border-radius:.9em;padding:1em;margin-top:.8em}
.ks-league .slots{display:flex;gap:.25em;margin-top:.65em}
.ks-league .slots i{height:9px;flex:1;border-radius:6px;background:#bdcfeb}
.ks-league .slots i.on{background:linear-gradient(90deg,#046bd8,#07c4c4)}
.ks-league footer p{font-size:.92em;color:#466081;overflow-wrap:anywhere}
.ks-league footer p.alert{color:#aa311b}
@media(max-width:730px){.ks-league .split{grid-template-columns:1fr;gap:.35em}.ks-league :is(header,footer,section){padding:.75em}.ks-league button{padding:.42em .65em}.ks-league article{border-radius:14px}}
@media(max-height:520px){.ks-league :is(header,footer,section){padding:.48em .8em}.ks-league .card{margin-top:.48em}.ks-league article{height:98%}}
`;
export const el = <T extends keyof HTMLElementTagNameMap>(name: T, cls = "", value = "") => {
  const v = document.createElement(name);
  if (cls) v.className = cls;
  if (value) v.textContent = value;
  return v;
};
export function action(title: string, fn: () => unknown, cls = "", disabled = false) {
  const b = el("button", cls, title);
  b.type = "button";
  b.disabled = disabled;
  b.onclick = () => void fn();
  return b;
}
export function stat(label: string, value: string | number) {
  const wrap = el("span");
  wrap.append(el("small", "", label), String(value));
  return wrap;
}
export function row(cls: string, ...cells: (string | number | HTMLElement)[]) {
  const line = el("div", "row " + cls);
  line.append(...cells.map((v) => (typeof v === "object" ? v : el("span", "", String(v)))));
  return line;
}
export function competitionPanel(root: HTMLElement, title: string, onClose: () => void) {
  const layer = popupLayer(root, { dim: true, zIndex: 11050 });
  const { element } = layer;
  element.className = "ks-league";
  const shell = el("article"),
    heading = el("header"),
    nav = el("nav"),
    body = el("section"),
    footer = el("footer");
  shell.setAttribute("role", "dialog");
  shell.setAttribute("aria-modal", "true");
  shell.setAttribute("aria-label", title);
  const close = action("关闭", onClose);
  heading.append(el("h2", "", title), nav, close);
  shell.append(heading, body, footer);
  element.append(el("style", "", style), shell);
  const release = trapPopupKeys(element, { cancel: onClose });
  close.focus();
  const status = el("p");
  status.setAttribute("aria-live", "polite");
  footer.append(status);
  function message(text: string, bad = false) {
    status.className = bad ? "alert" : "";
    status.textContent = text;
  }
  return {
    nav,
    body,
    footer,
    close,
    status,
    message,
    dispose: () => {
      release();
      layer.dispose();
    },
  };
}
