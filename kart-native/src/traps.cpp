// See traps.h.
#include "traps.h"

namespace kart {

// ---------------------------------------------------------------- item/item-race-rules.ts (plain doubles)

/** ITEM_RACE_TUNING */
static constexpr double SWEEP_MAX_SPEED = 120, SWEEP_SLACK = 1;

static double distance64(const Vec3& a, const Vec3& b) { return js::hypot(a.x - b.x, a.y - b.y, a.z - b.z); }

static double segmentDistance(const Vec3& a, const Vec3& b, const Vec3& point) {
  const double dx = b.x - a.x, dy = b.y - a.y, dz = b.z - a.z;
  const double lengthSquared = dx * dx + dy * dy + dz * dz;
  const double t = lengthSquared > 0
    ? js::min(1, js::max(0, ((point.x - a.x) * dx + (point.y - a.y) * dy + (point.z - a.z) * dz) / lengthSquared)) : 0;
  return js::hypot(a.x + dx * t - point.x, a.y + dy * t - point.y, a.z + dz * t - point.z);
}

/** Whether the last position can have been driven from; not after a reset or warp. */
static bool sweeps(const Vec3& from, const Vec3& to, double elapsedMs) {
  return elapsedMs >= 0 && distance64(from, to) <= SWEEP_MAX_SPEED * elapsedMs / 1000 + SWEEP_SLACK;
}

static bool sweptThrough(const Vec3& from, const Vec3& to, const Vec3& point, double radius) {
  return distance64(from, point) > radius && segmentDistance(from, to, point) <= radius;
}

// ---------------------------------------------------------------- item/item-hazards.ts HazardField

void HazardTraps::attach(const TrapField& traps) {
  field = &traps;
  entries.assign(traps.traps.size(), Entry());
  for (size_t i = 0; i < entries.size(); i++) entries[i].position = traps.traps[i].position;
  seen = false;
}

void HazardTraps::meetKart(double nowMs, const Vec3& kart, bool canTrigger, ItemEffects& effects) {
  if (entries.empty()) return;
  const double now = js::toUint32(nowMs);
  const Vec3 from = lastPosition;
  const bool swept = seen && sweeps(from, kart, js::toUint32(now - lastAtMs));
  seen = true;
  lastPosition = kart;
  lastAtMs = now;
  const bool allowed = canTrigger && !effects.immune();
  for (size_t i = 0; i < entries.size(); i++) {
    Entry& entry = entries[i];
    const double radius = field->traps[i].radius;
    const double dx = f32(kart.x - entry.position.x);
    const double dy = f32(kart.y - entry.position.y);
    const double dz = f32(kart.z - entry.position.z);
    const double distance = f32(js::sqrt(f32(f32(f32(dx * dx) + f32(dy * dy)) + f32(dz * dz))));
    const bool inside = js::isFinite(distance) && distance <= radius;
    const bool entered = !entry.inside && (inside || (swept && sweptThrough(from, kart, entry.position, radius)));
    // It follows the kart also while nothing may trigger: a kart let go inside has to leave and come back.
    entry.inside = inside;
    if (!entered || !allowed) continue;
    if (entry.triggered && js::toUint32(now - entry.triggeredAt) < field->cooldownMs) continue;
    entry.triggered = true;
    entry.triggeredAt = now;
    trigger(static_cast<int>(i), effects);
  }
}

void HazardTraps::follow(size_t index, const double* matrix) {
  const double x = matrix[12], y = matrix[13], z = matrix[14];
  if (js::isFinite(x) && js::isFinite(y) && js::isFinite(z)) entries[index].position = vec(x, z, -y);
}

// ---------------------------------------------------------------- item/hazard-traps.ts HazardTraps.trigger

void HazardTraps::trigger(int index, ItemEffects& effects) {
  ItemEffectOptions options;
  bool applied;
  if (field->traps[index].kind == 1) {
    applied = field->knockbackMs > 0 && effects.apply(ItemEffectKind::Knockback, field->knockbackMs, options);
  } else {
    options.escapeImmunityMs = field->escapeImmunityMs;
    options.afterBoost = false;
    applied = effects.apply(ItemEffectKind::Trap, field->trapMs, options);
  }
  if (!applied) return;
  hits++;
  last = index;
}

}  // namespace kart
