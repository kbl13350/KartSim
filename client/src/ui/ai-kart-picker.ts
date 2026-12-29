import { C7 } from "../generated/ui.js";
import { aiKartAllowed, type AIKart } from "../timeattack/ai-run-selection";
import { defaultLocalProfile } from "./local-profile";

interface PickerOptions {
  library: unknown;
  root: HTMLElement;
  environment: unknown;
  stageBinding: unknown;
  catalog: { karts: AIKart[]; characters: Array<{ itemId: number; path: string }> };
  selectedKart: AIKart;
  selectedCharacterItemId: number;
  onHover?(): void;
  onActivate?(): void;
  onInteraction?(): void;
}
interface GarageView { show(): void; dispose(): void }

export function stockKartProfile(kart: AIKart, characterId: number) {
  const profile = defaultLocalProfile();
  profile.equipment.itemIds[1] = characterId;
  profile.equipment.itemIds[3] = kart.itemId;
  profile.equipment.systemKart = kart.systemKey;
  return profile;
}

/** The single-player garage, using the full resource catalog and a stock-only draft. */
export class AIKartPicker {
  private view?: GarageView;
  private closed = false;
  private constructor(private readonly done: (kart?: AIKart) => void) {}

  static async open(options: PickerOptions, done: (kart?: AIKart) => void): Promise<AIKartPicker> {
    const picker = new AIKartPicker(done);
    const karts = options.catalog.karts.filter(aiKartAllowed);
    const { selectedKart, ...garage } = options;
    picker.view = await (C7 as unknown as { load(options: Record<string, unknown>): Promise<GarageView> }).load({
      ...garage, stockKartSelection: true, profile: stockKartProfile(selectedKart, options.selectedCharacterItemId),
      selectedKartItemId: selectedKart.itemId, selectedKartSystemKey: selectedKart.systemKey,
      // No ownership filter: AI runs can use every playable stock kart.
      catalog: { karts, characters: options.catalog.characters, equipment: [], stuff: [] },
      onConfirm: ({ kart }: { kart: AIKart }) => {
        if (karts.includes(kart) && aiKartAllowed(kart)) picker.finish(kart);
      },
      onCancel: () => picker.dispose(), onFavoriteChange: () => {}, onNotice: () => {},
    });
    picker.view.show();
    return picker;
  }
  dispose(): void { this.finish(); }
  private finish(kart?: AIKart): void {
    if (this.closed) return;
    this.closed = true; this.view?.dispose(); this.done(kart);
  }
}
