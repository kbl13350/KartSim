import { S4 } from "../generated/world.js";
import type { FlyingPetPresentation } from "./flying-pet-presentation";

/**
 * Ordinary pets and flying pets use the same RePet2 / PetSequence format.
 * Give the common reader its own view and cache for slot 21, including the
 * addModelFolder fallbacks in param.bml. A flying pet with the same name
 * must never supply a model or texture for an ordinary pet.
 */
interface PetEntry { readonly kind?: string; readonly internalId: string; readonly itemId?: number }
interface PetLibrary {
  readonly region?: string;
  get?(path: string): unknown;
  exactCanonicalCandidates(path: string): readonly unknown[];
  itemTableGarageDefinitions?(): Promise<readonly PetEntry[]>;
  timeAttackGarageCatalog?(): Promise<{ equipment: readonly PetEntry[] }>;
}
const petLibraries = new WeakMap<PetLibrary, object>();

function ordinaryPath(path: string): string {
  return path.replace(/^flyingPet_\//, "pet_/");
}

function groundPetLibrary(library: PetLibrary): object {
  let view = petLibraries.get(library);
  if (!view) {
    view = {
      region: library.region ?? "unknown",
      get: (path: string) => library.get?.(ordinaryPath(path)),
      exactCanonicalCandidates: (path: string) => library.exactCanonicalCandidates(ordinaryPath(path)),
    };
    petLibraries.set(library, view);
  }
  return view;
}

type PetMode = "preview" | "linked-preview" | "foot" | "passenger" | "race" | "card" | "icon";
const offsets: Record<PetMode, readonly [number, number, number]> = {
  // Native z-up coordinates relative to the kart body or standing driver. Keep the other side free for slot 52.
  preview: [-1.05, -0.65, 0],
  "linked-preview": [-1.5, -0.86, 0],
  foot: [-1.05, -0.4, 0],
  passenger: [-0.72, 0.4, 0.4],
  race: [-0.8, 0.4, 0.72],
  card: [0, 0, 0],
  icon: [0, 0, 0],
};

export interface GroundPetOptions {
  library: PetLibrary;
  item?: PetEntry;
  itemId?: number;
  environment: unknown;
  binding: unknown;
  colors?: { primary: number; high: number };
  mode?: PetMode;
}

export type GroundPet = FlyingPetPresentation;

/** Reuse the preview animator, never the flying pet's launch, switch or effects. */
export async function loadGroundPet(options: GroundPetOptions): Promise<GroundPet | undefined> {
  const { library, itemId, mode = "preview" } = options;
  if (!options.item && !itemId) return;
  try {
    const item = options.item ?? (await library.itemTableGarageDefinitions?.() ??
      (await library.timeAttackGarageCatalog?.())?.equipment)?.find(
      entry => entry.kind === "pet" && entry.itemId === itemId);
    if (!item || (item.kind && item.kind !== "pet") || !/^[\w-]+$/.test(item.internalId)) return;
    const pet = new S4(undefined);
    await pet.loadCompanion({
      library: groundPetLibrary(library), item: { internalId: item.internalId },
      colors: options.colors ?? { primary: 0xff000000, high: 0xff000000 },
      environment: options.environment, binding: options.binding,
      animate: mode !== "icon", previewPosition: offsets[mode],
    }, mode === "race" || mode === "passenger");
    pet.object.name = "GroundPet:" + item.internalId;
    return pet;
  } catch {
    // A failed mesh or motion promise is cached by the common asset reader.
    // Retry on the next outfit change, keeping the current kart usable.
    petLibraries.delete(library);
    return undefined;
  }
}
