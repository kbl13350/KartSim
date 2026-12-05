// Validate the native game's discovery results, retaining exact reverse/alias paths.
export const validTrackId = id => typeof id === 'string' && /^[a-z0-9][a-z0-9_-]{0,95}$/i.test(id);

export function createViewerCatalog(choices, hasAsset) {
  const grouped = new Map(), issues = [];
  for (const choice of choices) {
    if (!validTrackId(choice.id) || typeof choice.path !== 'string' ||
        choice.path.split(/[\\/]/).includes('..') || !hasAsset(choice.path)) {
      issues.push({ code: 'CATALOG_ASSET_INVALID', severity: 'skip',
        message: `跳过无有效模型资源的目录项：${choice.id ?? '未知 ID'}` });
      continue;
    }
    const key = choice.id.toLowerCase();
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(choice);
  }
  const tracks = [];
  for (const group of grouped.values()) {
    const paths = new Set(group.map(c => c.path.toLowerCase()));
    if (paths.size > 1) {
      issues.push({ code: 'CATALOG_ID_CONFLICT', severity: 'skip',
        message: `同一地图 ID 指向多个模型，跳过自动选择：${group[0].id}（${group.map(c => c.path).join(' / ')}）` });
      continue;
    }
    const c = group[0];
    tracks.push({ id: c.id, path: c.path, title: c.title || c.id,
      reverse: !!c.reverse, gameType: c.gameType, theme: c.theme });
  }
  tracks.sort((a, b) => a.id.localeCompare(b.id, 'en', { numeric: true }));
  return { tracks, issues };
}

export function resolveViewerTrack(catalog, id) {
  const choice = catalog.tracks.find(t => t.id.toLowerCase() === String(id).toLowerCase());
  if (!choice) throw new Error(`CATALOG_TRACK_NOT_FOUND：资源目录中没有可选择的地图 ${id}；可从右上角切换。`);
  return choice;
}
