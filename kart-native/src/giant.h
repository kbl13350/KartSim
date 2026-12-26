// client/src/vehicle/giant-kart-effect.ts: the kart that grows with every hit in a giant race (巨人模式), one's own and the
// others'. Its stages, the squash under a full giant and the freeze after both belong to the physics; what the drawing
// shows of them is handed out as events.
#pragma once

#include "vehicle.h"

#include <vector>

namespace kart {

struct GiantPacket { int main = 0, extra = 0, status = 0; };
struct GiantVisual { enum Kind { Press, Reset, Scale, Stage } kind = Press; int cells = 0; double atMs = 0; };

/** Local and remote giant-kart stage, squash, and visual event state. */
class GiantKart {
 public:
  bool local = false;
  int main = 0, extra = 0;
  double stamp = 0;
  Vec3 mainScale = vec(1, 1, 1), cameraScale = vec(1, 1, 1), flatten = vec(1, 1, 1), publishedScale = vec(1, 1, 1);
  bool frozen = false, behind = false, drivingActive = false;
  std::vector<GiantPacket> packets;
  std::vector<GiantVisual> visuals;
  /** compensateGiantBooster of the kart, called when the last stage falls back to none. */
  Vehicle* compensated = nullptr;

  int cells() const { return main + extra; }
  bool flattened() const { return flatten.y != kPressed() && flatten.x != kPressed() && flatten.z == kPressed(); }
  double forceBonus() const { return behind ? main * 500 : 0; }

  void nativeFlattenMode(int mode) {
    if (mode == 0) {
      if (pressedAxis()) restoreRequested = true;
      return;
    }
    const double expanded = f32(1 + f32(0.2));
    flatten = vec(mode == 2 ? kPressed() : expanded, mode == 3 ? kPressed() : expanded, mode == 1 ? kPressed() : expanded);
  }
  void requestRestore() { restoreRequested = true; }

  void processWallCollision(double timestampMs, double collisionCode, bool suppressed) {
    const bool boosting = collisionCode == 1 || collisionCode == 2 || collisionCode == 3 || collisionCode == 7 ||
      collisionCode == 8 || collisionCode == 11;
    if (gate(timestampMs, boosting ? 1 : 0) && !suppressed) grow(timestampMs);
  }

  void processKartContact(GiantKart& other, double otherValue, double ownValue, double timestampMs, bool suppressed) {
    if (!gate(timestampMs, 0)) return;
    if (otherValue > ownValue && main == 4 && main > other.main) {
      stamp = js::toUint32(timestampMs);
      if (suppressed) return;
      other.pressVisual();
      visuals.push_back({ GiantVisual::Press, 0, timestampMs });
    } else if (ownValue > otherValue && other.main == 4 && other.main > main) {
      stamp = js::toUint32(timestampMs);
      if (suppressed) return;
      pressTimed();
      visuals.push_back({ GiantVisual::Press, 0, timestampMs });
      packets.push_back({ main, extra, 1 });
    } else if (!suppressed) {
      grow(timestampMs);
    }
  }

  /** generated/library.js n20: whether this state may follow the one the racer has. */
  bool follows(const GiantPacket& packet) const {
    if (packet.status == 1) return packet.main == main && packet.extra == extra;
    const int next = (cells() + 1) % 7;
    return packet.main == (next < 4 ? next : 4) && packet.extra == (next > 4 ? next - 4 : 0);
  }

  void receive(const GiantPacket& packet, double timestampMs) {
    if (local) return;
    if (packet.status == 1) { pressTimed(); return; }
    main = packet.main;
    extra = packet.extra;
    applyStage(timestampMs);
  }

