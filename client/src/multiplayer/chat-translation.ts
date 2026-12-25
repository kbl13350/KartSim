/** Recipient-side room translations. Originals and the network protocol stay intact. */
import { gameLocale, type GameLocale } from "../i18n/locale";
import { tokenAccess } from "../account/account-token-store";

/** An earlier line of the room. Speaker 1 wrote the message being translated, the
 *  others are numbered as they appear; names never leave the client. */
export interface ChatContextLine { speaker: number; text: string }
export type TranslateMessage = (text: string, target: GameLocale,
  context: ChatContextLine[]) => Promise<string | undefined>;
/** The server rejects more than this (translation.MaxContext and translation.Valid). */
const maxContextLines = 8;
const maxTextLength = 120;
let disabledUntil = 0;
export const requestChatTranslation: TranslateMessage = async (text, target, context) => {
  if (Date.now() < disabledUntil || typeof location === "undefined") return undefined;
  const origin = window.__KART_MULTIPLAYER_CONFIG__?.backendOrigin ?? location.origin;
  const token = tokenAccess().load(origin);
  if (!token) return undefined;
  const response = await fetch(`${origin}/api/chat/translate`, {
    method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ text, target, context }), signal: AbortSignal.timeout(12000),
  });
  if (!response.ok) return undefined;
  const result = await response.json();
  if (result.enabled === false) disabledUntil = Date.now() + 30000;
  return result.enabled === true && result.target === target && typeof result.text === "string"
    && result.text.length <= 2400 ? result.text : undefined;
};

interface Translation { text?: string; pending: boolean; retryAt: number }
interface TranslationLine { sequence: number; text: string; context: ChatContextLine[] }
// The same words can mean something else later in the conversation, so every
// line has its own entry.
function entryKey(sequence: number, text: string, target: GameLocale): string {
  return `${target}\0${sequence}\0${text}`;
}
export class RoomChatTranslations {
  private entries = new Map<string, Translation>();
  private active = 0;
  private queue: (() => Promise<void>)[] = [];
  private pump(): void {
    while (this.active < 3 && this.queue.length) {
      const work = this.queue.shift()!;
      this.active++;
      void work().finally(() => { this.active--; this.pump(); });
    }
  }
  constructor(private request: TranslateMessage = requestChatTranslation,
    private now: () => number = Date.now) {}
  get(sequence: number, text: string, target: GameLocale): string | undefined {
    return this.entries.get(entryKey(sequence, text, target))?.text;
  }
  sync(lines: TranslationLine[], target: GameLocale, changed: () => void): void {
    const keys = new Set(lines.map(line => entryKey(line.sequence, line.text, target)));
    for (const key of this.entries.keys()) if (!keys.has(key)) this.entries.delete(key);
    for (const { sequence, text, context } of lines) {
      const key = entryKey(sequence, text, target);
      const previous = this.entries.get(key);
      if (previous && (previous.pending || previous.text !== undefined || previous.retryAt > this.now())) continue;
      const entry: Translation = { pending: true, retryAt: 0 };
      this.entries.set(key, entry);
      this.queue.push(async () => {
        if (this.entries.get(key) !== entry) return;
        const result = await this.request(text, target, context).catch(() => undefined);
        if (this.entries.get(key) !== entry) return;
        entry.pending = false;
        entry.retryAt = this.now() + 30000;
        entry.text = result;
        if (result !== undefined && result !== text) changed();
      });
    }
    this.pump();
  }
}

interface RoomLine { sequence: number; playerId: unknown; text: string }
/** Other players' lines, each with the conversation before it (oldest first). All
 *  recipients build the same context for a line, so the server translates it once. */
export function roomTranslationLines(chat: readonly RoomLine[], playerId: unknown,
  parse: (text: string) => string): TranslationLine[] {
  const said = chat.map(line => ({ ...line, text: parse(line.text) }))
    .filter(line => line.text.trim() && [...line.text].length <= maxTextLength);
  return said.flatMap((line, index) => {
    if (line.playerId === playerId) return [];
    const speakers = [line.playerId];
    const context = said.slice(Math.max(0, index - maxContextLines), index).map(earlier => {
      if (!speakers.includes(earlier.playerId)) speakers.push(earlier.playerId);
      return { speaker: speakers.indexOf(earlier.playerId) + 1, text: earlier.text };
    });
    return [{ sequence: line.sequence, text: line.text, context }];
  });
}

interface RoomTranslationHost {
  playerId: unknown;
  room: { id?: string; chat?: RoomLine[] };
  disposed?: boolean;
  visible?: boolean;
  connected?: boolean;
  view?: { render?(): void };
}
const sessions = new WeakMap<object, { roomId?: string; translations: RoomChatTranslations }>();
export function syncRoomChatTranslations(host: RoomTranslationHost, parse: (text: string) => string,
  request: TranslateMessage = requestChatTranslation): void {
  if (host.disposed || host.visible === false || host.connected === false) return;
  let session = sessions.get(host);
  if (!session || session.roomId !== host.room.id) {
    session = { roomId: host.room.id, translations: new RoomChatTranslations(request) };
    sessions.set(host, session);
  }
  const current = session;
  const target = gameLocale();
  const lines = roomTranslationLines(host.room.chat ?? [], host.playerId, parse);
  session.translations.sync(lines, target, () => {
    if (!host.disposed && host.visible !== false && host.connected !== false &&
        sessions.get(host) === current && host.room.id === current.roomId && gameLocale() === target) host.view?.render?.();
  });
}
export function translatedRoomChat(host: object, sequence: number, text: string): string | undefined {
  const translated = sessions.get(host)?.translations.get(sequence, text, gameLocale());
  return translated && translated !== text ? translated : undefined;
}
