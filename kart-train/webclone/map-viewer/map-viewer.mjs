// Public, lazy API shared by the standalone page and future feature hosts.
import { createSharedResourceService, createMapController } from './section-service.mjs';
export { mountTrackPicker } from './section-picker.mjs';

export const mapResources = createSharedResourceService(async (version, onProgress) => {
  const { prepareViewerResources } = await import('./viewer-resources.mjs');
  return prepareViewerResources(onProgress, version);
});

const owners = new WeakMap();
export function createMapViewer({ root = globalThis.document, resources = mapResources, version = 'p3553', onListenerError } = {}) {
  const viewport = root?.querySelector?.('#viewport');
  if (!viewport)
    throw new TypeError('Viewer root must contain the map viewer DOM template (#viewport)');
  if (owners.has(viewport)) throw new Error('This viewer viewport already has a controller; dispose it before mounting another');
  const controller = createMapController({ root, resources, version, onListenerError,
    createSession: async options => (await import('./viewer.js')).createSectionViewer(options) });
  owners.set(viewport, controller);
  controller.on('dispose', () => owners.delete(viewport));
  return controller;
}
