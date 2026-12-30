import { tr } from "../i18n/locale";
import type { RoomInvite } from "../messenger/messenger-api";
import { currentMessenger, onMessengerChange, type MessengerService } from "../messenger/messenger-runtime";
import { isPlayableGameplay } from "../multiplayer/gameplay-admission";
import { isTier } from "../multiplayer/tier-rules";
import type { MultiplayerLobbyController } from "../multiplayer/lobby-controller";
import { tellPlayer } from "../ui/game-popups";
import type { MessengerLibrary } from "../ui/messenger-art";
import { openMessengerMessage } from "../ui/messenger-dialogs";
import { closeReadyHomeWhenCovered, type ReadyHomeController } from "./ready-home";

export type InviteHost = ReadyHomeController & {
  multiplayer?: Pick<MultiplayerLobbyController, "currentRoomId" | "canAcceptInvite" | "join">;
  activeShop?: unknown;
  activeLottery?: unknown;
  activeClub?: unknown;
  activeMenu?: unknown;
};

function available(controller: InviteHost): boolean {
  if (controller.disposed || controller.multiplayerOpening || controller.activeHouse ||
      controller.activeGarage || controller.activeShop || controller.activeLottery ||
      controller.activeClub || controller.activeMenu || controller.accountPanel ||
      controller.aiRankingWindow || controller.contest || controller.trainingWindow) return false;
  const shell = controller.host.shell;
  const focused = controller.host.root?.ownerDocument.activeElement;
  if (focused?.matches("input, textarea, [contenteditable=true]")) return false;
  if (controller.multiplayer)
    return shell.current === "MultiplayerLobby" && controller.multiplayer.canAcceptInvite;
  return shell.current === "Ready" && !shell.modal && !controller.readyModalBusy();
}

/** Player-provided names are plain text, even in a BML color label. */
export function roomInviteText(invite: RoomInvite): string {
  const plain = (value: string) => value.replaceAll("|", "｜").replaceAll("[", "［");
  const fields = { name: plain(invite.nickname), room: plain(invite.roomName) };
  return invite.locked ? tr("{name} 邀请你加入加密房间|「{room}」", fields)
    : tr("{name} 邀请你加入房间|「{room}」", fields);
}

export async function acceptRoomInvite(controller: InviteHost, invite: RoomInvite,
  valid: () => boolean): Promise<void> {
  if (!valid() || !available(controller)) return;
  if (!controller.multiplayer) {
    const opening = controller.openMultiplayer();
    closeReadyHomeWhenCovered(controller);
    await opening;
  }
  // The initial download/connection may outlast the invite or even this login.
  if (controller.disposed || !controller.multiplayer) return;
  if (!valid()) {
    tellPlayer(controller.host.hud, tr("邀请已过期或好友已离开房间。"));
    return;
  }
  if (available(controller)) await controller.multiplayer.join(invite, invite.from);
}

/** One dialog at a time. Only check the current page while a live invite is waiting. */
export function watchRoomInvites(controller: InviteHost, library: MessengerLibrary): () => void {
  let service: MessengerService | undefined;
  let unsubscribe: (() => void) | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let showing: { invite: RoomInvite; abort: AbortController; joining: boolean } | undefined;

  async function present(sender: MessengerService, invite: RoomInvite, abort: AbortController) {
    const pending = sender.store.roomInvites;
    const valid = () => service === sender && pending.get(invite.from) === invite &&
      invite.expiresAt > sender.serverNow() && !abort.signal.aborted;
    try {
      const accepted = await openMessengerMessage(library, controller.host.root, tr("游戏邀请"),
        roomInviteText(invite), { yes: tr("加入游戏"), no: tr("拒绝") }, abort.signal);
      if (accepted && showing?.abort === abort) {
        showing.joining = true;
        await acceptRoomInvite(controller, invite, valid);
      }
    } catch (error) {
      if (valid()) tellPlayer(controller.host.hud, String(error));
    } finally {
      if (pending.get(invite.from) === invite) pending.delete(invite.from);
      if (showing?.abort === abort) showing = undefined;
      check();
    }
  }

  function check(): void {
    clearTimeout(timer);
    if (!service || controller.disposed) return;
    const pending = service.store.roomInvites;
    for (const [from, invite] of pending) {
      if (invite.expiresAt <= service.serverNow() || controller.multiplayer?.currentRoomId === invite.roomId ||
          !isPlayableGameplay(invite.gameplay) || isTier(invite.gameplay)) pending.delete(from);
    }
    if (showing && (pending.get(showing.invite.from) !== showing.invite ||
        (!showing.joining && !available(controller)))) showing.abort.abort();
    if (!pending.size) return;
    timer = setTimeout(check, 500);
    if (showing || !available(controller)) return;
    const invite = pending.values().next().value!;
    showing = { invite, abort: new AbortController(), joining: false };
    void present(service, invite, showing.abort);
  }

  function detach() {
    clearTimeout(timer);
    unsubscribe?.();
    service = undefined;
    showing?.abort.abort();
    showing = undefined;
  }
  function bind() {
    detach();
    service = currentMessenger();
    unsubscribe = service?.store.subscribe(check);
    check();
  }
  const release = onMessengerChange(bind);
  bind();
  return () => { release(); detach(); };
}
