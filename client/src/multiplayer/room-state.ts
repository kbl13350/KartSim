import type { RoomSnapshot } from "./protocol";

export interface RoomChatMessage {
  sequence: number;
  playerId: string;
  name: string;
  text: string;
}

export interface ActiveRoom extends RoomSnapshot {
  chat?: RoomChatMessage[];
}

export interface LocalRaceStart {
  roomId: string;
  raceId: string;
  signal: AbortSignal;
}

export function matchesRace(room: RoomSnapshot | undefined, start: LocalRaceStart): boolean {
  return room?.roomId === start.roomId && room.race?.raceId === start.raceId;
}

/** The node may keep racing while this player waits in the room. */
export function roomWaitReason(room: RoomSnapshot, playerId: string):
  "late" | "dropped" | "returned" | undefined {
  const race = room.race;
  if (!race || room.phase === "open") return;
  if (Array.isArray(race.roster)) {
    if (!race.roster.some(member => member.playerId === playerId)) return "late";
    // Before the start a missing loaded acknowledgement is normal.
    if (room.phase !== "loading" && !race.loadedIds.includes(playerId)) return "dropped";
  }
  if (Array.isArray(race.returnedIds) && race.returnedIds.includes(playerId)) return "returned";
}

/** A local failure can precede the server's acknowledgement of load-failed. */
export function waitingInRoom(room: RoomSnapshot, playerId?: string, start?: LocalRaceStart): boolean {
  return !!((start?.signal.aborted && matchesRace(room, start)) ||
    (playerId && roomWaitReason(room, playerId)));
}

export type RoomStateEvent =
  | { type: "room"; room: ActiveRoom }
  | { type: "left"; roomId: string }
  | { type: "chat"; roomId: string; message: RoomChatMessage }
  | { type: string; [key: string]: unknown };

/** Keep one authoritative room snapshot and ignore stale or departed updates. */
export class RoomState {
  room?: ActiveRoom;
  departed = new Set<string>();

  apply(event: RoomStateEvent, playerId: string): boolean {
    if (event.type === "left") {
      const roomId = event.roomId as string;
      this.departed.add(roomId);
      if (this.room?.roomId !== roomId) return false;
      this.room = undefined;
      return true;
    }

    if (event.type !== "room") return false;
    const incoming = event.room as ActiveRoom;
    if (!incoming.members.some(member => member.playerId === playerId) ||
        this.departed.has(incoming.roomId) ||
        (this.room && (this.room.roomId !== incoming.roomId ||
          incoming.revision <= this.room.revision))) return false;
    this.room = incoming;
    return true;
  }

  allowJoin(roomId: string): void {
    this.departed.delete(roomId);
  }

  appendChat(event: { roomId: string; message: RoomChatMessage }): boolean {
    const current = this.room;
    if (!current || current.roomId !== event.roomId ||
        (current.chat?.at(-1)?.sequence ?? 0) >= event.message.sequence) return false;
    this.room = { ...current,
      chat: [...(current.chat ?? []), event.message].slice(-32) };
    return true;
  }
}
