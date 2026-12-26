// client/src/driving/item-effects.ts (see item_effects.h), and driving/item-mode.ts at the end.
#include "item_effects.h"

#include <cmath>

namespace kart {

namespace {

// ITEM_EFFECT_TUNING
constexpr double kSpinTurns = 0, kSpinSpeedDecayPerSecond = 1.5;
constexpr double kTrapFloatHeight = 0, kTrapRiseMs = 400, kTrapBobHeight = 0, kTrapBobPeriodMs = 1200;
constexpr double kEscapePressMs = 120, kEscapeMinimumMs = 500, kEscapeImmunityMs = 2000, kQuickTrapMs = 500;
constexpr double kEscapeBoostWindowMs = 1000;
constexpr double kKnockbackRestitution = 0.5, kKnockbackMinimumSpeed = 8, kKnockbackMaximumSpeed = 25;
constexpr double kKnockbackSpeedDecayPerSecond = 2;
constexpr double kLaunchHeight = 0, kLaunchAirMs = 1000, kLaunchTurns = 0;
constexpr double kSlowDriveScale = 0.4, kSlowDragScale = 2, kShrinkDriveScale = 0.5, kShrinkPercent = 60;
constexpr double kPullMinimumSpeed = 30, kPullAcceleration = 30, kPullMaximumSpeed = 60, kPullArrivalDistance = 6;
constexpr double kPullTurnGain = 8, kPullTurnMaximumRate = 3;
constexpr double kLaunchImpactStrength = 40, kBarrierImpactStrength = 35, kSpinImpactStrength = 20;
constexpr double kKnockbackImpactStrength = 25;
constexpr double kMaximumDurationMs = 60000;
constexpr size_t kMaximumDirectionPresses = 32, kMaxPendingEvents = 64;
constexpr double kMagnetState = 16;
constexpr double kTau = 3.141592653589793 * 2;

void set(Vec3& target, double x, double y, double z) { target.x = f32(x); target.y = f32(y); target.z = f32(z); }

double smoothstep(double value) {
  const double t = js::min(1, js::max(0, value));
  return t * t * (3 - 2 * t);
}

/** Rotate `basis` about its own forward axis by `angle`. */
void rolledBasis(const ItemEffectBasis& basis, double angle, Vec3& right, Vec3& up) {
  const double cos = js::cos(angle);
  const double sin = js::sin(angle);
  const Vec3& r = basis.right;
  const Vec3& u = basis.up;
  right = vec(r.x * cos + u.x * sin, r.y * cos + u.y * sin, r.z * cos + u.z * sin);
  up = vec(u.x * cos - r.x * sin, u.y * cos - r.y * sin, u.z * cos - r.z * sin);
}

double finiteOr(double value, double fallback) { return js::isFinite(value) ? value : fallback; }

/** Physics slices are float32 seconds; timelines count whole microseconds. */
double sliceMilliseconds(double seconds) { return js::round(seconds * 1000000) / 1000; }

bool heldKind(ItemEffectKind kind) {
  return kind == ItemEffectKind::Trap || kind == ItemEffectKind::Launch || kind == ItemEffectKind::Barrier ||
    kind == ItemEffectKind::Hold;
}
bool timedKind(ItemEffectKind kind) {
  return kind == ItemEffectKind::Reverse || kind == ItemEffectKind::Slow || kind == ItemEffectKind::Shrink;
}

}  // namespace

ActiveItemEffect* ItemEffects::find(ItemEffectKind kind) {
  if (!has(kind)) return nullptr;
  for (ActiveItemEffect& effect : effects) if (effect.kind == kind) return &effect;
  return nullptr;
}
const ActiveItemEffect* ItemEffects::find(ItemEffectKind kind) const {
  return const_cast<ItemEffects*>(this)->find(kind);
}

bool ItemEffects::consumeEscapeBoost() {
  if (!escapeBoostReady() || vehicle.runtime.fullPhysicsBypass) return false;
  escapeBoostEndMs = 0;
  return true;
}

const ItemEffectBasis* ItemEffects::cameraBasis() const {
  if (const ActiveItemEffect* launch = find(ItemEffectKind::Launch)) return &launch->basis;
  const ActiveItemEffect* spin = find(ItemEffectKind::Spin);
  return spin ? &spin->basis : nullptr;
}

double ItemEffects::remainingMs(ItemEffectKind kind) const {
  const ActiveItemEffect* effect = find(kind);
  return effect ? js::max(0, effect->endMs - clockMs) : 0;
}

bool ItemEffects::apply(ItemEffectKind kind, double durationMs, const ItemEffectOptions& options) {
  if (!js::isFinite(durationMs) || durationMs <= 0) return false;
  double duration = js::min(js::trunc(durationMs), kMaximumDurationMs);
  if (kind == ItemEffectKind::Trap && options.quick) duration = js::min(duration, kQuickTrapMs);
  const double elapsed = js::max(0, js::trunc(finiteOr(options.elapsedMs, 0)));
  if (elapsed >= duration) return false;
  if (vehicle.runtime.fullPhysicsBypass) return false;
  if (kind != ItemEffectKind::Pull && immune()) return false;
  const double startMs = clockMs - elapsed;
  const ActiveItemEffect effect = createEffect(kind, startMs, startMs + duration, options);
  switch (kind) {
    case ItemEffectKind::Trap:
    case ItemEffectKind::Launch:
    case ItemEffectKind::Barrier:
    case ItemEffectKind::Hold:
      return startHeld(effect);
    case ItemEffectKind::Spin:
      return startSpin(effect);
    case ItemEffectKind::Knockback:
      return startKnockback(effect);
    case ItemEffectKind::Pull:
      return startPull(effect);
    default:
      return startTimed(effect);
  }
}

bool ItemEffects::end(ItemEffectKind kind, int source, bool hasSource) {
  ActiveItemEffect* effect = find(kind);
  if (!effect) return false;
  if (hasSource && timedKind(kind)) {
    std::vector<ActiveItemEffect::Source>& sources = effect->sources;
    size_t at = 0;
    while (at < sources.size() && sources[at].key != source) at++;
    if (at == sources.size() || sources[at].endMs <= clockMs) return false;
    sources.erase(sources.begin() + static_cast<long>(at));
    double latest = -INFINITY;
    for (const ActiveItemEffect::Source& item : sources) if (item.endMs > clockMs) latest = js::max(latest, item.endMs);
    if (latest != -INFINITY) {
      effect->endMs = latest;
      return true;
    }
  }
  finish(kind, ItemEffectEndReason::Cancelled);
  return true;
}

bool ItemEffects::hasSource(ItemEffectKind kind, int source) const {
  const ActiveItemEffect* effect = find(kind);
  if (!effect) return false;
  for (const ActiveItemEffect::Source& item : effect->sources) if (item.key == source) return item.endMs > clockMs;
  return false;
}

bool ItemEffects::escapePress() {
  ActiveItemEffect* trap = find(ItemEffectKind::Trap);
  if (!trap || !trap->manualEscape) return false;
  const double minimumEnd = trap->startMs + trap->escapeMinimumMs;
  if (trap->endMs <= minimumEnd) return false;
  trap->endMs = js::max(minimumEnd, trap->endMs - kEscapePressMs);
  trap->escaped = true;
  return true;
}

bool ItemEffects::directionPress(ItemEffectDirection direction) {
  if (!has(ItemEffectKind::Hold)) return false;
  directionPresses.push_back({ direction, clockMs });
  if (directionPresses.size() > kMaximumDirectionPresses) directionPresses.erase(directionPresses.begin());
  return true;
}

bool ItemEffects::escapeHold(double delayMs, int useId) {
  ActiveItemEffect* hold = find(ItemEffectKind::Hold);
  if (!hold) return false;
  const double delay = js::max(0, js::trunc(finiteOr(delayMs, 0)));
  const double end = clockMs + delay;
  if (useId != kNoItemSource) {
    ActiveItemEffect::Source* source = nullptr;
    for (ActiveItemEffect::Source& item : hold->sources) if (item.key == useId) source = &item;
    if (!source || source->endMs <= clockMs) return false;
    source->endMs = js::min(source->endMs, end);
    hold->endMs = source->endMs;
    for (const ActiveItemEffect::Source& other : hold->sources) hold->endMs = js::max(hold->endMs, other.endMs);
  } else {
    for (ActiveItemEffect::Source& source : hold->sources) source.endMs = js::min(source.endMs, end);
    hold->endMs = js::min(hold->endMs, end);
  }
  hold->escaped = hold->endMs <= end;
  if (hold->endMs <= clockMs) finish(ItemEffectKind::Hold, ItemEffectEndReason::Escaped);
  return true;
}

void ItemEffects::clear() {
  while (!effects.empty()) finish(effects.front().kind, ItemEffectEndReason::Cleared);
  escapeShieldEndMs = 0;
  escapeBoostEndMs = 0;
  directionPresses.clear();
  hasPendingImpact = false;
  crushResetRequested = false;
}

void ItemEffects::resetState() {
  for (const ActiveItemEffect& effect : effects) record(effect.kind, true, ItemEffectEndReason::Cleared);
  effects.clear();
  kinds_ = 0;
  escapeShieldEndMs = 0;
  escapeBoostEndMs = 0;
  directionPresses.clear();
  hasPendingImpact = false;
  crushResetRequested = false;
  appliedDriveScale = 1;
  appliedDragScale = 1;
}

void ItemEffects::beginSubstep(double seconds) {
  advance(sliceMilliseconds(seconds));
  applyPendingImpact();
  if (const ActiveItemEffect* spin = find(ItemEffectKind::Spin)) applySpin(*spin, seconds);
  if (has(ItemEffectKind::Knockback)) applyKnockback(seconds);
  if (const ActiveItemEffect* pull = find(ItemEffectKind::Pull)) {
    resumePullState();
    applyPull(*pull, seconds);
  }
}

void ItemEffects::stepHeldSlice(double seconds) {
  advanceStateTimerSeconds(vehicle, seconds);
  updateDriftWindows(vehicle, seconds);
  const double sliceMs = sliceMilliseconds(seconds);
  advance(sliceMs);
  applyPendingImpact();
  clearVector(vehicle.scratch.force);
  clearVector(vehicle.scratch.torque);
  clearVector(vehicle.runtime.stagedExternalForce);
  clearVector(vehicle.runtime.stagedExternalTorque);
  const ActiveItemEffect* held = heldEffect();
  if (!held) return;
  Runtime& runtime = vehicle.runtime;
  runtime.localForwardSpeed = 0;
  runtime.localRightSpeed = 0;
  if (held->kind == ItemEffectKind::Trap) holdTrapped(*held, sliceMs);
  else if (held->kind == ItemEffectKind::Launch) holdLaunched(*held);
  else placeOnAnchor(*held);
  const Vec3& velocity = vehicle.body.linearVelocity;
  runtime.bodySpeed = f32(js::hypot(velocity.x, velocity.y, velocity.z));
}

const ActiveItemEffect* ItemEffects::heldEffect() const {
  if (!kinds_) return nullptr;
  if (const ActiveItemEffect* effect = find(ItemEffectKind::Trap)) return effect;
  if (const ActiveItemEffect* effect = find(ItemEffectKind::Launch)) return effect;
  if (const ActiveItemEffect* effect = find(ItemEffectKind::Barrier)) return effect;
  return find(ItemEffectKind::Hold);
}

bool ItemEffects::reverseActive(ItemReverseMode axis) const {
  const ActiveItemEffect* reverse = find(ItemEffectKind::Reverse);
  if (!reverse) return false;
  for (const ActiveItemEffect::Source& source : reverse->sources)
    if ((source.mode == axis || source.mode == ItemReverseMode::All) && source.endMs > clockMs) return true;
  return false;
}

ActiveItemEffect ItemEffects::createEffect(ItemEffectKind kind, double startMs, double endMs,
  const ItemEffectOptions& options) const {
  const Body& body = vehicle.body;
  ActiveItemEffect effect;
  effect.kind = kind;
  effect.startMs = startMs;
  effect.endMs = endMs;
  effect.direction = options.direction == -1 ? -1
    : options.direction == 1 ? 1
      : kind == ItemEffectKind::Spin && vehicle.runtime.localRightSpeed < 0 ? -1 : 1;
  effect.turns = js::max(0, finiteOr(options.turns, kind == ItemEffectKind::Launch ? kLaunchTurns : kSpinTurns));
  effect.height = js::max(0, finiteOr(options.height, kLaunchHeight));
  effect.airMs = js::max(1, js::min(endMs - startMs, js::trunc(finiteOr(options.airMs, kLaunchAirMs))));
  effect.escapeImmunityMs = js::max(0, js::trunc(finiteOr(options.escapeImmunityMs,
    kind == ItemEffectKind::Hold ? 0 : kEscapeImmunityMs)));
  effect.escaped = false;
  effect.manualEscape = options.manualEscape;
  effect.escapeMinimumMs = js::max(0, finiteOr(options.escapeMinimumMs, kEscapeMinimumMs));
  effect.afterBoost = kind == ItemEffectKind::Trap && (options.extendedAfterBoost
    ? truthy(vehicle.tuning.useExtendedAfterBoosterMore) : options.afterBoost);
  effect.anchor = body.position;
  effect.basis.right = body.right;
  effect.basis.forward = body.forward;
  effect.basis.up = body.up;
  effect.acceleration = js::max(0, finiteOr(options.acceleration, kPullAcceleration));
  effect.maximumSpeed = js::max(0, finiteOr(options.maximumSpeed, kPullMaximumSpeed));
  effect.hasSpeed = js::isFinite(options.speed);
  if (effect.hasSpeed) effect.speed = js::max(0, options.speed);
  if (timedKind(kind) || kind == ItemEffectKind::Hold) effect.sources.push_back({ options.source, endMs, options.mode });
  return effect;
}

void ItemEffects::begin(const ActiveItemEffect& effect) {
  effects.push_back(effect);
  kinds_ |= 1u << static_cast<int>(effect.kind);
  record(effect.kind, false, ItemEffectEndReason::None);
}

void ItemEffects::record(ItemEffectKind kind, bool end, ItemEffectEndReason reason) {
  events.push_back({ kind, end, clockMs, reason });
  if (events.size() > kMaxPendingEvents) events.erase(events.begin());
}

void ItemEffects::interrupt() {
  hardCancelVehicleControls(vehicle);
  Runtime& runtime = vehicle.runtime;
  if (runtime.physicsState >= 1 && runtime.physicsState <= 11) {
    runtime.physicsState = 0;
    runtime.stateRemainingMs = 0;
    vehicle.state.boostTime = 0;
  }
  if (has(ItemEffectKind::Pull)) finish(ItemEffectKind::Pull, ItemEffectEndReason::Cancelled);
  escapeBoostEndMs = 0;
}

void ItemEffects::replaceSliding() {
  if (has(ItemEffectKind::Spin)) finish(ItemEffectKind::Spin, ItemEffectEndReason::Replaced);
  if (has(ItemEffectKind::Knockback)) finish(ItemEffectKind::Knockback, ItemEffectEndReason::Replaced);
}

void ItemEffects::setPendingImpact(double strength, bool audio) {
  hasPendingImpact = true;
  pendingImpactStrength = strength;
  pendingImpactAudio = audio;
}

bool ItemEffects::startHeld(ActiveItemEffect effect) {
  if (const ActiveItemEffect* current = heldEffect()) {
    ActiveItemEffect& previous = *find(current->kind);
    if (previous.kind == ItemEffectKind::Trap || effect.kind == ItemEffectKind::Barrier) return false;
    if (effect.kind == ItemEffectKind::Hold && previous.kind == ItemEffectKind::Launch) return false;
    if (effect.kind == ItemEffectKind::Hold && previous.kind == ItemEffectKind::Hold) {
      std::vector<ActiveItemEffect::Source>& sources = previous.sources;
      for (size_t i = 0; i < sources.size();) {
        if (sources[i].endMs <= clockMs) sources.erase(sources.begin() + static_cast<long>(i));
        else i++;
      }
      for (const ActiveItemEffect::Source& source : effect.sources) {
        ActiveItemEffect::Source* running = nullptr;
        for (ActiveItemEffect::Source& item : sources) if (item.key == source.key) running = &item;
        if (!running) sources.push_back(source);
        else if (running->endMs < source.endMs) *running = source;
      }
      previous.endMs = js::max(previous.endMs, effect.endMs);
      previous.escapeImmunityMs = js::max(previous.escapeImmunityMs, effect.escapeImmunityMs);
      previous.escaped = false;
      return true;
    }
    effect.anchor = previous.anchor;
    effect.basis = previous.basis;
    finish(previous.kind, ItemEffectEndReason::Replaced);
  }
  interrupt();
  replaceSliding();
  begin(effect);
  if (effect.kind == ItemEffectKind::Launch) setPendingImpact(kLaunchImpactStrength, false);
  else if (effect.kind == ItemEffectKind::Barrier) setPendingImpact(kBarrierImpactStrength, true);
  return true;
}

bool ItemEffects::startSpin(const ActiveItemEffect& effect) {
  if (heldEffect()) return false;
  interrupt();
  replaceSliding();
  begin(effect);
  setPendingImpact(kSpinImpactStrength, false);
  return true;
}

bool ItemEffects::startKnockback(const ActiveItemEffect& effect) {
  if (heldEffect()) return false;
  interrupt();
  replaceSliding();
  begin(effect);
  const Vec3& forward = vehicle.body.forward;
  Vec3& velocity = vehicle.body.linearVelocity;
  const double length = js::hypot(forward.x, forward.z);
  const double headingX = length > 1e-6 ? forward.x / length : 0;
  const double headingZ = length > 1e-6 ? forward.z / length : 1;
  const double forwardSpeed = velocity.x * headingX + velocity.z * headingZ;
  const double speed = effect.hasSpeed ? effect.speed : js::min(kKnockbackMaximumSpeed,
    js::max(kKnockbackMinimumSpeed, js::abs(forwardSpeed) * kKnockbackRestitution));
  velocity.x = f32(-headingX * speed);
  velocity.z = f32(-headingZ * speed);
  setYawRate(0);
  setPendingImpact(kKnockbackImpactStrength, false);
  return true;
}

bool ItemEffects::startPull(const ActiveItemEffect& effect) {
  if (!canUseItem()) return false;
  if (has(ItemEffectKind::Pull)) finish(ItemEffectKind::Pull, ItemEffectEndReason::Replaced);
  begin(effect);
  resumePullState();
  return true;
}

void ItemEffects::resumePullState() {
  Runtime& runtime = vehicle.runtime;
  if (runtime.physicsState != 0) return;
  const ActiveItemEffect* pull = find(ItemEffectKind::Pull);
  if (!pull) return;
  runtime.physicsState = kMagnetState;
  runtime.stateRemainingMs = js::max(1, js::ceil(pull->endMs - clockMs));
  vehicle.state.boostTime = 0;
}

bool ItemEffects::startTimed(const ActiveItemEffect& effect) {
  if (ActiveItemEffect* current = find(effect.kind)) {
    for (const ActiveItemEffect::Source& source : effect.sources) {
      ActiveItemEffect::Source* running = nullptr;
      for (ActiveItemEffect::Source& item : current->sources) if (item.key == source.key) running = &item;
      if (!running) current->sources.push_back(source);
      else if (running->endMs > clockMs) {
        running->endMs = js::max(running->endMs, source.endMs);
        running->mode = running->mode == source.mode ? source.mode : ItemReverseMode::All;
      } else *running = source;
    }
    current->endMs = js::max(current->endMs, effect.endMs);
    return true;
  }
  begin(effect);
  if (effect.kind == ItemEffectKind::Shrink) triggerVehicleEventScale(vehicle, kShrinkPercent);
  refreshScales();
  return true;
}

void ItemEffects::advance(double milliseconds) {
  clockMs += milliseconds;
  for (size_t i = 0; i < effects.size();) {
    if (clockMs >= effects[i].endMs)
      finish(effects[i].kind, effects[i].escaped ? ItemEffectEndReason::Escaped : ItemEffectEndReason::Expired);
    else i++;
  }
}

void ItemEffects::finish(ItemEffectKind kind, ItemEffectEndReason reason) {
  if (!has(kind)) return;
  size_t at = 0;
  while (effects[at].kind != kind) at++;
  const ActiveItemEffect effect = effects[at];
  effects.erase(effects.begin() + static_cast<long>(at));
  kinds_ &= ~(1u << static_cast<int>(kind));
  record(kind, true, reason);
  Body& body = vehicle.body;
  if (heldKind(kind) && reason != ItemEffectEndReason::Replaced) {
    clearVector(body.linearVelocity);
    clearVector(body.angularVelocity);
    if (kind != ItemEffectKind::Trap) placeOnAnchor(effect);
    const bool released = reason == ItemEffectEndReason::Expired || reason == ItemEffectEndReason::Escaped;
    if ((kind == ItemEffectKind::Trap || kind == ItemEffectKind::Hold) && released && effect.escapeImmunityMs > 0)
      escapeShieldEndMs = js::max(escapeShieldEndMs, effect.endMs + effect.escapeImmunityMs);
    if (kind == ItemEffectKind::Trap && released && effect.afterBoost &&
        (truthy(vehicle.tuning.useExtendedAfterBooster) || truthy(vehicle.tuning.useExtendedAfterBoosterMore)))
      escapeBoostEndMs = effect.endMs + kEscapeBoostWindowMs;
  }
  if (kind == ItemEffectKind::Hold) directionPresses.clear();
  if (kind == ItemEffectKind::Pull && vehicle.runtime.physicsState == kMagnetState) {
    vehicle.runtime.physicsState = 0;
    vehicle.runtime.stateRemainingMs = 0;
    vehicle.state.boostTime = 0;
  }
  if (kind == ItemEffectKind::Shrink) triggerVehicleEventScale(vehicle, 100);
  if (kind == ItemEffectKind::Slow || kind == ItemEffectKind::Shrink) refreshScales();
}

void ItemEffects::refreshScales() {
  const double drive = (has(ItemEffectKind::Slow) ? kSlowDriveScale : 1) *
    (has(ItemEffectKind::Shrink) ? kShrinkDriveScale : 1);
  const double drag = has(ItemEffectKind::Slow) ? kSlowDragScale : 1;
  if (drive == appliedDriveScale && drag == appliedDragScale) return;
  appliedDriveScale = drive;
  appliedDragScale = drag;
  // setRuntimeScales({ drive, drag })
  vehicle.runtime.driveScale = f32(drive);
  vehicle.runtime.dragScale = f32(drag);
}

void ItemEffects::applyPendingImpact() {
  if (!hasPendingImpact) return;
  hasPendingImpact = false;
  Runtime& runtime = vehicle.runtime;
  runtime.collisionMotionHit = true;
  runtime.collisionMotionStrength = js::max(runtime.collisionMotionStrength, pendingImpactStrength);
  if (pendingImpactAudio)
    runtime.collisionAudioStrength = js::max(runtime.collisionAudioStrength, pendingImpactStrength);
}

void ItemEffects::applySpin(const ActiveItemEffect& spin, double seconds) {
  Body& body = vehicle.body;
  const double durationMs = spin.endMs - spin.startMs;
  const double progress = js::min(1, js::max(0, (clockMs - spin.startMs) / durationMs));
  const double initialRate = (2 * kTau * spin.turns) / (durationMs / 1000);
  setYawRate(spin.direction * initialRate * (1 - progress));
  const double decay = js::exp(-kSpinSpeedDecayPerSecond * seconds);
  body.linearVelocity.x = f32(body.linearVelocity.x * decay);
  body.linearVelocity.z = f32(body.linearVelocity.z * decay);
}

void ItemEffects::applyKnockback(double seconds) {
  Vec3& velocity = vehicle.body.linearVelocity;
  const double decay = js::exp(-kKnockbackSpeedDecayPerSecond * seconds);
  velocity.x = f32(velocity.x * decay);
  velocity.z = f32(velocity.z * decay);
  setYawRate(0);
}

void ItemEffects::applyPull(const ActiveItemEffect& pull, double seconds) {
  const Vec3 target = pullTarget;
  if (!hasPullTarget || !js::isFinite(target.x) || !js::isFinite(target.y) || !js::isFinite(target.z)) {
    finish(ItemEffectKind::Pull, ItemEffectEndReason::TargetLost);
    return;
  }
  Body& body = vehicle.body;
  const double dx = target.x - body.position.x;
  const double dz = target.z - body.position.z;
  const double distance = js::hypot(dx, dz);
  if (distance <= kPullArrivalDistance) {
    finish(ItemEffectKind::Pull, ItemEffectEndReason::Arrived);
    return;
  }
  Vec3& velocity = body.linearVelocity;
  const double currentSpeed = js::hypot(velocity.x, velocity.z);
  const double speed = js::max(currentSpeed, js::min(pull.maximumSpeed,
    js::max(currentSpeed, kPullMinimumSpeed) + pull.acceleration * seconds));
  const double directionX = dx / distance;
  const double directionZ = dz / distance;
  velocity.x = f32(directionX * speed);
  velocity.z = f32(directionZ * speed);
  const Vec3& forward = body.forward;
  const double error = js::atan2(forward.z * directionX - forward.x * directionZ,
    forward.x * directionX + forward.z * directionZ);
  const double limit = kPullTurnMaximumRate;
  setYawRate(js::max(-limit, js::min(limit, error * kPullTurnGain)));
}

void ItemEffects::setYawRate(double rate) {
  const Vec3& up = vehicle.body.up;
  Vec3& angular = vehicle.body.angularVelocity;
  const double along = angular.x * up.x + angular.y * up.y + angular.z * up.z;
  angular.x = f32(angular.x + up.x * (rate - along));
  angular.y = f32(angular.y + up.y * (rate - along));
  angular.z = f32(angular.z + up.z * (rate - along));
}

void ItemEffects::holdTrapped(const ActiveItemEffect& trap, double sliceMs) {
  Body& body = vehicle.body;
  const auto height = [](double elapsed) {
    const double rise = smoothstep(elapsed / kTrapRiseMs);
    return kTrapFloatHeight * rise + kTrapBobHeight * rise * js::sin((kTau * elapsed) / kTrapBobPeriodMs);
  };
  const double elapsed = clockMs - trap.startMs;
  const double current = height(elapsed);
  placeOnAnchor(trap);
  body.position.y = f32(trap.anchor.y + current);
  body.linearVelocity.y = f32((current - height(elapsed - sliceMs)) / (sliceMs / 1000));
}

void ItemEffects::holdLaunched(const ActiveItemEffect& launch) {
  Body& body = vehicle.body;
  const double elapsed = clockMs - launch.startMs;
  placeOnAnchor(launch);
  if (elapsed >= launch.airMs) return;
  const double progress = elapsed / launch.airMs;
  const double airSeconds = launch.airMs / 1000;
  const double height = 4 * launch.height * progress * (1 - progress);
  const double rollRate = (launch.direction * kTau * launch.turns) / airSeconds;
  body.position.y = f32(launch.anchor.y + height);
  Vec3 right, up;
  rolledBasis(launch.basis, rollRate * (elapsed / 1000), right, up);
  set(body.right, right.x, right.y, right.z);
  set(body.up, up.x, up.y, up.z);
  body.linearVelocity.y = f32((4 * launch.height * (1 - 2 * progress)) / airSeconds);
  vehicle.scratch.force.y = f32(vehicle.tuning.mass * ((-8 * launch.height) / (airSeconds * airSeconds)));
  const Vec3& forward = launch.basis.forward;
  set(body.angularVelocity, forward.x * rollRate, forward.y * rollRate, forward.z * rollRate);
}

void ItemEffects::placeOnAnchor(const ActiveItemEffect& effect) {
  Body& body = vehicle.body;
  set(body.position, effect.anchor.x, effect.anchor.y, effect.anchor.z);
  set(body.right, effect.basis.right.x, effect.basis.right.y, effect.basis.right.z);
  set(body.forward, effect.basis.forward.x, effect.basis.forward.y, effect.basis.forward.z);
  set(body.up, effect.basis.up.x, effect.basis.up.y, effect.basis.up.z);
  clearVector(body.linearVelocity);
  clearVector(body.angularVelocity);
}

// ---------------------------------------------------------------- item-mode.ts

static constexpr double kItemBoosterIndex = 6, kEmptyItemSlot = -1, kMaxItemIndex = 4096, kItemBoosterState = 3;

int itemSlotCapacityFor(const Tuning& tuning) {
  const double capacity = js::trunc(tuning.itemSlotCapacity);
  return capacity >= 3 ? 3 : capacity == 1 ? 1 : 2;
}

double itemBoosterDurationMs(const Tuning& tuning, ItemBoosterKind kind) {
  const double value = kind == ItemBoosterKind::Animal ? (defined(tuning.animalBoosterTime) ? tuning.animalBoosterTime : 4000)
    : kind == ItemBoosterKind::Super ? (defined(tuning.superBoosterTime) ? tuning.superBoosterTime : 3500)
      : defined(tuning.itemBoosterTime) ? tuning.itemBoosterTime : tuning.normalBoosterTime;
  return js::isFinite(value) ? js::max(0, js::trunc(value)) : 0;
}

bool setVehicleItemSlots(Vehicle& vehicle, const int* slots, int count) {
  if (!vehicle.itemMode) return false;
  const int capacity = itemSlotCapacityFor(vehicle.tuning);
  if (count < 0 || count > capacity) return false;
  for (int i = 0; i < count; i++) if (slots[i] < kEmptyItemSlot || slots[i] > kMaxItemIndex) return false;
  Runtime& runtime = vehicle.runtime;
  runtime.speedSlotCount = capacity;
  double nitro = 0;
  for (int i = 0; i < capacity; i++) {
    runtime.speedSlots[i] = i < count ? slots[i] : kEmptyItemSlot;
    runtime.speedSlotDisabled[i] = false;
    if (runtime.speedSlots[i] == kItemBoosterIndex) nitro++;
  }
  vehicle.state.nitro = nitro;
  return true;
}

bool startVehicleItemBooster(Vehicle& vehicle, ItemBoosterKind kind, bool hasDuration, double durationMs) {
  if (!vehicle.itemMode) return false;
  Runtime& runtime = vehicle.runtime;
  if (runtime.raceMotionLocked || runtime.fullPhysicsBypass) return false;
  if (vehicle.itemEffects && !vehicle.itemEffects->canUseItem()) return false;
  const double duration = hasDuration
    ? (js::isFinite(durationMs) ? js::max(0, js::trunc(durationMs)) : 0)
    : itemBoosterDurationMs(vehicle.tuning, kind);
  if (duration == 0) return false;
  runtime.physicsState = kItemBoosterState;
  runtime.stateRemainingMs = duration;
  runtime.dualActiveSpeedLocked = false;
  vehicle.state.boostTime = duration * 0.001;
  runtime.resultBoosterCount = js::toUint32(runtime.resultBoosterCount + 1);
  return true;
}

bool cancelVehicleItemBooster(Vehicle& vehicle) {
  if (!vehicle.itemMode) return false;
  Runtime& runtime = vehicle.runtime;
  if (runtime.physicsState != kItemBoosterState) return false;
  runtime.physicsState = 0;
  runtime.stateRemainingMs = 0;
  vehicle.state.boostTime = 0;
  runtime.resultBoosterCount = js::toUint32(js::max(0, runtime.resultBoosterCount - 1));
  if (vehicle.itemEffects) vehicle.itemEffects->resumePullState();
  return true;
}

}  // namespace kart
