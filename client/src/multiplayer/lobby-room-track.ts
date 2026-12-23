import { isFlag, specialMode } from "./rotation-rules";
import { findTrackChoice } from "../resources/track-duplicates";
import { tr } from "../i18n/locale";
/** Resolves and paints the current room's selected or random track card. */

import { timeAttackTrackCatalogAll, deathmatchTrackCatalog, itemTrackCatalog, type TrackLibrary } from "../resources/track-catalog";
import { DEATHMATCH_RANDOM_LABEL } from "./lobby-deathmatch-mode";
import { isCustomTrackId } from "../mapeditor/design";
import { ensurePublishedMap } from "../mapeditor/custom-map-loader";

interface ByteEntry { bytes(): Promise<Uint8Array> }
interface DecodedPng { width: number; height: number; pixels: ArrayLike<number> }
interface TrackCard { id: string; title: string; path: string }

export interface LobbyRoomTrackHost {
  room: { trackId?: string; randomTrackCode?: unknown };
  library: {
    timeAttackTrackCatalog(): Promise<TrackCard[]>;
    get(path: string): { canonicalPath?: string; virtualPath: string } | undefined;
    resolveContainerPath(path: string, containerPath: string): {
      status: string;
      entry: ByteEntry;
    };
    trackMetadata(trackId: string): Promise<{
      difficulty?: unknown;
      [key: string]: unknown;
    } | undefined>;
  };
  actions: { onError?(error: unknown): void };
  disposed: boolean;
  trackIdentity?: string;
  trackLoad: number;
  trackImage?: unknown;
  trackReverseStamp?: unknown;
  trackIcon?: unknown;
  trackDifficulty?: unknown;
  trackTitle: string;
  view: { render(): void };
}

export interface LobbyRoomTrackDependencies {
  randomTrack(code: unknown): {
    code: string;
    title: string;
    cardToken: string;
  } | undefined;
  mode(room: LobbyRoomTrackHost["room"]): string;
  uiResource(library: LobbyRoomTrackHost["library"], roots: string[],
    token: string): ByteEntry;
  decodePng(bytes: Uint8Array): Promise<DecodedPng>;
  canvas(image: DecodedPng): unknown;
  roadblockTracks(library: LobbyRoomTrackHost["library"]): Promise<TrackCard[]>;
  theme(metadata: Record<string, unknown>): string | undefined;
  /** Tracks of 道具赛 rooms; defaults to the library's item catalog. */
  itemTracks?(library: LobbyRoomTrackHost["library"]): Promise<TrackCard[]>;
}

export async function loadLobbyRoomTrack(host: LobbyRoomTrackHost,
  dependencies: LobbyRoomTrackDependencies): Promise<void> {
  const trackId = host.room.trackId;
  const random = host.room.randomTrackCode === undefined ? undefined
    : dependencies.randomTrack(host.room.randomTrackCode);
  const identity = random ? `random:${random.code}` : trackId;
  if (identity === host.trackIdentity) return;
  host.trackIdentity = identity;
  const generation = ++host.trackLoad;
  host.trackImage = undefined;
  host.trackReverseStamp = undefined;
  host.trackIcon = undefined;
  host.trackDifficulty = undefined;
  host.trackTitle = trackId ? tr("正在加载赛道…") : tr("尚未选择赛道");

  if (random) {
    host.trackTitle = dependencies.mode(host.room) === "deathmatch" ? tr(DEATHMATCH_RANDOM_LABEL)
      : dependencies.mode(host.room) === "lte"
      ? tr("全部随机（LTE限定3张）") : tr(random.title);
    try {
      const token = dependencies.mode(host.room) === "lte"
        ? "lteRandom@zz" : random.cardToken;
      const image = await dependencies.decodePng(
        await dependencies.uiResource(host.library,
          ["dialog2_/selectTrackEx"], token).bytes());
      if (host.disposed || generation !== host.trackLoad) return;
      host.trackImage = dependencies.canvas(image);
      host.view.render();
    } catch (error) {
      if (!host.disposed && generation === host.trackLoad) {
        host.actions.onError?.(error);
      }
    }
    return;
  }
  if (!trackId) {
    host.view.render();
    return;
  }
  try {
    const gameplay = dependencies.mode(host.room);
    const tracks = await (gameplay === "roadblock"
      ? dependencies.roadblockTracks(host.library)
      : gameplay === "deathmatch" ? deathmatchTrackCatalog(host.library as unknown as TrackLibrary)
      : isFlag(gameplay) ? timeAttackTrackCatalogAll(host.library as unknown as TrackLibrary)
      : specialMode(gameplay)?.item || gameplay === "item" || gameplay === "rpItem" || gameplay === "tierItem"
        ? (dependencies.itemTracks ?? (library =>
          itemTrackCatalog(library as unknown as TrackLibrary)))(host.library)
        : host.library.timeAttackTrackCatalog());
    let track = findTrackChoice(tracks, trackId);
    // 地图工坊的地图可能是进游戏之后才发布的：向数据服务取来再找一次。
    if (!track && isCustomTrackId(trackId) && await ensurePublishedMap(host.library, trackId)) {
      track = findTrackChoice(await host.library.timeAttackTrackCatalog(), trackId);
    }
    if (!track) throw new Error(tr("本地资源中没有房主选择的赛道"));
    const resource = host.library.get(track.path);
    if (!resource) throw new Error(tr("赛道资源缺失"));
    const canonical = (resource.canonicalPath ?? resource.virtualPath)
      .replaceAll("\\", "/");
    // The original Brave card lives under R07 even though its model aliases A07.
    const card = gameplay === "brave"
      ? { status: "found", entry: dependencies.uiResource(host.library,
        ["track_/village_R07"], "xt_trackCard") }
      : host.library.resolveContainerPath(track.path,
        `${canonical.slice(0, canonical.lastIndexOf("/") + 1)}xt_trackCard.png`);
    if (card.status !== "found") {
      throw new Error(tr("赛道卡片资源缺失或不唯一"));
    }
    const metadata = await host.library.trackMetadata(trackId);
    const theme = metadata && dependencies.theme(metadata);
    if (!theme || metadata?.difficulty === undefined) {
      throw new Error(tr("赛道主题或难度资源缺失"));
    }
    const [trackImage, icon, reverse] = await Promise.all([
      dependencies.decodePng(await card.entry.bytes()),
      dependencies.decodePng(await dependencies.uiResource(host.library,
        ["dialog2_/selectTrackEx"], `${theme}_1`).bytes()),
      /_rvs$/i.test(trackId)
        ? dependencies.decodePng(await dependencies.uiResource(host.library,
          ["stage_/common"], "큰리버스트랙").bytes())
        : undefined,
    ]);
    if (host.disposed || generation !== host.trackLoad) return;
    const imageCanvas = dependencies.canvas(trackImage);
    const iconCanvas = dependencies.canvas(icon);
    host.trackIcon = iconCanvas;
    host.trackDifficulty = metadata.difficulty;
    if (reverse) host.trackReverseStamp = dependencies.canvas(reverse);
    host.trackImage = imageCanvas;
    host.trackTitle = track.title;
    host.view.render();
  } catch (error) {
    if (!host.disposed && generation === host.trackLoad) {
      host.trackTitle = tr("赛道资源不可用");
      host.view.render();
      host.actions.onError?.(error);
    }
  }
}
