// Supplemental archives carry full canonical paths and are absent from the
// original aaa.pk, which still validates the unmodified base archives.
export const UPDATE_TABLES = "client_update.rho";
export const PANDA_STORY = "scenario_panda.rho";
export const UPDATE_TRACKS = ["panda_I01", "panda_R02", "panda_S01", "panda_S02",
  "tomb_I11", "tomb_R08", "tomb_R06_rvs"];
export const SEASON_ARCHIVES = ["season_catalog.rho", "season_room.rho", "pet_season.rho",
  "season_style.rho", "season_costumes.rho", "season_home.rho", "season_intro.rho"] as const;
const seasonal = new Set<string>(SEASON_ARCHIVES);

export const CLIENT_UPDATE_CONTAINERS = [
  ...SEASON_ARCHIVES,
  UPDATE_TABLES, PANDA_STORY, "kart_xun.rho", "theme_panda.rho", "theme_tomb_update.rho",
  "character_wei.rho", "character_shao.rho", "character_meibao.rho", "character_paobao.rho",
  "sound_bgm_panda.rho", "dialog2_selectTrackEx_panda.rho", "track_cards.rho",
  ...UPDATE_TRACKS.map(id => `track_${id}.rho`),
];
const names = new Set(CLIENT_UPDATE_CONTAINERS.map(name => name.toLowerCase()));

export function standaloneMount(name: string): string {
  return names.has(name.toLowerCase()) ? "" : name.replace(/\.rho$/i, "");
}

// Only records from the merged tables take precedence. Preserve unrelated
// duplicate entries for the library's normal ambiguity checks.
export class ClientUpdate {
  private readonly paths = new Set<string>();

  order(name: string): number {
    const key = name.toLowerCase();
    if (seasonal.has(key)) return -2;
    if (key === "track_cards.rho") return 2;
    return key === UPDATE_TABLES || key === PANDA_STORY ? -1 : names.has(key) ? 1 : 0;
  }

  shadows(path: string, archive?: string): boolean {
    const key = archive?.toLowerCase();
    const lower = path.toLowerCase();
    if (this.paths.has(lower)) return true;
    if (key && (seasonal.has(key) || key === UPDATE_TABLES || key === PANDA_STORY)) this.paths.add(lower);
    return false;
  }
}

// A texture search can fall through to shared textures only when the
// directory has a single logical owner. Keep physical names for downloads.
export function updateContainerId(archive: string, path: string, base: ReadonlyMap<string, string>): string | undefined {
  if (archive === "track_cards.rho") {
    const id = path.split("/")[1]?.toLowerCase();
    return base.get(`track_${id}.rho`) ?? "rho5:datapack3";
  }
  if (archive === "track_tomb_r06_rvs.rho") return "rho5:datapack3";
  if (archive === "theme_tomb_update.rho") return base.get("theme_tomb.rho");
  if (archive === "theme_panda.rho" && path.startsWith("item/")) return base.get("item.rho");
  return undefined;
}
