import type { RiderCard } from "../menus/menus-api";
import type { ImageCache } from "../ui/bml-kit";
import type { RoomViewPlayer } from "./lobby-room-view";

type Layer = "clubMark" | "clubFrame" | "emblem02" | "emblem03";
type Decorations = Pick<RiderCard, "club" | "mainEmblems">;
type Lookup = (nickname: string, signal: AbortSignal) => Promise<Decorations>;
interface Entry {
  name: string;
  paths?: Partial<Record<Layer, string>>;
  pending?: AbortController;
  retryAt?: number;
}

function layerPaths({ club, mainEmblems }: Decorations): Entry["paths"] {
  const [first, second] = mainEmblems;
  return {
    clubMark: club && `etc_/clubMark/clubMark_${club.mark}_s.png`,
    clubFrame: club && `etc_/clubMark/clubFrame/clubFrame_${club.frame}_s.png`,
    emblem02: first ? `etc_/emblem/${first}_20.png` : undefined,
    emblem03: second ? `etc_/emblem/${second}_20.png` : undefined,
  };
}

/** Room snapshots identify riders but omit the public card's club and emblems.
 * Fetch on arrival, independently of the order the room draws its seats in. */
export class LobbyRoomEmblems {
  private readonly entries = new Map<string, Entry>();
  private loading = 0;

  constructor(private readonly lookup: Lookup,
    private readonly images: Pick<ImageCache, "path">,
    private readonly changed: () => void) {}

  update(members: readonly RoomViewPlayer[]): void {
    for (const [id, entry] of this.entries) {
      if (members.some(member => member.playerId === id && member.name === entry.name)) continue;
      entry.pending?.abort();
      this.entries.delete(id);
    }
    for (const { playerId, name } of members) {
      if (!this.entries.has(playerId)) this.entries.set(playerId, { name });
    }
    this.loadNext();
  }

  private loadNext(): void {
    for (const entry of this.entries.values()) {
      if (this.loading >= 3) break;
      if (entry.paths || entry.pending || (entry.retryAt ?? 0) > Date.now()) continue;
      const request = entry.pending = new AbortController();
      this.loading++;
      void this.lookup(entry.name, request.signal).then(card => {
        if (request.signal.aborted) return;
        entry.paths = layerPaths(card);
        this.changed();
      }, () => {
        // Keep the original empty slots. Retry on a later room update, never per frame.
        entry.retryAt = Date.now() + 30_000;
      }).finally(() => {
        entry.pending = undefined;
        this.loading--;
        this.loadNext();
      });
    }
  }

  /** A just-opened rider card supersedes a slower background lookup. */
  refresh(player: RoomViewPlayer, card: Decorations): void {
    const entry = this.entries.get(player.playerId);
    if (entry?.name !== player.name) return;
    entry.pending?.abort();
    entry.paths = layerPaths(card);
    this.changed();
  }

  image(player: RoomViewPlayer, layer: Layer): CanvasImageSource | undefined {
    const entry = this.entries.get(player.playerId);
    const path = entry?.name === player.name && entry.paths?.[layer];
    return path ? this.images.path(path)?.image : undefined;
  }
}
