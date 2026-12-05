// Headless scene for the page's moving obstacles: composes node transforms and
// PRS animation itself, then feeds the native MovingObstacleAnimator and
// ObstacleSurface so training physics collides with the same triangles.
import { admitMovingObstacle,
  type MovingObstacleAnimator } from "./src/resources/moving-obstacle.ts";
import { createPrsRuntime, isTrackPrs, sampleTrackPrs,
  type ParsedTrackPrs, type PrsRuntime, type TrackTransform } from "./src/resources/track-prs-animation.ts";

interface Bounds { min: number[]; max: number[] }

interface NodeState {
  node: any;
  base: TrackTransform;
  prs?: ParsedTrackPrs;
  runtime?: PrsRuntime;
  children: NodeState[];
  matrix: number[];
  bounds?: Bounds;
}

interface AnimatorState {
  animator: MovingObstacleAnimator;
  root: NodeState;
  nodes: Map<object, number[]>;
  bounds: Map<object, any>;
}

export interface ObstacleManager {
  readonly count: number;
  run(world: any, timeMs: number, step: () => void): void;
  snapshot(): any[];
  reset(timeMs: number): void;
}

const IDENTITY_BASIS = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];

function baseTransform(node: any): TrackTransform {
  const position = Array.from((node.position ?? [0, 0, 0]) as ArrayLike<number>);
  const scale = Array.from((node.scale ?? [1, 1, 1]) as ArrayLike<number>);
  const basis = (node.transform ?? IDENTITY_BASIS) as number[][];
  return { position, scale, basis: basis.map(row => Array.from(row)) };
}

/** Column-major matrix: Three-style layout used by transformObstaclePoint. */
function composeMatrix(transform: TrackTransform): number[] {
  const { position, basis, scale } = transform;
  const [sx, sy, sz] = scale;
  return [
    basis[0]![0]! * sx!, basis[1]![0]! * sx!, basis[2]![0]! * sx!, 0,
    basis[0]![1]! * sy!, basis[1]![1]! * sy!, basis[2]![1]! * sy!, 0,
    basis[0]![2]! * sz!, basis[1]![2]! * sz!, basis[2]![2]! * sz!, 0,
    position[0]!, position[1]!, position[2]!, 1,
  ];
}

function multiply(a: number[], b: number[]): number[] {
  const out = new Array<number>(16);
  for (let column = 0; column < 4; column++) {
    for (let row = 0; row < 4; row++) {
      out[column * 4 + row] = a[row]! * b[column * 4]!
        + a[4 + row]! * b[column * 4 + 1]!
        + a[8 + row]! * b[column * 4 + 2]!
        + a[12 + row]! * b[column * 4 + 3]!;
    }
  }
  return out;
}

function transformPoint(matrix: number[], point: ArrayLike<number>, target: number[]): void {
  const x = point[0]!, y = point[1]!, z = point[2]!;
  target[0] = matrix[0]! * x + matrix[4]! * y + matrix[8]! * z + matrix[12]!;
  target[1] = matrix[1]! * x + matrix[5]! * y + matrix[9]! * z + matrix[13]!;
  target[2] = matrix[2]! * x + matrix[6]! * y + matrix[10]! * z + matrix[14]!;
}

function buildNode(node: any): NodeState {
  const prs = node.slotOccurrences?.[1]?.value;
  const animated = prs && isTrackPrs(prs) ? prs : undefined;
  return {
    node, base: baseTransform(node), prs: animated,
    runtime: animated ? createPrsRuntime() : undefined,
    children: (node.children ?? []).map(buildNode), matrix: [],
  };
}

function localTransform(state: NodeState, timeMs: number): TrackTransform {
  return state.prs && state.runtime
    ? sampleTrackPrs(state.prs, state.runtime, timeMs, state.base)
    : state.base;
}

function updateBounds(state: NodeState, world: number[], bounds: Bounds, scratch: number[]): void {
  const local = state.node.bounds0;
  if (local?.min && local?.max) {
    for (let index = 0; index < 8; index++) {
      const point = [
        index & 1 ? local.max[0] : local.min[0],
        index & 2 ? local.max[1] : local.min[1],
        index & 4 ? local.max[2] : local.min[2],
      ];
      transformPoint(world, point, scratch);
      for (let axis = 0; axis < 3; axis++) {
        bounds.min[axis] = Math.min(bounds.min[axis]!, scratch[axis]!);
        bounds.max[axis] = Math.max(bounds.max[axis]!, scratch[axis]!);
      }
    }
  }
  for (const child of state.children) updateBounds(child, child.matrix, bounds, scratch);
}

function updateNode(state: NodeState, parent: number[] | undefined, timeMs: number,
  matrices: Map<object, number[]>): void {
  const local = composeMatrix(localTransform(state, timeMs));
  state.matrix = parent ? multiply(parent, local) : local;
  matrices.set(state.node, state.matrix);
  for (const child of state.children) updateNode(child, state.matrix, timeMs, matrices);
}

export function buildObstacleManager(trackObjects: readonly any[]): ObstacleManager {
  const states: AnimatorState[] = [];
  for (const object of trackObjects) {
    if (object.kind !== "ToMovableObject") continue;
    const admission = admitMovingObstacle(object as any);
    if (admission.status !== "admit" || admission.collisionTriangleCount === 0) continue;
    const root = buildNode(object.object);
    states.push({ animator: admission.animator, root, nodes: new Map(), bounds: new Map() });
  }
  const scratch = [0, 0, 0];
  const animators = states.map(state => state.animator);
  let surface: any;
  let pairs = new WeakSet<object>();
  let paired = false;
  const render = (timeMs: number) => {
    for (const state of states) {
      updateNode(state.root, undefined, timeMs, state.nodes);
      const bounds: Bounds = { min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] };
      updateBounds(state.root, state.root.matrix, bounds, scratch);
      state.bounds.set(state.root.node, { kind: "ordinary", min: bounds.min, max: bounds.max });
    }
  };
  return {
    count: states.length,
    reset(timeMs: number) {
      surface = undefined;
      pairs = new WeakSet<object>();
      paired = false;
      for (const state of states) {
        state.animator.reset();
        const resetNode = (node: NodeState) => {
          if (node.prs) node.runtime = createPrsRuntime();
          node.children.forEach(resetNode);
        };
        resetNode(state.root);
      }
      render(timeMs);
    },
    run(world: any, timeMs: number, step: () => void) {
      if (!states.length) { step(); return; }
      world.data = { ...world.data, obstacleAnimators: animators };
      world.obstacleClientWorldElements = (node: object) => {
        for (const state of states) if (state.nodes.has(node)) return state.nodes.get(node);
      };
      world.obstacleClientWorldBounds = (node: object) => {
        for (const state of states) if (state.bounds.has(node)) return state.bounds.get(node);
      };
      world.obstacleSurface = surface;
      world.obstacleKartPairs = pairs;
      world.obstacleKartPaired = paired;
      world.pendingObstacleTriangles = undefined;
      step();
      surface = world.obstacleSurface;
      paired = world.obstacleKartPaired;
      render(timeMs);
    },
    snapshot() {
      return states.flatMap(state => state.animator.updateSnapshot());
    },
  };
}



