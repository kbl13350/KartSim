import { activeBrowserSession } from "../account/account-runtime";
import { tr } from "../i18n/locale";
import { MenusApi, menuErrorMessage } from "../menus/menus-api";
import { RiderCardView } from "../menus/rider-card";
import { MessengerApi } from "../messenger/messenger-api";
import type { BmlLibrary } from "../ui/bml-kit";
import type { LobbyRoom } from "./lobby-actions";
import type { RoomViewHost, RoomViewPlayer } from "./lobby-room-view";

/** Reserve the lobby dialog during the lookup so leaving or starting a race
 * cancels both a pending profile and an already visible one. */
export async function showRoomRiderCard(host: RoomViewHost, player: RoomViewPlayer): Promise<void> {
  const room = host.state.room;
  const keepForRoom = (current: LobbyRoom) => current.roomId === room?.roomId &&
    current.phase === "open" && current.members.some(member =>
      member.playerId === player.playerId && member.name === player.name);
  if (!room || !keepForRoom(room) || host.raceVisible || host.disposed) return;
  const session = activeBrowserSession();
  if (!session) {
    host.options.status(tr("请先登录。"), true);
    return;
  }
  await host.openDialog(() => {
    const abort = new AbortController();
    const { signal } = abort;
    void new MenusApi(session).rider(player.name, signal).then(async card => {
      if (signal.aborted) return;
      host.roomView?.emblems?.refresh(player, card);
      await RiderCardView.open({
        library: host.options.library as BmlLibrary, root: host.options.root as HTMLElement,
        card, signal, onClose: () => host.cancelDialog(), onActivate: host.options.onActivate,
        requestFriend: card.self || player.playerId === host.playerId ? undefined
          : nickname => new MessengerApi(session).requestFriend(nickname),
      });
    }).catch(error => {
      if (signal.aborted) return;
      host.cancelDialog();
      host.options.status(menuErrorMessage(error), true);
    });
    return { keepForRoom, dispose: () => abort.abort() };
  });
}
