// The victim-side item effects of an item race: client/src/driving/item-effects.ts, ported one for one.
//
// The races of multi.h and solo.h own the effects. Vehicle::itemEffects is set in every multiplayer race and, in a solo
// race, on a track with traps; everywhere else the pointer stays null and nothing of this file runs. The rules of
// vehicle.h hold here as well.
#pragma once

#include "vehicle.h"

#include <vector>

namespace kart {

/** ITEM_EFFECT_KINDS, in its order. */
enum class ItemEffectKind { Spin, Trap, Launch, Reverse, Slow, Shrink, Barrier, Pull, Knockback, Hold };
constexpr int kItemEffectKinds = 10;
/** ITEM_REVERSE_MODES */
enum class ItemReverseMode { Steering, ForwardBack, All };
enum class ItemEffectDirection { Left, Right, Up, Down };
/** ItemEffectEndReason; None on a start event. */
enum class ItemEffectEndReason { None, Expired, Escaped, Cleared, Replaced, Cancelled, Arrived, TargetLost };

/** `source` of the effects without one (the TypeScript key ""). */
constexpr int kNoItemSource = -2147483647 - 1;

/** ItemEffectOptions; a number the caller leaves out is NaN. */
struct ItemEffectOptions {
  double elapsedMs = std::nan("");
  int direction = 0;  // -1 or 1; 0 = left out
  double turns = std::nan("");
  double escapeImmunityMs = std::nan("");
  bool quick = false;
  bool afterBoost = true;
  /** afterBoost: "extended" */
  bool extendedAfterBoost = false;
  double escapeMinimumMs = std::nan("");
  /** escapeMinimumMs: false */
  bool manualEscape = true;
  ItemReverseMode mode = ItemReverseMode::Steering;
  int source = kNoItemSource;
  double speed = std::nan("");
  double height = std::nan("");
  double airMs = std::nan("");
  double acceleration = std::nan("");
  double maximumSpeed = std::nan("");
};

struct ItemEffectEvent {
  ItemEffectKind kind;
  bool end;
  double atMs;
  ItemEffectEndReason reason;
};
struct ItemDirectionPress { ItemEffectDirection direction; double atMs; };
struct ItemEffectBasis { Vec3 right, forward, up; };

struct ActiveItemEffect {
  struct Source { int key; double endMs; ItemReverseMode mode; };
  ItemEffectKind kind = ItemEffectKind::Spin;
  double startMs = 0, endMs = 0, direction = 1, turns = 0, height = 0, airMs = 0, escapeImmunityMs = 0, escapeMinimumMs = 0;
  bool escaped = false, afterBoost = false, manualEscape = true;
  Vec3 anchor;
  ItemEffectBasis basis;
  double acceleration = 0, maximumSpeed = 0;
  bool hasSpeed = false;
  double speed = 0;
  std::vector<Source> sources;
};

class ItemEffects {
 public:
  explicit ItemEffects(Vehicle& vehicle) : vehicle(vehicle) {}

  double clockMs = 0, escapeShieldEndMs = 0, escapeBoostEndMs = 0;
  std::vector<ItemDirectionPress> directionPresses;
  bool hasPendingImpact = false, pendingImpactAudio = false;
  double pendingImpactStrength = 0;
  double appliedDriveScale = 1, appliedDragScale = 1;
  std::vector<ItemEffectEvent> events;
  bool crushResetRequested = false;
  /** What `ItemEffectOptions.target()` answers for a running pull; false = undefined. */
  bool hasPullTarget = false;
  Vec3 pullTarget;
  /** The running effects in the order they started (a JavaScript Map). */
  std::vector<ActiveItemEffect> effects;

