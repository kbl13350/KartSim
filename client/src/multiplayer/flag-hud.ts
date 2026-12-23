import { Original, named } from "../season/original";
import type { BmlLibrary } from "../ui/bml-kit";
import { flagStandings, heldMs, type FlagState } from "./rotation-rules";
import type { FlagFrame, FlagModels } from "./flag-models";

function clock(ms: number) {
  const two = (n: number) => String(Math.floor(n) % 100).padStart(2, "0");
  return { min: two(ms / 60000), sec: two((ms / 1000) % 60), mil: two(ms / 10) };
}
export class FlagHud {
  private view!: Original;
  private now = 0;
  private left = 180000;
  private ownTime = 0;
  private glowUntil = 0;
  private glow = 0;
  private constructor(
    private f: FlagState,
    private models: FlagModels,
    readonly self: string,
    readonly team?: number,
  ) {}
  static async load(
    root: HTMLElement,
    library: BmlLibrary,
    f: FlagState,
    models: FlagModels,
    self: string,
    team?: number,
  ) {
    const hud = new FlagHud(f, models, self, team);
    const folder = f.gameType === 7 ? "stage_/flagTeamGame" : "stage_/flagIndiGame";
    hud.view = await Original.load({
      library,
      root,
      embedded: true,
      title: f.gameType === 7 ? "组队夺旗赛" : "个人夺旗赛",
      folders: [folder, "stage_/speedIndiGame", "stage_/common/flag"],
      windows: { score: folder + "/scoreUi", time: folder + "/timeUi", stage: folder + "/mq_window@zz" },
      cancel: () => {},
      paint: (u) => hud.paint(u),
    });
    hud.view.c.element.style.pointerEvents = "none";
    hud.view.c.element.tabIndex = -1;
    return hud;
  }
  private paint(u: Original) {
    const left = clock(this.left);
    const score = this.f.scores;
    const time = clock(this.f.gameType === 7 ? this.left : this.ownTime);
    if (!this.f.overtime)
      u.draw("time", {
        visible: (_, k) => (k === "bestinfo" ? false : undefined),
        label: (_, k) => time[k as keyof typeof time],
      });
    u.draw("score", {
      label: (_, k) => {
        if (this.f.gameType === 8) return left[k as keyof typeof left];
        const match = /^TeamScore([12])/.exec(k);
        if (match) return String(score[Number(match[1]) - 1]).padStart(2, "0");
      },
      visible: (_, k) =>
        k.endsWith("Glow") ? this.now < this.glowUntil && k === `TeamScore${this.glow}Glow` : undefined,
    });
    if (this.f.overtime)
      u.draw(
        "stage",
        {
          visible: (_, k) => (k === "goldenflag" ? true : k === "gf_2" ? this.now % 800 < 400 : undefined),
        },
        undefined,
        named(u.root("stage"), "goldenflag"),
      );
  }
  update(f: FlagState, frame: FlagFrame) {
    this.now = frame.now;
    this.left = frame.remaining;
    this.ownTime = heldMs(f, this.self, frame.serverTime);
    for (let i = 0; i < 2; i++)
      if (f.scores[i]! > this.f.scores[i]!) {
        this.glowUntil = this.now + 800;
        this.glow = i + 1;
      }
    this.f = f;
    this.models.update(f, frame);
    this.view.render();
  }
  rank<T extends { rank?: number; rows: Array<{ participantId: unknown }> }>(
    board: T,
    f: FlagState,
    serverTime: number,
  ): T {
    const order = flagStandings(f, Object.keys(f.players), serverTime);
    const place = (id: unknown) => order.indexOf(String(id)) + 1;
    return {
      ...board,
      rank: place(this.self),
      rows: board.rows.map((r) => ({ ...r, rank: place(r.participantId) })).sort((a, b) => a.rank - b.rank),
    };
  }
  hide() {
    this.view.c.element.hidden = true;
    this.models.dispose();
  }
  dispose() {
    this.view.dispose();
  }
}
