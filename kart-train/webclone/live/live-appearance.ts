/** Session equipment follows the panel in Ready and every driving mode; the account defaults stay intact. */
const fields = [["character", 1], ["paint", 2], ["dye", 70]] as const;
type Field = typeof fields[number][0];
interface Applied { base: Partial<Record<Field, number>>; values: Partial<Record<Field, number>> }
const applied = new WeakMap<object, Applied>();

export async function applyGlobalAppearance(host: any, selection: any): Promise<{ selection: any; profile: any }> {
  const response = await fetch("/ai/appearance", { cache: "no-store", signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error("无法读取全局外观，请确认离线驾驶服务已更新并重启。");
  const { settings } = await response.json().catch(() => {
    throw new Error("离线驾驶服务尚未更新，请关闭离线驾驶窗口后重新打开。");
  });
  if (!settings || !["character", "paint", "dye"].every(key =>
    settings[key] === null || (Number.isInteger(settings[key]) && settings[key] > 0)))
    throw new Error("全局外观设置无效，请在控制面板重新保存。");
  const previous = host.getProfile(), previousApplied = applied.get(host);
  if (fields.every(([key]) => settings[key] === null) && !previousApplied)
    return { selection, profile: previous };
  const catalog = await host.getLibrary().timeAttackGarageCatalog();
  const character = settings.character === null ? undefined :
    catalog.characters.find((row: any) => row.itemId === settings.character);
  if (settings.character !== null && !character) throw new Error("当前游戏资源没有所选角色，请在面板重新选择。");
  for (const [key, category] of [["paint", 2], ["dye", 70]] as const)
    if (settings[key] !== null && !catalog.equipment.some((row: any) => row.category === category && row.itemId === settings[key]))
      throw new Error("当前游戏资源没有所选喷漆或颜色，请在面板重新选择。");
  const itemIds = { ...previous.equipment.itemIds };
  const nextApplied: Applied = { base: {}, values: {} };
  for (const [key, category] of fields) {
    const current = itemIds[category];
    const base = previousApplied && Object.hasOwn(previousApplied.values, key) && current === previousApplied.values[key]
      ? previousApplied.base[key] : current;
    itemIds[category] = settings[key] ?? base;
    if (settings[key] !== null) {
      nextApplied.base[key] = base;
      nextApplied.values[key] = settings[key];
    }
  }
  const targetCharacter = character ?? (itemIds[1] !== selection.characterItemId
    ? catalog.characters.find((row: any) => row.itemId === itemIds[1]) : undefined);
  if (itemIds[1] !== selection.characterItemId && !targetCharacter)
    throw new Error("原角色资源不可用，请先在游戏车库选择角色。");
  const next = targetCharacter ? { ...selection, characterPath: targetCharacter.path, characterItemId: targetCharacter.itemId } : selection;
  const profile = { ...previous, equipment: { ...previous.equipment, itemIds } };
  host.setProfile(profile);
  host.setSelection(next);
  if (Object.keys(nextApplied.values).length) applied.set(host, nextApplied);
  else applied.delete(host);
  return { selection: next, profile };
}

/** Run inside Ready's opening lock, before its avatar/paint assets are loaded. */
export async function prepareReadyAppearance(host: any, selection: any): Promise<{ selection: any; profile: any }> {
  try {
    return await applyGlobalAppearance(host, selection);
  } catch (error) {
    // A failed preferences read must not prevent login or opening the garage to repair a choice.
    host.hud.showDebugText(`外观设置暂未应用：${error instanceof Error ? error.message : String(error)}`, "error");
    return { selection, profile: host.getProfile() };
  }
}

export async function startWithAppearance(host: any, selection: any): Promise<void> {
  const previousSelection = host.getSelection(), previousProfile = host.getProfile(), previousApplied = applied.get(host);
  const prepared = await applyGlobalAppearance(host, selection);
  try {
    await host.startRace(prepared.selection);
  } finally {
    if (!host.shell.started) {
      host.setProfile(previousProfile); host.setSelection(previousSelection);
      if (previousApplied) applied.set(host, previousApplied); else applied.delete(host);
    }
  }
}
