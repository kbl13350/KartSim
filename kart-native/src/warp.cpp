// See warp.h.
#include "warp.h"

namespace kart {

static constexpr double FADE_MS = 375, FINISH_MS = 4000, BLINK_ENDS_MS = 500;

double WarpNext::ageMs(double nowMs) const { return js::toUint32(js::trunc(nowMs) - startMs); }

WarpActions WarpNext::enter(const RouteFrame& frame, double nowMs, const WarpModel* model) {
  WarpActions actions;
  if (phase != 0) return actions;
  startMs = js::toUint32(js::trunc(nowMs));
  destination = frame;
  hasDestination = true;
  config = model;
  if (config && config->inFairy) {
    phase = 6;
    cameraResetPending = true;
    actions.add(WarpAction::Teleport);
    actions.items[0].frame = frame;
    return actions;
  }
  phase = 1;
  actions.add(WarpAction::StartPresentation);
  return actions;
}

WarpActions WarpNext::tick(double nowMs) {
  if (!hasDestination) return WarpActions();
  const double elapsed = ageMs(nowMs);
  return phase == 6 ? tickFairy(elapsed) : tickStandard(elapsed);
}

/** One phase per tick at most, as in the original. */
WarpActions WarpNext::tickStandard(double elapsed) {
  WarpActions actions;
  if (phase == 1 && elapsed >= 500) {
    phase = 2;
    actions.add(WarpAction::FreezeCamera);
  } else if (phase == 2 && elapsed >= 2500) {
    phase = 3;
  } else if (phase == 3 && elapsed >= 3000) {
    phase = 4;
    actions.add(WarpAction::Teleport);
    actions.items[0].frame = destination;
    actions.items[0].clearMotion = true;
  } else if (phase == 4) {
    if (elapsed >= FINISH_MS && !finishNotified) {
      finishNotified = true;
      actions.add(WarpAction::FinishPresentation);
    }
    if (elapsed >= FINISH_MS + FADE_MS) {
      reset();
      actions.add(WarpAction::FinishLetterbox);
    }
  }
  return actions;
}

WarpActions WarpNext::tickFairy(double elapsed) {
  WarpActions actions;
  if (!config->outFairy) return actions;
  if (elapsed > config->outTime) {
    reset();
    return actions;
  }
  if (truthy(config->outFovAdjust)) fairyFovFactor = f32(f32(elapsed) / config->outFovBase);
  if (cameraResetPending) {
    cameraResetPending = false;
    actions.add(WarpAction::ResetDriveCamera);
  }
  return actions;
}

bool WarpNext::presentationVisible(double nowMs) const {
  if (phase != 1) return true;
  const double elapsed = ageMs(nowMs);
  return elapsed >= BLINK_ENDS_MS || js::mod(js::floor(elapsed / 100), 2) == 0;
}

double WarpNext::blackBarRatio(double nowMs) const {
  if (!blocksDriving()) return 0;
  const double elapsed = ageMs(nowMs);
  if (elapsed < FADE_MS) return elapsed / FADE_MS;
  if (elapsed < FINISH_MS) return 1;
  if (elapsed < FINISH_MS + FADE_MS) return 1 - (elapsed - FINISH_MS) / FADE_MS;
  return 0;
}

}  // namespace kart