  bool immune() const { return has(ItemEffectKind::Trap) || clockMs < escapeShieldEndMs; }
  double escapeShieldRemainingMs() const {
    return has(ItemEffectKind::Trap) ? 0 : js::max(0, escapeShieldEndMs - clockMs);
  }
  bool canUseItem() const { return !heldEffect(); }
  bool holdsBody() const { return heldEffect() != nullptr; }
  bool suppressesDrive() const { return has(ItemEffectKind::Spin) || has(ItemEffectKind::Knockback); }
  bool suppressesAutomaticReset() const { return suppressesDrive() || holdsBody(); }
  bool steeringInverted() const { return reverseActive(ItemReverseMode::Steering); }
  bool forwardBackSwapped() const { return reverseActive(ItemReverseMode::ForwardBack); }
  bool escapeBoostReady() const { return clockMs < escapeBoostEndMs && !heldEffect(); }
  double escapeBoostRemainingMs() const {
    return escapeBoostReady() ? js::max(0, escapeBoostEndMs - clockMs) : 0;
  }
  bool consumeEscapeBoost();
  void requestCrushReset() { crushResetRequested = true; }
  bool consumeCrushReset() { const bool requested = crushResetRequested; crushResetRequested = false; return requested; }
  const ItemEffectBasis* cameraBasis() const;
  double remainingMs(ItemEffectKind kind) const;
  bool has(ItemEffectKind kind) const { return (kinds_ >> static_cast<int>(kind)) & 1; }

  bool apply(ItemEffectKind kind, double durationMs, const ItemEffectOptions& options);
  bool end(ItemEffectKind kind, int source = kNoItemSource, bool hasSource = false);
  bool hasSource(ItemEffectKind kind, int source) const;
  bool escapePress();
  bool directionPress(ItemEffectDirection direction);
  /** A `useId` shortens only that hold; without one all of them. */
  bool escapeHold(double delayMs, int useId = kNoItemSource);
  void resumePullState();
  void clear();
  void resetState();
  void advanceWithoutPhysics(double elapsedMs) { if (elapsedMs > 0) advance(elapsedMs); }
  void beginSubstep(double seconds);
  void stepHeldSlice(double seconds);

 private:
  Vehicle& vehicle;
  unsigned kinds_ = 0;

  ActiveItemEffect* find(ItemEffectKind kind);
  const ActiveItemEffect* find(ItemEffectKind kind) const;
  const ActiveItemEffect* heldEffect() const;
  bool reverseActive(ItemReverseMode axis) const;
  ActiveItemEffect createEffect(ItemEffectKind kind, double startMs, double endMs, const ItemEffectOptions& options) const;
  void begin(const ActiveItemEffect& effect);
  void record(ItemEffectKind kind, bool end, ItemEffectEndReason reason);
  void interrupt();
  void replaceSliding();
  bool startHeld(ActiveItemEffect effect);
  bool startSpin(const ActiveItemEffect& effect);
  bool startKnockback(const ActiveItemEffect& effect);
  bool startPull(const ActiveItemEffect& effect);
  bool startTimed(const ActiveItemEffect& effect);
  void setPendingImpact(double strength, bool audio);
  void advance(double milliseconds);
  void finish(ItemEffectKind kind, ItemEffectEndReason reason);
  void refreshScales();
  void applyPendingImpact();
  void applySpin(const ActiveItemEffect& spin, double seconds);
  void applyKnockback(double seconds);
  void applyPull(const ActiveItemEffect& pull, double seconds);
  void setYawRate(double rate);
  void holdTrapped(const ActiveItemEffect& trap, double sliceMs);
  void holdLaunched(const ActiveItemEffect& launch);
  void placeOnAnchor(const ActiveItemEffect& effect);
};

// ---- item-mode.ts ----
enum class ItemBoosterKind { Item, Animal, Super };
int itemSlotCapacityFor(const Tuning& tuning);
double itemBoosterDurationMs(const Tuning& tuning, ItemBoosterKind kind);
/** Mirror the server's slot list; false (nothing changed) for a list the kart cannot hold. */
bool setVehicleItemSlots(Vehicle& vehicle, const int* slots, int count);
bool startVehicleItemBooster(Vehicle& vehicle, ItemBoosterKind kind, bool hasDuration, double durationMs);
bool cancelVehicleItemBooster(Vehicle& vehicle);

}  // namespace kart
