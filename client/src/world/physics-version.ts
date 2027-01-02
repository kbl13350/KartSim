/** V1 predates the native-axis ray test. New worlds and untagged recordings have different defaults. */
export type PhysicsVersion = 1 | 2;
export const CURRENT_PHYSICS_VERSION: PhysicsVersion = 2;

export function parsePhysicsVersion(value: unknown): PhysicsVersion {
  if (value === undefined || value === 1) return 1;
  if (value === 2) return 2;
  throw new Error("指法文件的 physicsVersion 必须为数字 1 或 2。");
}
