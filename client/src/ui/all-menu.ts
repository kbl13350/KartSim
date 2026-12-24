import { attr, named, nodeName, offset, Original, STAGE, type Node } from "../season/original";
import type { BmlLibrary } from "./bml-kit";
import { gameLocale, setGameLocale, tr, type GameLocale } from "../i18n/locale";
import { confirmGame } from "./game-popups";
import type { QuickEntry } from "./lobby-home-view";

export interface Shortcuts {
  entries: readonly QuickEntry[];
  activate(entry: QuickEntry): void;
  customize(): void;
}

interface Options {
  root: HTMLElement;
  library: BmlLibrary;
  shortcuts?: Shortcuts;
  action(name: string): (() => void) | undefined;
  close(): void;
  play?(): void;
}

// StartButton supplies its rows as templates under Skip. Only the selected
// shortcuts in the second column are local to the web client.
export async function allMenu(o: Options) {
  const menu = "gui_/window/menu";
  let languages = false;
  async function changeLanguage(locale: GameLocale) {
    if (gameLocale() === locale) return;
    if (
      !(await confirmGame(tr("语言"), tr("切换语言后将重新加载游戏。"), tr("确定"), tr("取消"), {
        root: o.root,
      }))
    )
      return;
    setGameLocale(locale);
    if (gameLocale() === locale) window.location.reload();
  }
  const u = await Original.load({
    title: "菜单",
    root: o.root,
    library: o.library,
    windows: { tray: menu + "/tray@cn" },
    folders: [menu],
    cancel: o.close,
    paint(u) {
      const start = named(u.root("tray"), "startButton");
      const templates = start.children
        .flatMap((n) => (n.name === "Skip" ? n.children : []))
        .filter((n) => n.name === "Button");
      if (!templates.length) return;
      const t = templates[0]!;
      const { width, height } = u.c.layout(t, STAGE);
      const margin = 8,
        head = 40;
      u.c.addButton("outside", STAGE, "关闭", o.close);
      function column(
        index: number,
        title: string,
        rows: { node: Node; key: string; label: string; go?(): void }[],
      ) {
        const h = rows.length * height + head + margin;
        const box = offset(STAGE, index * (width + 2 * margin), STAGE.height - 66 - h, width + 2 * margin, h);
        u.c.drawFrame("BlackCaptionWindow", 0, box);
        u.c.drawRich(title, offset(box, 0, 0, box.width, head), {
          size: 16,
          color: "white",
          align: "center",
          verticalAlign: "center",
        });
        rows.forEach(({ node, key, label, go }, row) => {
          const rect = offset(box, margin, head + row * height, width, height),
            state = u.c.state(key, !go);
          u.c.drawFrame(attr(node, "frame")!, state, rect);
          const icon = u.c.seriesSprite(attr(node, "iconSetRecur") + (attr(node, "iconInfix") ?? ""), state);
          const [ix, iy] = (attr(node, "iconPos") ?? "0 0").split(" ").map(Number);
          if (icon) u.ctx.drawImage(icon, rect.x + ix!, rect.y + iy!);
          const [dx, dy] = (attr(node, "stringPos") ?? "0 0").split(" ").map(Number);
          u.c.drawLabel(node, label, offset(rect, dx!, dy!, width - dx!), state);
          u.c.addButton(
            key,
            rect,
            label,
            () => {
              if (key !== "languages") o.close();
              o.play?.();
              go?.();
            },
            !go,
          );
        });
      }
      const items = templates.map((node) => {
        const key = nodeName(node);
        const tag = attr(node, "text")?.match(/^#sb\(([^)]+)\)$/)?.[1] ?? "";
        return { node, key, label: u.string("tray", tag) || key, go: o.action(key) };
      });
      const pass = o.action("goKartPass");
      if (pass && !items.some(item => item.key === "goKartPass")) {
        const settings = items.findIndex(item => item.key === "설정" || item.key === "endUpButton");
        items.splice(settings < 0 ? items.length : settings, 0, {
          node: named(start, "선물함"), key: "goKartPass", label: tr("跑跑通行证"), go: pass,
        });
      }
      column(0, u.string("tray", "goToMenu") || "菜单", items);
      const q = o.shortcuts;
      if (q) {
        const rows = q.entries.map((entry) => ({
          node: named(start, entry.kind === "multiplayer" ? "multiplay" : "singleplay"),
          key: "quick." + entry.id,
          label: tr(entry.title),
          go: () => q.activate(entry),
        }));
        rows.push({
          node: named(start, "설정"),
          key: "custom",
          label: tr("快速进入设置"),
          go: () => q.customize(),
        });
        rows.push({
          node: named(start, "설정"),
          key: "languages",
          label: tr("语言"),
          go: () => {
            languages = !languages;
            u.render();
          },
        });
        column(1, tr("快速进入"), rows);
        if (languages) {
          const choices = [
            ["zh-CN", "中文"],
            ["en", "English"],
            ["ko", "한국어"],
          ] as const;
          column(
            2,
            tr("语言"),
            choices.map(([locale, label]) => ({
              node: named(start, "설정"),
              key: "lang." + locale,
              label,
              go: locale === gameLocale() ? undefined : () => void changeLanguage(locale),
            })),
          );
        }
      }
    },
  });
  return u;
}
