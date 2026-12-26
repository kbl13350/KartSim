// The water mines and springs some tracks carry on moving things, in a race without items: ports of the local kart's
// part of client/src/item/{item-hazards,hazard-traps}.ts. What a touch does to the kart is item_effects.h's.
#pragma once

#include "item_effects.h"
#include "track.h"

#include <vector>

namespace kart {

/** ItemHazardField: where the traps are and which of them the kart stands in. */
struct HazardTraps {
  struct Entry { Vec3 position; bool inside = false, triggered = false; double triggeredAt = 0; };
  const TrapField* field = nullptr;
  std::vector<Entry> entries;
  /** How often a trap caught the kart, and the last one that did (-1 none), since the race was made. */
  double hits = 0;
  int last = -1;

  /** A new start: the traps where the file has them, no memory of the kart. */
  void attach(const TrapField& traps);
  bool empty() const { return entries.empty(); }
  /** Slot 13 of the race's coordinator. */
  void meetKart(double nowMs, const Vec3& kart, bool canTrigger, ItemEffects& effects);
  /** After the scene was moved: the carrier's world matrix, column by column. */
  void follow(size_t index, const double* matrix);

 private:
  bool seen = false;
  Vec3 lastPosition;
  double lastAtMs = 0;

  void trigger(int index, ItemEffects& effects);
};

}  // namespace kart