  void updateVehicle(double nowMs) {
    const double now = js::toUint32(js::trunc(nowMs));
    if (restoreRequested) {
      if (!hasRestoreAnchor) { hasRestoreAnchor = true; restoreAnchor = now; }
      static const double times[7] = { 0, 100, 200, 300, 400, 500, 600 };
      static const double curve[7][3] = { { 0.9, 0.9, 1.4 }, { 1.4, 1, 0.6 }, { 0.7, 1, 1.3 }, { 1.1, 1, 0.9 },
        { 0.8, 1, 1.2 }, { 1.2, 1, 0.8 }, { 1.2, 1.2, 1.2 } };
      Vec3 nodes[7];
      for (int i = 0; i < 7; i++) nodes[i] = vec(f32(curve[i][0]), f32(curve[i][1]), f32(curve[i][2]));
      flatten = interpolate(nodes, times, 7, now < restoreAnchor ? 0 : now - restoreAnchor);
      if (flatten.x >= 1 && flatten.y >= 1 && flatten.z >= 1) {
        flatten = vec(1, 1, 1);
        restoreRequested = hasRestoreAnchor = false;
      }
    }
    if (sizePending) {
      if (sizeAnchor == 0) {
        sizeAnchor = now;
        sizeStart = cameraScale = mainScale;
        static const double curve[8][3] = { { 1, 1, 1 }, { 7, 7, 7 }, { 9, 7, 5 }, { 5, 7, 9 }, { 8, 7, 6 }, { 6, 7, 8 },
          { 7.5, 7, 6.5 }, { 7, 7, 7 } };
        for (int i = 0; i < 8; i++)
          sizeNodes[i] = vec(grown(sizeStart.x, curve[i][0]), grown(sizeStart.y, curve[i][1]), grown(sizeStart.z, curve[i][2]));
        sizeNodes[8] = vec(target, target, target);
      }
      const double elapsedUnsigned = js::toUint32(now - sizeAnchor), elapsed = now < sizeAnchor ? 0 : now - sizeAnchor;
      static const double times[9] = { 0, 400, 500, 600, 700, 800, 850, 900, 950 };
      mainScale = interpolate(sizeNodes, times, 9, elapsed);
      const Vec3 camera[2] = { sizeStart, vec(target, target, target) };
      static const double cameraTimes[2] = { 0, 600 };
      cameraScale = interpolate(camera, cameraTimes, 2, elapsed);
      if (elapsedUnsigned > 950) {
        mainScale = cameraScale = vec(target, target, target);
        sizePending = false;
        sizeAnchor = 0;
      }
    }
    publishedScale = vec(f32(flatten.x * mainScale.x), f32(flatten.z * mainScale.z), f32(flatten.y * mainScale.y));
    published = flatten;
    if (pressDuration > 0) {
      if (pressStart == 0) pressStart = now;
      if (js::toUint32(now - pressStart) > pressDuration) {
        if (pressedAxis()) restoreRequested = true;
        pressDuration = pressStart = 0;
        if (local) frozen = false;
      }
    }
  }
  /** The squash of the last updateVehicle. */
  Vec3 published = vec(1, 1, 1);

  void updateEffects(double timestampMs) {
    for (Burst& reset : resets) if (reset.latched && js::toUint32(timestampMs - reset.startMs) > 100) {
      frozen = false;
      reset.latched = false;
    }
    for (size_t i = resets.size(); i-- > 0;)
      if (js::toUint32(timestampMs - resets[i].startMs) >= 1000) resets.erase(resets.begin() + static_cast<std::ptrdiff_t>(i));
  }

  void clear() {
    Vehicle* const owner = compensated;
    const bool own = local;
    *this = GiantKart();
    compensated = owner;
    local = own;
  }

 private:
  struct Burst { double startMs; bool latched; };
  bool sizePending = false, restoreRequested = false, hasRestoreAnchor = false;
  double sizeAnchor = 0, target = 1, pressDuration = 0, pressStart = 0, restoreAnchor = 0;
  Vec3 sizeNodes[9], sizeStart = vec(1, 1, 1);
  std::vector<Burst> resets;

  static double kPressed() { return f32(0.2); }
  bool pressedAxis() const { return flatten.x == kPressed() || flatten.y == kPressed() || flatten.z == kPressed(); }

  bool gate(double timestampMs, int collisionKind) const {
    return local && drivingActive && !(main == 4 && collisionKind == 1) &&
      (stamp == 0 || js::toUint32(timestampMs - stamp) >= 800);
  }

  void grow(double timestampMs) {
    const int next = (cells() + 1) % 7;
    main = next < 4 ? next : 4;
    extra = next > 4 ? next - 4 : 0;
    stamp = js::toUint32(timestampMs);
    applyStage(timestampMs);
    packets.push_back({ main, extra, 0 });
    visuals.push_back({ GiantVisual::Stage, cells(), timestampMs });
  }

  void applyStage(double timestampMs) {
    if (extra != 0) return;
    if (main == 0) {
      resets.push_back({ static_cast<double>(js::toUint32(timestampMs)), local });
      if (local) { frozen = true; if (compensated) compensateVehicleGiantBooster(*compensated); }
      visuals.push_back({ GiantVisual::Reset, 0, timestampMs });
    } else {
      visuals.push_back({ GiantVisual::Scale, 0, timestampMs });
    }
    const double stages[5] = { 1, 1.5, f32(2.1), f32(2.8), f32(4.4) };
    target = stages[main];
    sizeAnchor = 0;
    sizePending = true;
  }

  void pressVisual() { flatten = vec(f32(1 + f32(0.2)), f32(1 + f32(0.2)), kPressed()); }
  void pressTimed() {
    pressVisual();
    pressDuration = 500;
    pressStart = 0;
    if (local) frozen = true;
  }

  double grown(double from, double weight) const {
    const double increment = f32(f32(target - from) / 7);
    return f32(from + increment * weight);
  }

  /** Interpolation preserves the release's float32 operations and endpoint copies. */
  static Vec3 interpolate(const Vec3* nodes, const double* times, int count, double elapsed) {
    int next = 0;
    while (next < count && !(times[next] > elapsed)) next++;
    if (next == count) return nodes[count - 1];
    if (next == 0) return nodes[0];
    const Vec3 &a = nodes[next - 1], &b = nodes[next];
    const double ratio = f32((elapsed - times[next - 1]) / (times[next] - times[next - 1])), remaining = f32(1 - ratio);
    return vec(f32(f32(a.x * remaining) + f32(b.x * ratio)), f32(f32(a.y * remaining) + f32(b.y * ratio)),
      f32(f32(a.z * remaining) + f32(b.z * ratio)));
  }
};

}  // namespace kart
