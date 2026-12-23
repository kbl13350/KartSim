import type { Action, BattlePlan, Goods, Result, SeasonView } from "./api";
import type { Original, Windows } from "./original";
import type { BrowserAccountSession } from "../account/browser-session";
import type { BmlLibrary } from "../ui/bml-kit";

export const titles = {
  season: "任务",
  pass: "跑跑通行证",
  exchange: "繁荣兑换所",
  mix: "合成",
  attendance: "签到任务",
  return: "回归任务",
  online: "在线有礼",
  jackpot: "天降财神",
  pixel: "像素娃娃机",
  battle: "挑战赛",
  box: "奖励箱",
};
export type Section = keyof typeof titles;
export type Place = { x: number; y: number };
export interface Host {
  rider?: import("../timeattack/shop-preview").ShopRiderSelection;
  root: HTMLElement;
  library: BmlLibrary;
  session: BrowserAccountSession;
  play(): void;
  signal: AbortSignal;
  view: SeasonView;
  busy: boolean;
  now(): number;
  render(): void;
  toast(message: string): void;
  balance(g: Goods): number;
  submit(input: Action, question?: string, silent?: boolean): Promise<Result | undefined>;
  refresh(): Promise<void>;
  close(): void;
  go(section: Section): void;
  garage(): void;
  shortcut(task: import("./api").Task): void;
  battle(plan: BattlePlan): void;
  confirm(message: string): Promise<boolean>;
}
export interface Page {
  windows: Windows;
  folders?: string[];
  paint(ui: Original): void;
  ready?(): void;
  wheel?(step: number, p: Place): void;
  key?(e: KeyboardEvent): void;
  tick?(): void;
  leave?(): void;
  dispose?(): void;
}
export type PageFactory = (host: Host) => Page;
