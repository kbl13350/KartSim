import type { GroundPet, GroundPetOptions } from "../world/ground-pet";

interface PetOwner {
  setGroundPet(pet: GroundPet, seated: boolean): void;
}

/** A rider owns its ordinary pet even when a kart supplies the mount. */
export async function equipGroundPet(character: unknown, library: unknown, itemId: number | undefined,
  environment: unknown, binding: unknown, mode: "race" | "preview" | "linked-preview" | "foot" | "passenger"): Promise<boolean> {
  if (!itemId) return false;
  let pet: GroundPet | undefined;
  try {
    const { loadGroundPet } = await import("../world/ground-pet");
    pet = await loadGroundPet({ library: library as GroundPetOptions["library"],
      itemId, environment, binding, mode });
    if (!pet) return false;
    (character as PetOwner).setGroundPet(pet, mode !== "foot" && mode !== "passenger");
    return true;
  } catch (error) {
    pet?.dispose();
    console.warn(`宠物 ${itemId} 加载失败`, error);
    return false;
  }
}
