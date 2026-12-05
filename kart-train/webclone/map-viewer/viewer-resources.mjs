// Shared discovery only: no map parsing, route extraction or WebGL renderer.
import { Sw } from '@game/generated/library.js';
import { loadLegacyResourceBundle } from '@game/resources/legacy-adapter.ts';
import { timeAttackTrackCatalogAll } from '@game/resources/track-catalog.ts';
import { createViewerCatalog } from './section-catalog.mjs';

export async function prepareViewerResources(onProgress, version = 'p3553') {
  if (version !== 'p3553') throw new Error(`Unsupported resource version: ${version}; this host mounts p3553`);
  const bundle = await loadLegacyResourceBundle(version, onProgress);
  const library = await Sw.load(bundle.sources, undefined, bundle.archiveIndexes);
  const catalog = createViewerCatalog(await timeAttackTrackCatalogAll(library), path => !!library.get(path));
  return { library, catalog };
}
