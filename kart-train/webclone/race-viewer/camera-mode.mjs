export const DEFAULT_CAMERA_MODE = 'play';
export const SPECTATOR_FOV = 65;
export const SPECTATOR_NEAR = .15;

export function restoreSpectatorCamera(camera) {
  camera.matrixAutoUpdate = true;
  if (camera.fov === SPECTATOR_FOV && camera.near === SPECTATOR_NEAR) return;
  camera.fov = SPECTATOR_FOV;
  camera.near = SPECTATOR_NEAR;
  camera.updateProjectionMatrix();
}
