"""Validate the entire generated continent before the expensive Blender build.

Run ``python3 tools/city/blender/verify_terrain.py`` from client.  ``--props``
also audits the placement metadata emitted by a completed Blender build.
The RHO verifier remains the authority for the shipped collision geometry.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from continent import Continent, EXTENT_X, EXTENT_Y, coast_distance, distance_segment, water_at


GRADE_LIMIT = {'expressway': .13, 'avenue': .20, 'street': .20, 'trail': .20}
SHOULDER_STEP_LIMIT = .35  # maximum height change over a 0.5 m lateral sample
JOIN_TOLERANCE = .25


def pairs(road):
    points = road['points']
    return list(zip(points, points[1:] + (points[:1] if road.get('closed') else [])))


def intersection(a, b, c, d):
    """Return segment intersection parameters, without joining overpasses."""
    rx, ry, sx, sy = b[0]-a[0], b[1]-a[1], d[0]-c[0], d[1]-c[1]
    determinant = rx*sy-ry*sx
    if abs(determinant) < 1e-9:
        return None
    u = ((c[0]-a[0])*sy-(c[1]-a[1])*sx)/determinant
    v = ((c[0]-a[0])*ry-(c[1]-a[1])*rx)/determinant
    if -1e-7 <= u <= 1+1e-7 and -1e-7 <= v <= 1+1e-7:
        return u, v
    return None


def validate_design(design):
    """Topology, grades, folded bends and playable spawn/region reachability."""
    failures, roads = [], design['roads']
    report = dict(roads=len(roads), segments=0, junctions=0, connectedComponents=[],
                  maxGrade=0, minBendRadius=None, roadProfiles=[], failures=failures)
    road_ids = {road['id'] for road in roads}
    if len(road_ids) != len(roads):
        failures.append(dict(kind='duplicate-road-id'))
    neighbors = {road['id']: set() for road in roads}
    segment_bins = defaultdict(list)
    all_segments = []
    for road in roads:
        points, rid = road['points'], road['id']
        profile = dict(road=rid, maxGrade=0, minBendRadius=None, length=0)
        if len(points) < 2:
            failures.append(dict(kind='empty-road', road=rid))
            continue
        for index, (a, b) in enumerate(pairs(road)):
            length = math.dist(a[:2], b[:2])
            if length < .01:
                failures.append(dict(kind='zero-length-segment', road=rid, index=index))
                continue
            if not all(math.isfinite(v) for p in (a, b) for v in p):
                failures.append(dict(kind='nonfinite-road', road=rid, index=index))
                continue
            grade = abs(b[2]-a[2])/length
            profile['maxGrade'] = max(profile['maxGrade'], grade)
            profile['length'] += length
            # Exported points round height to millimetres. This tolerance only
            # admits that quantization, never a materially steeper road.
            if grade > GRADE_LIMIT[road['type']] + .001/length:
                failures.append(dict(kind='road-grade', road=rid, index=index, grade=grade,
                                     limit=GRADE_LIMIT[road['type']]))
            segment = (road, index, a, b)
            all_segments.append(segment)
            for ix in range(math.floor(min(a[0], b[0])/60), math.floor(max(a[0], b[0])/60)+1):
                for iy in range(math.floor(min(a[1], b[1])/60), math.floor(max(a[1], b[1])/60)+1):
                    segment_bins[ix, iy].append(segment)
        indices = range(len(points)) if road.get('closed') else range(1, len(points)-1)
        for index in indices:
            a, b, c = points[index-1], points[index], points[(index+1) % len(points)]
            cross = abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))
            if cross < 1e-7:
                continue
            radius = math.dist(a[:2], b[:2])*math.dist(b[:2], c[:2])*math.dist(a[:2], c[:2])/(2*cross)
            profile['minBendRadius'] = min(profile['minBendRadius'] or math.inf, radius)
            # If the inside radius is smaller than asphalt + gravel, a ribbon
            # folds through itself. Tight mountain hairpins can still be valid.
            if radius < road['width']/2 + 4:
                failures.append(dict(kind='folded-road-bend', road=rid, index=index,
                                     radius=radius, minimum=road['width']/2+4))
        report['maxGrade'] = max(report['maxGrade'], profile['maxGrade'])
        if profile['minBendRadius'] is not None:
            report['minBendRadius'] = min(report['minBendRadius'] or math.inf, profile['minBendRadius'])
        report['roadProfiles'].append(profile)
    report['segments'] = len(all_segments)

    checked, joins = set(), set()
    for local_segments in segment_bins.values():
        for i, (road, ai, a, b) in enumerate(local_segments):
            for other, ci, c, d in local_segments[i+1:]:
                if road['id'] == other['id']:
                    continue
                key = tuple(sorted(((road['id'], ai), (other['id'], ci))))
                if key in checked:
                    continue
                checked.add(key)
                ts = intersection(a, b, c, d)
                # Endpoints on collinear edges are also genuine junctions.
                if ts is None:
                    for t, p in ((0, a), (1, b)):
                        distance, u = distance_segment(*p[:2], c, d)
                        if distance <= JOIN_TOLERANCE:
                            ts = t, u
                            break
                if ts is None:
                    continue
                t, u = ts
                h1, h2 = a[2]+t*(b[2]-a[2]), c[2]+u*(d[2]-c[2])
                if abs(h1-h2) <= .35:
                    neighbors[road['id']].add(other['id'])
                    neighbors[other['id']].add(road['id'])
                    joins.add(tuple(sorted((road['id'], other['id']))))
                elif abs(h1-h2) < 5:
                    failures.append(dict(kind='junction-height-step', roads=[road['id'], other['id']],
                                         at=[a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])], step=abs(h1-h2)))
    report['junctions'] = len(joins)
    unseen = set(neighbors)
    while unseen:
        stack, component = [min(unseen)], set()
        while stack:
            rid = stack.pop()
            if rid in component:
                continue
            component.add(rid)
            stack.extend(neighbors[rid]-component)
        unseen -= component
        report['connectedComponents'].append(sorted(component))
    if len(report['connectedComponents']) != 1:
        failures.append(dict(kind='disconnected-network', components=report['connectedComponents']))

    spawns = [p for p in design['pois'] if p['kind'] == 'spawn']
    report['spawnRoadDistances'] = []
    for spawn in spawns:
        nearest = min((distance_segment(*spawn['at'], a, b)[0]-road['width']/2, road['id'])
                      for road, _, a, b in all_segments)
        report['spawnRoadDistances'].append(dict(spawn=spawn['id'], distance=nearest[0], road=nearest[1]))
        # A small pull-off on a road shoulder is a valid safe spawn.
        if nearest[0] > 12:
            failures.append(dict(kind='isolated-spawn', spawn=spawn['id'], roadDistance=nearest[0]))
    for district in design.get('districts', []):
        if not any(r['theme'] == district['theme'] for r in roads):
            failures.append(dict(kind='unserved-district', district=district['id']))
    return report


def validate_heightfield(world, design):
    """Sample rendered road polygons and shoulders, not the abstract grade solve."""
    failures = []
    report = dict(centerSamples=0, shoulderSamples=0, maxSurfaceGrade=0,
                  maxShoulderStep=0, maxShoulderCrossfall=0, spawns=[], failures=failures)
    for road in world.roads:
        points = road['points']
        for index, (a, b) in enumerate(pairs(road)):
            dx, dy = b[0]-a[0], b[1]-a[1]
            length = math.hypot(dx, dy)
            if length < .01:
                continue
            bridge = world.bridge_at(*a[:2]) or world.bridge_at(*b[:2])
            def height(t, offset=0):
                x, y = a[0]+t*dx-dy/length*offset, a[1]+t*dy+dx/length*offset
                ground = world.ground(x, y)
                deck = a[2]+t*(b[2]-a[2])
                return (max(ground, deck) if bridge else ground)+.045
            count = max(1, math.ceil(length/3))
            previous = height(0)
            for step in range(1, count+1):
                current = height(step/count)
                grade = abs(current-previous)/(length/count)
                report['centerSamples'] += 1
                report['maxSurfaceGrade'] = max(report['maxSurfaceGrade'], grade)
                if grade > GRADE_LIMIT[road['type']] + 1e-6:
                    failures.append(dict(kind='surface-grade', road=road['id'], index=index,
                                         fraction=step/count, grade=grade, limit=GRADE_LIMIT[road['type']]))
                previous = current
            if bridge or road['id'] == 'mine-link' and 970 < a[0] < 1110:
                continue
            # Every segment midpoint, every half metre across each open shoulder.
            cx, cy = (a[0]+b[0])/2, (a[1]+b[1])/2
            for side in [-1, 1]:
                previous = None
                for step in range(17):
                    offset = side*(road['width']/2-2+step*.5)
                    h = world.ground(cx-dy/length*offset, cy+dx/length*offset)
                    report['shoulderSamples'] += 1
                    if previous is not None:
                        rise = abs(h-previous)
                        report['maxShoulderStep'] = max(report['maxShoulderStep'], rise)
                        report['maxShoulderCrossfall'] = max(report['maxShoulderCrossfall'], rise/.5)
                        if rise > SHOULDER_STEP_LIMIT:
                            failures.append(dict(kind='terrain-shoulder-step', road=road['id'],
                                                 index=index, side=side, offset=offset, step=rise))
                    previous = h
    for spawn in (p for p in design['pois'] if p['kind'] == 'spawn'):
        x, y = spawn['at'][0], -spawn['at'][1]
        dx = (world.ground(x+2, y)-world.ground(x-2, y))/4
        dy = (world.ground(x, y+2)-world.ground(x, y-2))/4
        report['spawns'].append(dict(id=spawn['id'], groundSlope=math.hypot(dx, dy)))
    return report


def validate_props(world, props):
    failures, exceptions = [], []
    report = dict(checked=0, minRoadClearance=None, maxFoundationHeight=0,
                  exceptions=exceptions, failures=failures)
    for i, prop in enumerate(props):
        if prop.get('forceReason'):
            exceptions.append(dict(index=i, asset=prop['asset'], reason=prop['forceReason']))
            if prop['forceReason'] != 'water-landmark' or prop['asset'] != 'p_pirate_ship':
                failures.append(dict(kind='unrecognized-placement-exception', index=i, asset=prop['asset']))
            continue
        missing = [key for key in ['yaw', 'footprint', 'groundSamples'] if key not in prop]
        if missing:
            failures.append(dict(kind='missing-placement-metadata', index=i, asset=prop['asset'], missing=missing))
            continue
        x, y, fp = prop['x'], prop['y'], prop['footprint']
        nearest = world.nearest(x, y)
        if nearest:
            clearance = nearest[0]-nearest[2]['width']/2-fp['radius']
            report['minRoadClearance'] = min(report['minRoadClearance'] or math.inf, clearance)
            if clearance < 2.95:
                failures.append(dict(kind='prop-road-clearance', index=i, asset=prop['asset'],
                                     road=nearest[2]['id'], clearance=clearance))
        samples = prop['groundSamples']
        heights = [s['height'] if isinstance(s, dict) else s[-1] if isinstance(s, list) else s for s in samples]
        angle = math.radians(prop['yaw'])
        ca, sa = math.cos(angle), math.sin(angle)
        # Recompute the exported sampling footprint against today's heightfield.
        # Comparing only recorded heights to recorded pads could certify stale
        # buildings after a terrain change, or two equally wrong metadata fields.
        w, d = fp['width'], fp['depth']
        locations = [(-w/2, -d/2), (w/2, -d/2), (w/2, d/2), (-w/2, d/2), (0, 0),
                     (-w/2, 0), (w/2, 0), (0, -d/2), (0, d/2)]
        actual = [world.ground(x+px*ca-py*sa, y+px*sa+py*ca) for px, py in locations]
        if len(heights) != len(actual) or any(abs(a-b) > .04 for a, b in zip(actual, heights)):
            failures.append(dict(kind='stale-placement-ground', index=i, asset=prop['asset'],
                                 recorded=heights, actual=actual))
        # Edge midpoints also catch a hill crest hidden between the four corners.
        support = actual
        top = prop.get('foundationTop')
        base = prop.get('foundationBase')
        if top is not None and base is not None:
            report['maxFoundationHeight'] = max(report['maxFoundationHeight'], top-base)
            # Placement adds 25 mm above the highest corner to avoid z-fighting;
            # the architectural pad itself may span at most 2 m of terrain.
            if top-base > 2.03:
                failures.append(dict(kind='tall-foundation', index=i, asset=prop['asset'], height=top-base))
            if abs(prop['z']-top) > .06:
                failures.append(dict(kind='prop-foundation-gap', index=i, asset=prop['asset'], gap=prop['z']-top))
            if base > min(support)+.06 or top < max(support)-.06:
                failures.append(dict(kind='unsupported-foundation', index=i, asset=prop['asset'],
                                     base=base, top=top, minGround=min(support), maxGround=max(support)))
        report['checked'] += 1
    return report


def validate_hydrology(world, extent_x=EXTENT_X, extent_y=EXTENT_Y,
                       coast=coast_distance, water=water_at, spacing=40):
    """A dry recovery/minimap classification must not hide deep seawater.

    The sea plane is global. A dry point far enough inland to exclude coarse
    coastline interpolation may therefore never sit below it. Elevated roads,
    bridges and reclaimed land inside a water region are legal and not rejected.
    """
    report = dict(drySamples=0, waterSamples=0, minimumDryHeight=None, failures=[])
    for x in range(-extent_x, extent_x+1, spacing):
        for y in range(-extent_y, extent_y+1, spacing):
            shore = coast(x, y)
            if shore < 0:
                continue
            if water(x, y) is not None:
                report['waterSamples'] += 1
                continue
            # A full terrain cell around the boundary can straddle the water
            # plane. Beyond it, a submerged 'dry' bank is an actual mismatch.
            if shore <= 20:
                continue
            height = world.ground(x, y)
            report['drySamples'] += 1
            report['minimumDryHeight'] = min(report['minimumDryHeight'] if report['minimumDryHeight'] is not None else math.inf, height)
            if height < -.15:
                report['failures'].append(dict(kind='submerged-dry-ground', x=x, y=y,
                                              ground=height, shoreDistance=shore))
    return report


def main():
    client = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--props', type=Path)
    parser.add_argument('--out', type=Path, default=client/'build/kartcity/terrain-verification.json')
    args = parser.parse_args()
    world = Continent()
    design = world.design()
    report = dict(designVersion=design['meta']['version'], topology=validate_design(design),
                  terrain=validate_heightfield(world, design), hydrology=validate_hydrology(world))
    if args.props:
        report['props'] = validate_props(world, json.loads(args.props.read_text()))
    failures = [failure for section in report.values() if isinstance(section, dict)
                for failure in section.get('failures', [])]
    report['failureCount'] = len(failures)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(dict(roads=report['topology']['roads'], components=len(report['topology']['connectedComponents']),
                         centerSamples=report['terrain']['centerSamples'], shoulderSamples=report['terrain']['shoulderSamples'],
                         maxSurfaceGrade=report['terrain']['maxSurfaceGrade'], failureCount=len(failures),
                         firstFailures=failures[:8]), ensure_ascii=False))
    raise SystemExit(1 if failures else 0)


if __name__ == '__main__':
    main()
