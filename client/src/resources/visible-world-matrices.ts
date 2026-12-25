import { Object3D } from "three";

const baseUpdateMatrixWorld = Object3D.prototype.updateMatrixWorld;

/**
 * updateMatrixWorld(true) for the visible part of a tree only: a kart's tree
 * holds dozens of hidden booster effect scenes (about 3,500 of its 4,000
 * nodes), which nothing draws or reads while hidden. An object with its own
 * updateMatrixWorld (a camera, a skinned mesh) is updated the usual way.
 */
export function updateVisibleWorldMatrices(object: Object3D): void {
  if (object.updateMatrixWorld !== baseUpdateMatrixWorld) {
    object.updateMatrixWorld(true);
    return;
  }
  if (object.matrixAutoUpdate) object.updateMatrix();
  if (object.matrixWorldAutoUpdate) {
    if (object.parent) object.matrixWorld.multiplyMatrices(object.parent.matrixWorld, object.matrix);
    else object.matrixWorld.copy(object.matrix);
  }
  object.matrixWorldNeedsUpdate = false;
  for (const child of object.children) if (child.visible) updateVisibleWorldMatrices(child);
}
