// From kart-native: c++ -std=c++17 -ffp-contract=off tests/drift-input.cpp $(find src -name '*.cpp' ! -name server.cpp) -o build/drift-input
#include "../src/env.h"
#include <cassert>

namespace kart {
void traceRaceTick(void*, int, const void*) {}
}

using namespace kart;

static void quickPull(int first, int counter, int direction, DrivingInputMode mode) {
  KartEnv race;
  auto& input = race.acc;
  auto& runtime = race.v.runtime;
  runtime.contactWorking = true;
  const bool player = mode == DrivingInputMode::Player;
  auto key = [&](int action, bool down) {
    const InputEvent event{action, down};
    input.dispatch(&event, 1, race, mode);
  };

  key(first, true);
  key(DrivingAction::Drift, true);
  assert(runtime.activeDrift && race.v.state.driftDirection == direction);

  // Steering changes during decay, but the vehicle cannot start another impulse yet.
  runtime.triggerPhase = false;
  runtime.driftDecay = 0.2;
  key(counter, true);
  assert(input.leftHeld && input.rightHeld && input.snapshot().rawSteer == -direction);
  assert(race.v.state.driftDirection == (player ? -direction : direction));
  assert(!runtime.triggerPhase);

  // An OS repeat cannot steal the turn. AI v1 files explicitly use repeated presses.
  key(first, true);
  key(DrivingAction::Drift, true);
  assert(input.snapshot().rawSteer == (player ? -direction : direction));
  assert(input.driftPressCount == (player ? 1 : 2));
  key(counter, false);
  assert(!runtime.activeDrift && input.snapshot().rawSteer == direction);

  // A fresh press after decay, with the original direction and Shift still held.
  runtime.driftDecay = 0;
  key(counter, true);
  assert(runtime.triggerPhase == player && runtime.activeDrift == player);
  key(counter, false);
  key(DrivingAction::Drift, false);
  assert(!runtime.activeDrift && !input.snapshot().rawDriftHeld);
  key(DrivingAction::Drift, true);
  assert(runtime.activeDrift && race.v.state.driftDirection == direction);
}

static void withinTick(int turn, DrivingInputMode mode) {
  KartEnv race;
  auto& input = race.acc;
  auto& runtime = race.v.runtime;
  runtime.contactWorking = true;
  InputEvent tap[] = {{turn, true}, {DrivingAction::Drift, true}, {DrivingAction::Drift, false}, {turn, false}};
  input.dispatch(tap, 4, race, mode);
  assert(runtime.triggerPhase == (mode == DrivingInputMode::AiV1));
  assert(input.driftPressCount == 1 && input.driftReleaseMarker);
  assert(!runtime.activeDrift && !input.snapshot().rawDriftHeld && input.snapshot().rawSteer == 0);
  if (mode == DrivingInputMode::Player) {
    // A tap with steering left over at the sample still starts one impulse.
    input.dispatch(tap, 3, race, mode);
    assert(runtime.triggerPhase && input.snapshot().rawSteer != 0);
    assert(!runtime.activeDrift && !input.snapshot().rawDriftHeld);
  }
}

static void repeatedPull(int turn, int counter, DrivingInputMode mode) {
  KartEnv race;
  auto& input = race.acc;
  auto key = [&](int action, bool down) {
    const InputEvent event{action, down};
    input.dispatch(&event, 1, race, mode);
  };
  key(DrivingAction::Forward, true);
  key(DrivingAction::Drift, true);
  for (int i = 0; i < 3; ++i) {
    key(turn, true);
    assert(!input.snapshot().repeatedCountersteer);
    key(counter, true);
    assert(input.snapshot().repeatedCountersteer == (i != 0 && mode == DrivingInputMode::Player));
    assert(input.snapshot().rawSteer == (counter == DrivingAction::SteerLeft ? 1 : -1));
    key(counter, false);
    assert(!input.snapshot().repeatedCountersteer);
    key(turn, false);
  }
  key(DrivingAction::Drift, false);
  key(DrivingAction::Drift, true);
  key(turn, true);
  key(counter, true);
  assert(!input.snapshot().repeatedCountersteer);
  input.cancel();
  assert(!input.snapshot().repeatedCountersteer);
}

int main() {
  for (auto mode : {DrivingInputMode::Player, DrivingInputMode::AiV1}) {
    quickPull(DrivingAction::SteerRight, DrivingAction::SteerLeft, -1, mode);
    quickPull(DrivingAction::SteerLeft, DrivingAction::SteerRight, 1, mode);
    repeatedPull(DrivingAction::SteerLeft, DrivingAction::SteerRight, mode);
    repeatedPull(DrivingAction::SteerRight, DrivingAction::SteerLeft, mode);
    withinTick(DrivingAction::SteerLeft, mode);
    withinTick(DrivingAction::SteerRight, mode);
  }
}
