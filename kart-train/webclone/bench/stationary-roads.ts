// Compatibility for legacy movable tags on provably unanimated scene roads.
// This does not implement moving platforms or invent conveyor acceleration.
import { isMovableRoad, roadDescriptorIssue, staticRoadIssue } from "./src/resources/track-road-descriptor.ts";
import type { RoadDescriptor, RoadMeshRef } from "./src/resources/track-road-extraction.ts";
import type { TrackRouteSummary } from "./src/resources/track-model-admission.ts";

const STATIC_NODE_CLASSES = new Set(["Relement", "ReTriList", "ReTriStrip"]);

export function stationaryRoadIssue(descriptor: RoadDescriptor, mesh: RoadMeshRef): string | undefined {
  if (!isMovableRoad(descriptor)) return "road is not marked movable=true";
  const issue = roadDescriptorIssue(descriptor, true);
  if (issue) return issue;
  const seen = new Set<RoadMeshRef>();
  for (let current: RoadMeshRef | undefined = mesh; current; current = current.parent) {
    if (seen.has(current)) return "road lineage contains a cycle";
    seen.add(current);
    const node = current.node;
    if (!STATIC_NODE_CLASSES.has(node.className)) return `unproven road node class: ${node.className}`;
    // PRS, visibility and path controllers all require a runtime; checking the
    // entire ancestry also rejects a static child carried by an animated parent.
    for (const slot of [0, 1, 2])
      if (node.slotOccurrences?.[slot] != null || node.slots?.[slot] != null)
        return `road lineage has a controller in slot ${slot}`;
  }
  return undefined;
}

export interface StationaryRoadAdmission { mesh: string; triangles: number }
export interface StationaryRoadRejection extends StationaryRoadAdmission { reason: string }

/** Preserve raw resources; project only proven stationary faces into static collision. */
export function admitStationaryRoads(road: TrackRouteSummary): {
  road: TrackRouteSummary; admitted: StationaryRoadAdmission[]; rejected: StationaryRoadRejection[];
} {
  const descriptors = new Map<RoadDescriptor, RoadDescriptor>();
  const accepted = new Map<RoadMeshRef, Set<RoadDescriptor>>();
  const counts = new Map<RoadMeshRef, number>();
  const rejected = new Map<RoadMeshRef, Map<string, StationaryRoadRejection>>();
  const deferred = [], triangles = [];
  for (const triangle of road.deferredRoadTriangles) {
    const { roadDescriptor: descriptor, origin: { mesh } } = triangle;
    const reason = stationaryRoadIssue(descriptor, mesh);
    if (reason) {
      deferred.push(triangle);
      let reasons = rejected.get(mesh);
      if (!reasons) rejected.set(mesh, reasons = new Map());
      const record = reasons.get(reason) ?? { mesh: mesh.node.name, triangles: 0, reason };
      record.triangles++;
      reasons.set(reason, record);
      continue;
    }
    let projected = descriptors.get(descriptor);
    if (!projected) {
      projected = { ...descriptor, road: { ...descriptor.road,
        attributes: descriptor.road.attributes.filter(attribute => attribute.name !== "movable") } };
      const issue = staticRoadIssue(projected);
      if (issue) throw new Error(`stationary road projection rejected: ${issue}`);
      descriptors.set(descriptor, projected);
    }
    triangles.push({ ...triangle, roadDescriptor: projected });
    let origins = accepted.get(mesh);
    if (!origins) accepted.set(mesh, origins = new Set());
    origins.add(descriptor);
    counts.set(mesh, (counts.get(mesh) ?? 0) + 1);
  }
  const rejections = [...rejected.values()].flatMap(reasons => [...reasons.values()]);
  if (!triangles.length) return { road, admitted: [], rejected: rejections };
  return {
    road: { ...road, collisionTriangles: [...road.collisionTriangles, ...triangles],
      deferredRoadTriangles: deferred,
      collisionStats: { ...road.collisionStats,
        admittedTriangleCount: road.collisionTriangles.length + triangles.length,
        deferredTriangleCount: deferred.length },
      roadIssues: road.roadIssues.filter(issue => !accepted.get(issue.mesh)?.has(issue.descriptor)) },
    admitted: [...counts].map(([mesh, count]) => ({ mesh: mesh.node.name, triangles: count })),
    rejected: rejections,
  };
}
