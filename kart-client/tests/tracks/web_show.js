// The web client's own race, for comparing: puts the kart before a warp, an event or a trap (as track-plan.ts of the reference does) and writes what goes on into a corner.
{
  const minus = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z }), long = v => Math.hypot(v.x, v.y, v.z);
  let box, begun = {};
  globalThis.__tick = host => {
    if (!box) { box = document.createElement("div"); box.style.cssText = "position:fixed;left:0;top:0;z-index:99999;font:14px monospace;color:#fff;background:#000;padding:2px 6px;pointer-events:none"; document.body.append(box); }
    const life = host.session.lifecycle, warp = host.warpNext, p = host.getPhysics().body.position, reset = host.session.speedResetState, now = host.presentationClockMs;
    box.textContent = `${life.startAtMs ? Math.round(performance.now()) : 0} race ${life.phase} warp ${warp.phase} ${warp.phase ? Math.round(now - warp.startMs) : "-"} reset ${reset?.phase ?? "-"} at ${p.x.toFixed(1)} ${p.y.toFixed(1)} ${p.z.toFixed(1)} fov ${host.camera.fov.toFixed(2)}`
      + ` cam ${host.camera.position.toArray().map(v => v.toFixed(2))} ${host.getPhysics().itemEffects ? [...host.getPhysics().itemEffects.effects.keys()] : ""}`;
  };
  globalThis.__put = (kind, index = 0, away = 14, speed = 26) => {
    const host = globalThis.__race, vehicle = host.getPhysics(), world = host.getTrack(), sections = world.sections, route = sections.flatMap((section, number) => section.frames.map(frame => ({ section: number, ...frame })));
    const nearest = p => route.reduce((best, one) => long(minus(one.position, p)) < long(minus(best.position, p)) ? one : best);
    const ground = (p, height = 4) => { const hit = world.rayQuery({ x: Math.fround(p.x), y: Math.fround(p.y + height), z: Math.fround(p.z) }, { x: 0, y: -40, z: 0 }, false); return hit ? { ...p, y: hit.point.y + 0.05 } : p; };
    let section, position, way;
    if (kind === "warp") {
      const gates = sections.map((one, number) => [one, number]).filter(([one]) => /warpnext/.test(JSON.stringify(one.surface)) && one.incoming.length), [target, number] = gates[index];
      section = target.incoming[0].section;
      const gate = sections[section].outgoing.find(edge => edge.section === number)?.gate, last = sections[section].frames.at(-1) ?? target.frames[0];
      const centre = gate ? gate.triangles.flat().reduce((sum, p) => ({ x: sum.x + p.x / 6, y: sum.y + p.y / 6, z: sum.z + p.z / 6 }), { x: 0, y: 0, z: 0 }) : target.frames[0].position;
      way = last.forward;
      position = ground({ x: centre.x - way.x * away, y: Math.max(last.position.y, centre.y - 3) - way.y * away, z: centre.z - way.z * away });
    } else {
      const field = host.session.hazardTraps?.field, at = kind === "event" ? world.data.eventRuntimes[index].animator.center : field.position(field.hazards[index].id), near = nearest(at);
      section = near.section; way = near.forward;
      const from = { x: at.x - way.x * away, y: at.y - way.y * away, z: at.z - way.z * away };
      position = away < 4 ? from : ground(from); way = minus(at, from);
    }
    const flat = Math.hypot(way.x, way.z), forward = { x: way.x / flat, y: 0, z: way.z / flat };
    world.warpRouteToSection(vehicle, section);
    vehicle.completeCheckpointPose({ position, forward, up: { x: 0, y: 1, z: 0 } }, true);
    vehicle.restoreResetInteraction();
    vehicle.body.linearVelocity = { x: forward.x * speed, y: 0, z: forward.z * speed };
    host.session.coordinator.synchronizePositionAnchor();
    return JSON.stringify({ section, position, forward, events: world.data.eventRuntimes?.length });
  };
}
