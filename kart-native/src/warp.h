// A track's warps: a port of client/src/vehicle/warp-next-controller.ts. The race carries the actions out
// (multi.cpp, LocalRace); the game draws bar, blinking and view from the phase and its age.
#pragma once

#include "track.h"

namespace kart {

struct WarpAction {
  enum Kind { StartPresentation, FreezeCamera, Teleport, FinishPresentation, FinishLetterbox, ResetDriveCamera } kind;
  /** Teleport only. */
  RouteFrame frame;
  bool clearMotion = false;
};
struct WarpActions {
  int count = 0;
  WarpAction items[2];
  void add(WarpAction::Kind kind) { items[count++].kind = kind; }
};

/** WarpNextController: one run of a warp, 1..4 through the black bars or 6 at once ("fairy"). */
struct WarpNext {
  int phase = 0;
  double startMs = 0;
  bool hasDestination = false;
  RouteFrame destination;
  /** The scene's, null on a track without <warp>. */
  const WarpModel* config = nullptr;
  double fairyFovFactor = 1;
  bool cameraResetPending = false, finishNotified = false;

  /** The tag warpnext:in:next. */
  WarpActions enter(const RouteFrame& frame, double nowMs, const WarpModel* model);
  WarpActions tick(double nowMs);
  void reset() { *this = WarpNext(); }

  double ageMs(double nowMs) const;
  bool blocksDriving() const { return phase >= 1 && phase <= 4; }
  /** false in the dark half of the blinking before the bars close. */
  bool presentationVisible(double nowMs) const;
  /** How far the black bars are closed, 0..1. */
  double blackBarRatio(double nowMs) const;

 private:
  WarpActions tickStandard(double elapsed);
  WarpActions tickFairy(double elapsed);
};

}  // namespace kart
