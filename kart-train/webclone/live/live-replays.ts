/** Local league recordings: the same delete control as 我的回放, backed by the offline server. */
import { activeBrowserSession } from "./src/account/account-runtime";
import { featuredEntries, type ReadyReplayController } from "./src/timeattack/ready-replays";
import { parseFeaturedReplays } from "./src/timeattack/timeattack-api";
import type { ReplayMenuEntry } from "./src/ui/main-menu-view";
import { openMessengerMessage } from "./src/ui/messenger-dialogs";

export async function loadLocalFeaturedMenu(): Promise<ReplayMenuEntry[]> {
  const session = activeBrowserSession();
  if (!session) throw new Error("请先登录后再查看联赛回放。");
  const payload = await session.requestJson("/api/timeattack/featured");
  const rows = parseFeaturedReplays(payload);
  const raw = (payload as { replays?: Array<{ id?: unknown; deletable?: unknown }> }).replays ?? [];
  const deletable = new Set(raw.filter(row => row.deletable === true).map(row => row.id));
  return featuredEntries(rows).map(entry => ({ ...entry, deletable: deletable.has(entry.featuredId) }));
}

export async function deleteLeagueReplay(controller: ReadyReplayController, entry: ReplayMenuEntry): Promise<boolean> {
  const library = controller.host.getLibrary();
  const session = activeBrowserSession();
  if (!library || !session || controller.disposed || controller.replayBusy || entry.source !== "featured"
      || !entry.deletable || !entry.featuredId) return false;
  controller.replayBusy = true;
  try {
    const agreed = await openMessengerMessage(library as never, controller.host.root, "联赛回放",
      `要删除这条回放吗？|${entry.title}|删除后可重新导出，训练模型会保留。`, { yes: "删除", no: "取消" });
    if (!agreed || controller.disposed) return false;
    const result = await session.requestJson("/api/timeattack/featured/delete",
      { method: "POST", body: JSON.stringify({ id: entry.featuredId }) }) as { deleted?: boolean };
    if (result.deleted !== true) throw new Error("删除没有完成，请刷新列表后重试。");
    return true;
  } finally {
    controller.replayBusy = false;
  }
}
