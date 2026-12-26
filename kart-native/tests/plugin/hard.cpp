// What must not end the client's process: damaged scene files, and calls of the plugin that do not fit the race.
// Every try runs in a child of its own, so one that crashes or hangs is counted and named and the others go on.
// Built and run by run.sh; it knows the plugin by kart_client.h only.
// HARD_TELL=1: with what the engine and the sanitizers write; HARD_MEGABYTES: for a build that needs more by itself.
//   hard damage <scene.kns> <first seed> <count>    a file with random damage: opened, and driven if it opens
//   hard calls <scene.kns> <first seed> <count>     a race with calls in random order, with any numbers
//   hard fixed <scene.kns>                          the damages and calls that once ended the process, and the results of a failed race
//   hard corner <tomb_F01.kns> <seed> <race>        over the corner where the web's route gives up (race 1: of several)
//   hard frame <factory_C03.kns>                    a race of one's own after one of several drives as a new one
#include "kart_client.h"

#include <cmath>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <random>
#include <string>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

static constexpr double NONE = std::numeric_limits<double>::quiet_NaN(), FAR = std::numeric_limits<double>::infinity();
using Bytes = std::vector<unsigned char>;

struct Chance {
  std::mt19937 engine;
  explicit Chance(uint32_t seed) : engine(seed) {}
  int below(int n) { return static_cast<int>(engine() % static_cast<uint32_t>(n)); }
  bool one(int in) { return below(in) == 0; }
  int32_t whole() {
    static const int32_t odd[] = { 0, 1, -1, 2, 3, 7, 16, 679, 100000, 50000000, -5, 2147483647, -2147483647 - 1, 2147483647 / 2 };
    return one(3) ? static_cast<int32_t>(engine()) : one(2) ? below(12) - 2 : odd[below(14)];
  }
  double real() {
    static const double odd[] = { 0, -0.0, 1, -1, 16, -16, 1e-300, 5e-324, 1e300, -1e300, 1e10, -1e10, NONE, FAR, -FAR, 0.5 };
    return one(3) ? (below(200001) - 100000) / 100.0 : odd[below(16)];
  }
};

static Bytes read(const char* path) {
  Bytes bytes;
  std::FILE* file = std::fopen(path, "rb");
  if (!file) { std::fprintf(stderr, "cannot open %s\n", path); std::exit(2); }
  unsigned char part[65536];
  for (size_t got; (got = std::fread(part, 1, sizeof part, file)) > 0;) bytes.insert(bytes.end(), part, part + got);
  std::fclose(file);
  return bytes;
}

static void write(const std::string& path, const Bytes& bytes) {
  std::FILE* file = std::fopen(path.c_str(), "wb");
  if (!file || std::fwrite(bytes.data(), 1, bytes.size(), file) != bytes.size()) { std::perror(path.c_str()); std::_Exit(2); }
  std::fclose(file);
}

static std::string scratch() { return std::string(std::getenv("TMPDIR") ? std::getenv("TMPDIR") : "/tmp") + "/hard-" + std::to_string(getpid()) + ".kns"; }

/** A child's answer for "the file opened", as good as 0. */
static constexpr int OPENED = 100;
static int opened = 0;

/** True when the child came to its end within the seconds and without taking more than half a gigabyte. */
template <typename Part> static bool lives(const std::string& name, int seconds, Part part) {
  std::fflush(stdout);
  const pid_t child = fork();
  if (child == 0) {
    alarm(static_cast<unsigned>(seconds));
    if (!std::getenv("HARD_TELL")) std::freopen("/dev/null", "w", stderr);
    const int answer = part();
    std::fflush(stdout);
    std::_Exit(answer);
  }
  int status = 0;
  rusage used;
  wait4(child, &status, 0, &used);
#ifdef __APPLE__
  const long megabytes = used.ru_maxrss / 1048576;
#else
  const long megabytes = used.ru_maxrss / 1024;
#endif
  const bool greedy = megabytes > (std::getenv("HARD_MEGABYTES") ? std::atol(std::getenv("HARD_MEGABYTES")) : 512);
  if (WIFEXITED(status) && !greedy) {
    if (WEXITSTATUS(status) == OPENED) opened++;
    if (WEXITSTATUS(status) == OPENED || WEXITSTATUS(status) == 0) return true;
  }
  if (WIFSIGNALED(status)) std::printf("%s: %s\n", name.c_str(), WTERMSIG(status) == SIGALRM ? "HANGS" : strsignal(WTERMSIG(status)));
  else if (greedy) std::printf("%s: takes %ld MB\n", name.c_str(), megabytes);
  else std::printf("%s: exit %d\n", name.c_str(), WEXITSTATUS(status));
  return false;
}

/** Everything the client reads after a tick. */
static void look(void* race, double now) {
  KcState state; kc_get_state(race, &state);
  KcTrackState track; kc_track_state(race, &track);
  KcSoundState sound; kc_sound_state(race, &sound);
  KcRaceState several; kc_race_state(race, now, &several);
  KcItemState items; kc_item_state(race, &items);
  KcNetwork network; kc_race_network(race, &network);
  double at[3]; kc_get_position64(race, at);
  kc_road_sound(race, sound.road);
  kc_race_distance64(race); kc_solo_team_gauge(race); kc_team_charge(race); kc_fault(race);
}

/** Some seconds of either race, with keys. */
static void drive(void* race, Chance& chance, int ticks) {
  uint32_t keys = KC_FORWARD;
  const auto steer = [&] { if (chance.one(12)) keys = static_cast<uint32_t>(chance.below(256)) | (chance.one(4) ? 0 : KC_FORWARD); return keys; };
  for (int i = 0; i < ticks; i++) { kc_step(race, steer()); if (chance.one(200)) kc_rescue(race); if (i % 16 == 0) look(race, 0); }
  KcRaceOptions options;
  std::memset(&options, 0, sizeof options);
  options.speed = 7; options.autoDualBoost = 1; options.items = chance.below(2); options.mode = chance.below(3);
  if (!kc_race_begin(race, &options)) return;
  double now = 50000;
  kc_race_schedule(race, now + 1000);
  KcPeer peer;
  std::memset(&peer, 0, sizeof peer);
  peer.slot = 1; peer.mass = 100; peer.halfWidth = 0.7f; peer.halfLength = 1; peer.scaleX = peer.scaleY = peer.collisionScale = 1;
  peer.rotation[0] = peer.rotation[4] = peer.rotation[8] = 1;
  for (int i = 0; i < ticks; i++) {
    now += 16;
    kc_race_keys(race, now, steer());
    KcNetwork own; kc_race_network(race, &own);
    std::memcpy(peer.position, &own, sizeof peer.position); peer.position[0] += 1;
    kc_race_peers(race, &peer, 1);
    kc_race_step(race, now);
    if (i % 16 == 0) look(race, now);
  }
}

static int openAndDrive(const std::string& path, Chance& chance, int ticks) {
  void* race = kc_create(path.c_str());
  if (!race) return kc_last_error()[0] ? 0 : 3;
  drive(race, chance, ticks);
  kc_start(race, nullptr, 0);
  drive(race, chance, ticks / 4);
  kc_destroy(race);
  return OPENED;
}

// ---- damage

static const char* const BLOCKS[] = { "META", "TUNE", "BODY", "MULT", "DESC", "TRIS", "CELL", "SECT", "OBST", "NODE", "MOVE", "EVNT", "TRAP", "LOOK", "FACO", "FACE", "MFRM", "VEHI", "ANIM", "WARP", "RAIL", "ENDS" };

/** Where the blocks begin, in the file's order; a wrong hit inside a block's numbers does no harm here. */
static std::vector<size_t> blocksOf(const Bytes& file) {
  std::vector<size_t> found;
  for (const char* name : BLOCKS) for (size_t at = 0; at + 4 <= file.size(); at++) if (std::memcmp(&file[at], name, 4) == 0) { found.push_back(at); break; }
  return found;
}

static Bytes damaged(const Bytes& good, const std::vector<size_t>& blocks, Chance& chance) {
  Bytes file = good;
  for (int left = 1 + chance.below(3); left > 0; left--) {
    // Mostly the head of a block, where the counts are, or what stands before the next one.
    const size_t block = blocks[static_cast<size_t>(chance.below(static_cast<int>(blocks.size())))];
    const size_t reach = chance.one(3) ? file.size() : chance.one(2) ? 40 : 3000;
    size_t at = block + static_cast<size_t>(chance.engine() % reach);
    if (at + 16 > file.size()) at = file.size() - 16 - static_cast<size_t>(chance.below(64));
    at &= ~static_cast<size_t>(1);
    const int kind = chance.below(12);
    if (kind < 5) { const int32_t value = chance.whole(); std::memcpy(&file[at], &value, 4); }
    else if (kind < 9) { const double value = chance.real(); std::memcpy(&file[at], &value, 8); }
    else if (kind == 9) file[at] = static_cast<unsigned char>(chance.engine());
    else if (kind == 10) {
      const size_t from = static_cast<size_t>(chance.engine()) % (file.size() - 16), length = std::min<size_t>(4 + static_cast<size_t>(chance.below(400)), file.size() - std::max(at, from));
      std::memmove(&file[at], &file[from], length);
    } else if (chance.one(2)) file.resize(at);
    else file.erase(file.begin() + static_cast<long>(at), file.begin() + static_cast<long>(std::min(file.size(), at + 2 + static_cast<size_t>(chance.below(40)))));
    if (file.size() < 64) break;
  }
  return file;
}

static int damage(const char* scene, uint32_t first, int count) {
  const Bytes good = read(scene);
  const std::vector<size_t> blocks = blocksOf(good);
  const std::string path = scratch();
  int dead = 0;
  for (uint32_t seed = first; seed < first + static_cast<uint32_t>(count); seed++) {
    Chance chance(seed);
    write(path, damaged(good, blocks, chance));
    const std::string name = std::string("damage ") + scene + " " + std::to_string(seed);
    if (!lives(name, 60, [&] { return openAndDrive(path, chance, 300); })) dead++;
  }
  std::remove(path.c_str());
  std::printf("%s: %d damaged files, %d open, %d end the process\n", scene, count, opened, dead);
  return dead ? 1 : 0;
}

// ---- calls

/** One call of any function, in whatever state the race is; the pointers are good, the numbers are not. */
static void anyCall(void* race, Chance& c, double& now, const Bytes& kart) {
  int32_t ints[64], more[64]; double reals[128]; float floats[64], others[9], third[9], fourth[9];
  for (int32_t& one : ints) one = c.whole();
  for (double& one : reals) one = c.real();
  for (float& one : floats) one = static_cast<float>(c.real());
  static double tunings[20 * 19 * 4];
  const int slot = c.one(3) ? c.whole() : c.below(8), few = c.below(6);
  switch (c.below(76)) {
    case 0: kc_reset(race); break;
    case 1: kc_set_scene_phase(race, c.whole()); break;
    case 2: kc_set_camera(race, floats); break;
    case 3: kc_set_auto_dual_boost(race, c.below(2)); break;
    case 4: kc_start(race, ints, few); break;
    case 5: kc_hold_forward_before_go(race); break;
    case 6: case 7: case 8: for (int i = c.below(200); i >= 0; i--) kc_step(race, KC_FORWARD | static_cast<uint32_t>(c.below(256))); break;
    case 9: kc_rescue(race); break;
    case 10: kc_lap_times(race, ints, few); kc_best_lap(race); break;
    case 11: kc_step_events(race, ints, few); break;
    case 12: for (double& one : tunings) one = c.one(400) ? c.real() : 1 + c.below(100) / 10.0; kc_formula_begin(race, c.one(3) ? c.whole() : c.below(20), tunings, reals, c.below(8) - 1); break;
    case 13: kc_formula_end(race); break;
    case 14: kc_formula_activate(race); break;
    case 15: { KcFormulaState state; KcFormulaNpc npcs[19]; kc_formula_state(race, &state, npcs, ints, more); break; }
    case 16: { KcMission mission = { c.below(2), c.below(4), floats[0], c.whole(), c.below(4), c.below(2) }; kc_mission(race, c.one(3) ? nullptr : &mission); break; }
    case 17: case 18: for (int i = c.below(100); i >= 0; i--) { kc_mission_begin(race, static_cast<uint32_t>(c.below(256))); kc_mission_run(race); kc_mission_end(race); } break;
    case 19: kc_mission_run(race); break;
    case 20: kc_mission_end(race); break;
    case 21: kc_mission_finish(race, c.below(2)); break;
    case 22: kc_mission_result(race); kc_first_section(race); break;
    case 23: kc_mission_reset(race); break;
    case 24: { KcEntered entered[4]; kc_mission_entered(race, entered, c.below(5)); break; }
    case 25: kc_mission_checkpoint(race, c.one(2) ? c.whole() : c.below(3) - 1); break;
    case 26: kc_section_surface(race, c.whole()); break;
    case 27: kc_rivals_clear(race); break;
    case 28: kc_rival_add(race, floats, few, 20 + c.below(20), 5 + c.below(9), 1 + c.below(3)); break;
    case 29: kc_rival_reset(race, slot); break;
    case 30: kc_rival_halt(race, slot); break;
    case 31: kc_rival_advance(race, slot, c.below(5000), c.below(20) / 10.0, c.below(100000)); break;
    case 32: { KcRival rival; kc_rival_state(race, slot, &rival); break; }
    case 33: kc_rival_ahead(race, slot, c.real(), reals); break;
    case 34: kc_set_start_slot(race, c.one(3) ? c.whole() : c.below(9)); break;
    case 35: kc_follow_begin(race, slot, floats); break;
    case 36: kc_follow_lap(race, slot); break;
    case 37: kc_follow(race, slot, floats); break;
    case 38: kc_road_sound(race, c.whole()); break;
    case 39: { KcKartParameters out; kc_kart_parameters(reinterpret_cast<const uint8_t*>(ints), c.below(257), &out); break; }
    case 40: case 41: case 42: {
      KcRaceOptions o; std::memset(&o, 0, sizeof o);
      o.slot = c.one(4) ? c.whole() : c.below(8); o.items = c.below(2); o.team = c.below(2); o.speed = c.one(4) ? c.whole() : c.below(8); o.adjustFramerate = c.below(2);
      o.itemBoosterFactor = c.one(4) ? floats[0] : 0; o.itemBoosterBonusMs = c.one(4) ? c.whole() : 0; o.autoDualBoost = c.below(2); o.mode = c.one(6) ? c.whole() : c.below(8);
      if (kc_race_begin(race, &o) && !c.one(4)) kc_race_schedule(race, now + c.below(3000));
      break; }
    case 43: { std::vector<double> frames; for (int i = c.below(9) * 6; i > 0; i--) frames.push_back(c.one(9) ? c.real() : c.below(100)); frames.push_back(0); kc_race_starts(race, frames.data(), static_cast<int32_t>(frames.size() / 6)); break; }
    case 44: kc_race_start_pose(race, slot, floats, others, third, fourth); break;
    case 45: kc_ray(race, floats, floats + 3, c.below(2), others, third); break;
    case 46: kc_route_ahead(race, floats[0], others, c.one(2) ? nullptr : third, c.one(2) ? nullptr : fourth); break;
    case 47: kc_race_schedule(race, c.one(3) ? c.real() : now + c.below(2000)); break;
    case 48: kc_race_end(race, c.real(), c.real(), c.below(2)); break;
    case 49: kc_race_keys(race, c.one(9) ? c.real() : now, static_cast<uint32_t>(c.below(256))); break;
    case 50: kc_race_key_events(race, c.one(9) ? c.real() : now, ints, few); break;
    case 51: kc_race_cancel_keys(race); break;
    case 52: { KcPeer peers[3]; for (KcPeer& peer : peers) { std::memcpy(static_cast<void*>(&peer), floats, sizeof peer); peer.slot = c.one(3) ? c.whole() : c.below(8); } kc_race_peers(race, peers, c.below(4)); break; }
    case 53: kc_race_scales(race, floats[0], floats[1], floats[2], floats[3]); break;
    case 54: kc_giant_receive(race, slot, c.below(12) - 1, c.whole(), c.below(12) - 1, c.one(4) ? c.real() : now); break;
    case 55: kc_giant_flatten(race, slot, c.below(4)); break;
    case 56: kc_giant_behind(race, c.below(2)); break;
    case 57: kc_giant_over(race); break;
    case 58: { KcGiantState state; kc_giant_state(race, slot, &state); break; }
    case 59: { KcGiantVisual visuals[4]; kc_giant_packets(race, ints, few); kc_giant_visuals(race, slot, visuals, c.below(5)); break; }
    case 60: kc_race_life(race, c.below(2), c.below(2), c.real(), slot); kc_race_fallen(race); break;
    case 61: kc_race_framerate(race, floats[0]); break;
    case 62: case 63: case 64: case 65: for (int i = c.below(200); i >= 0; i--) { now += c.one(40) ? c.below(300) : 16; kc_race_keys(race, now, KC_FORWARD | static_cast<uint32_t>(c.below(256))); kc_race_step(race, now); } break;
    case 66: kc_race_step(race, c.real()); break;
    case 67: kc_team_gauge(race, floats[0]); kc_team_charge(race); break;
    case 68: kc_city_map(race, c.real(), c.real(), c.real(), reals, c.below(5), ints, few); break;
    case 69: kc_city_teleport(race, reals); break;
    case 70: kc_city_pose(race, reals, c.below(2)); kc_city_lock(race, c.below(2)); kc_city_tank(race, c.below(2)); kc_city_release(race); break;
    case 71: { Bytes part = kart; if (!part.empty() && c.one(2)) part[static_cast<size_t>(c.below(static_cast<int>(part.size())))] ^= 1 << c.below(8);
      kc_city_kart(race, part.data(), c.one(4) ? c.below(static_cast<int>(part.size()) + 1) : static_cast<int32_t>(part.size())); break; }
    case 72: kc_city_ground(race, c.real(), c.real(), c.real(), reals); kc_city_foot(race, reals + 1, c.real(), c.real(), c.below(2), c.real(), reals); break;
    case 73: kc_item_slots(race, ints, few); break;
    case 74: {
      KcItemOptions o; kc_item_options(&o);
      if (c.one(2)) { o.elapsedMs = c.whole(); o.source = c.whole(); o.mode = c.whole(); o.quick = c.below(2); o.afterBoost = c.below(3); o.escapeImmunityMs = c.whole(); o.escapeMinimumMs = c.whole();
        o.direction = c.whole(); o.airMs = c.whole(); o.turns = floats[1]; o.height = floats[2]; o.speed = floats[3]; o.acceleration = floats[4]; o.maximumSpeed = floats[5]; }
      const int kind = c.one(9) ? c.whole() : c.below(16);
      kc_item_apply(race, kind, c.one(3) ? floats[0] : static_cast<float>(c.below(4000)), c.one(3) ? nullptr : &o);
      kc_item_pull_target(race, c.one(3) ? nullptr : floats + 6);
      if (c.one(3)) { kc_item_end(race, kind, c.below(3)); kc_item_has_source(race, kind, c.whole()); kc_item_running(race, kind, reals, reals + 1); kc_item_escape_hold(race, c.whole(), c.whole()); }
      break; }
    default: {
      KcItemEvent events[4]; KcItemPress presses[4];
      kc_item_booster(race, c.below(5) - 1, floats[0]); if (c.one(3)) kc_item_cancel_booster(race);
      kc_item_events(race, events, c.below(5)); kc_item_presses(race, presses, c.below(5));
    }
  }
  look(race, now);
}

/** The scene's part of a kart, as a kart pack holds it: from its first block to the track's. */
static Bytes kartOf(const Bytes& scene) {
  const auto find = [&](const char* name) { for (size_t at = 0; at + 4 <= scene.size(); at++) if (std::memcmp(&scene[at], name, 4) == 0) return static_cast<long>(at); return 0L; };
  return Bytes(scene.begin() + find("VEHI"), scene.begin() + find("DESC"));
}

static int calls(const char* scene, uint32_t first, int count) {
  const Bytes kart = kartOf(read(scene));
  int dead = 0;
  for (uint32_t seed = first; seed < first + static_cast<uint32_t>(count); seed++) {
    if (!lives(std::string("calls ") + scene + " " + std::to_string(seed), 120, [&] {
          void* race = kc_create(scene);
          if (!race) return 3;
          Chance chance(seed);
          double now = 50000;
          for (int i = 0; i < 400; i++) {
            anyCall(race, chance, now, kart);
          }
          kc_destroy(race);
          return 0;
        })) dead++;
  }
  std::printf("%s: %d races of 400 calls, %d end the process\n", scene, count, dead);
  return dead ? 1 : 0;
}

// ---- what ended it once

/** Where the numbers of one place stand, by a walk over the file as far as it needs. */
struct Places { size_t tick, triangles, cells, secondCell; };
static Places placesOf(const Bytes& file) {
  const auto whole = [&](size_t at) { int32_t value; std::memcpy(&value, &file[at], 4); return static_cast<size_t>(value); };
  const auto find = [&](const char* name, size_t at) { while (std::memcmp(&file[at], name, 4) != 0) at++; return at + 4; };
  Places at;
  const size_t meta = find("META", 0);
  at.tick = meta + 4 + 2 * whole(meta) + 8;
  at.triangles = find("TRIS", at.tick);
  at.cells = find("CELL", at.triangles + 4 + 172 * whole(at.triangles)) + 4;
  at.secondCell = at.cells + 28 + 4 * whole(at.cells + 24);
  return at;
}

static int fixed(const char* scene) {
  const Bytes good = read(scene);
  const Places at = placesOf(good);
  const std::string path = scratch();
  int dead = 0;
  const auto file = [&](const char* name, auto change, bool opens = false) {
    Bytes bytes = good;
    change(bytes);
    write(path, bytes);
    if (!lives(name, 10, [&] {
          void* race = kc_create(path.c_str());
          if (!race != !opens) return 4;
          if (!race && !kc_last_error()[0]) return 5;
          return 0;
        })) dead++;
  };
  const auto put = [](size_t place, auto value) { return [=](Bytes& bytes) { std::memcpy(&bytes[place], &value, sizeof value); }; };
  file("the scene as it is", [](Bytes&) {}, true);
  for (double ms : { 0.0, -0.0, NONE, FAR, -FAR, -1e300, -16.0, 1e300, 0.5, 16.5, 5e-324 }) file(("a tick of " + std::to_string(ms) + " ms").c_str(), put(at.tick, ms));
  file("50000000 triangles", put(at.triangles, 50000000));
  file("50000000 cells", put(at.cells - 4, 50000000));
  file("two cells at one place", [&](Bytes& bytes) { std::memcpy(&bytes[at.secondCell], &bytes[at.cells], 8); });
  file("cells too far apart to count", [&](Bytes& bytes) {
    const int32_t low = -2147483647 - 1, high = 2147483647;
    for (size_t half : { size_t(0), size_t(4) }) { std::memcpy(&bytes[at.cells + half], &low, 4); std::memcpy(&bytes[at.secondCell + half], &high, 4); }
  });
  for (size_t length : { size_t(0), size_t(3), good.size() / 2, good.size() - 1 }) file("a file cut off", [=](Bytes& bytes) { bytes.resize(length); });
  std::remove(path.c_str());

  KcRaceOptions options;
  std::memset(&options, 0, sizeof options);
  options.speed = 7; options.autoDualBoost = 1;
  const auto call = [&](const char* name, auto part, bool several = false) {
    if (!lives(name, 10, [&] {
          void* race = kc_create(scene);
          if (!race || (several && !kc_race_begin(race, &options))) return 3;
          const int answer = part(race);
          if (kc_fault(race)) return 6;
          kc_step(race, KC_FORWARD);
          KcState state; kc_get_state(race, &state);
          kc_destroy(race);
          return answer;
        })) dead++;
  };
  const float here[3] = { 0, 0, 0 };
  double pose[4] = { 1, 2, 3, 4 }, y;
  for (bool several : { false, true }) {
    call("a rival that is not there", [](void* race) { KcRival rival; double point[3]; kc_rival_state(race, 0, &rival); kc_rival_state(race, -1, &rival); kc_rival_reset(race, 3); kc_rival_halt(race, 3); kc_rival_advance(race, 3, 16, 1, 16); kc_rival_ahead(race, 0, 3, point); return rival.finishMs != 0 || point[1] != 0; }, several);
    call("a followed kart that is not there", [&](void* race) { return kc_follow(race, 0, here) != 0 || kc_follow_lap(race, 7) != 0; }, several);
    call("the city's functions elsewhere", [&](void* race) { kc_city_teleport(race, pose); kc_city_lock(race, 1); kc_city_tank(race, 1); kc_city_release(race); kc_city_map(race, 0, 0, 0, pose, 0, nullptr, 0); kc_city_pose(race, pose, 0); double foot[4] = { 0, 0, 0, 0 };
      return kc_city_foot(race, foot, 1, 0, 0, 0.02, &y) != 0 || kc_city_kart(race, reinterpret_cast<const uint8_t*>(here), 12) != 0 || !kc_last_error()[0] || pose[3] != 0; }, several);
    call("no drivers of 极速方程", [](void* race) { KcFormulaState state; KcFormulaNpc npcs[19]; int32_t ids[20], ms[20]; kc_formula_state(race, &state, npcs, ids, ms); return kc_formula_activate(race) != 0 || state.energy != 0 || ids[19] != 0; }, several);
    call("a checkpoint nobody entered", [](void* race) { kc_mission_checkpoint(race, 100000); kc_mission_checkpoint(race, 0); return 0; }, several);
  }
  for (int failed : { 0, 1 })
    call(failed ? "results of a race that failed" : "no results of a race that was cleared", [=](void* race) {
      KcMission mission = {}; mission.slotCapacity = 2;
      kc_mission(race, &mission); kc_reset(race);
      bool results = false;
      for (int i = 0; i < 300; i++) {
        if (i == 50) kc_mission_finish(race, failed);
        kc_step(race, KC_FORWARD);
        KcSoundState sound; kc_sound_state(race, &sound);
        results = results || (sound.events & KC_EVENT_RESULTS);
      }
      return results == !!failed ? 7 : 0;
    });
  std::printf("%s: %d of the known cases go wrong\n", scene, dead);
  return dead ? 1 : 0;
}

// ---- where the web itself stops

/** Again and again from the start line over the corner near (500.5, 154, -505.5), as a player could. */
static int corner(const char* scene, unsigned seed, bool several) {
  Chance chance(seed);
  void* race = kc_create(scene);
  if (!race) { std::printf("%s\n", kc_last_error()); return 2; }
  double now = 50000;
  KcRaceOptions options;
  std::memset(&options, 0, sizeof options);
  options.speed = 7; options.autoDualBoost = 1; options.mode = KC_MODE_FLAG;
  const auto begin = [&] {
    if (!several) { kc_start(race, nullptr, 0); return true; }
    double frames[48];
    for (int i = 0; i < 8; i++) { double* one = frames + 6 * i; one[0] = 501.14 + (i % 4) * 3; one[1] = 154; one[2] = -508.94 + (i / 4) * 8; one[3] = one[4] = 0; one[5] = -1; }
    kc_race_starts(race, frames, 8);
    if (!kc_race_begin(race, &options)) return false;
    kc_race_schedule(race, now + 7000);
    for (int i = 0; i < 438; i++) { now += 16; kc_race_keys(race, now, 0); kc_race_step(race, now); }
    return true;
  };
  if (!begin()) { std::printf("%s\n", kc_last_error()); return 3; }
  const double cx = 500.5, cz = -505.5, dx = -0.7071, dz = -0.7071;
  double wx = cx - dx * 13, wz = cz - dz * 12;
  int still = 0, back = 0;
  bool over = false;
  KcState state;
  for (int tick = 0; tick < 100000; tick++) {
    kc_get_state(race, &state);
    const double x = state.position[0], z = state.position[2];
    double tx = wx, tz = wz;
    const double along = (x - cx) * dx + (z - cz) * dz;
    if (!over) over = std::hypot(tx - x, tz - z) < 4;
    else if (along > 4 || along < -40) {
      over = false;
      const double side = chance.below(100) / 10.0 - 5;
      wx = cx - dx * (10 + chance.below(8)) - dz * side; wz = cz - dz * (10 + chance.below(8)) + dx * side;
    } else { tx = cx + dx * (along + 6); tz = cz + dz * (along + 6); }
    const double ex = tx - x, ez = tz - z, length = std::hypot(ex, ez) + 1e-9;
    double turn = (state.forward[0] * ez - state.forward[2] * ex) / length;
    if (state.forward[0] * ex + state.forward[2] * ez < 0) turn = turn > 0 ? 1 : -1;
    uint32_t keys = (state.speedKmh < 45 ? KC_FORWARD : 0) | (turn > 0.06 ? KC_RIGHT : turn < -0.06 ? KC_LEFT : 0);
    if (state.speedKmh < 4) still++; else still = 0;
    if (still > 25) { back = 50; still = 0; }
    if (back > 0) { back--; keys = KC_REVERSE | (chance.one(2) ? KC_LEFT : KC_RIGHT); if (back == 1) over = false; }
    if (several) { now += 16; kc_race_keys(race, now, keys); kc_race_step(race, now); } else kc_step(race, keys);
    const char* fault = kc_fault(race);
    if (!fault) continue;
    std::printf("seed %u: tick %d at %.3f %.3f %.3f: %s\n", seed, tick, x, static_cast<double>(state.position[1]), z, fault);
    // Nothing goes on, nothing crashes, and the next race runs.
    const std::string text = fault;
    KcState first, second;
    look(race, now); kc_get_state(race, &first);
    for (int i = 0; i < 100; i++) { kc_step(race, KC_FORWARD); kc_race_keys(race, now, KC_FORWARD); if (kc_race_step(race, now += 16)) return 4; }
    kc_get_state(race, &second);
    if (std::memcmp(&first, &second, sizeof first) != 0 || !kc_fault(race) || text != kc_fault(race)) return 5;
    if (!begin() || kc_fault(race)) return 6;
    kc_get_state(race, &first);
    for (int i = 0; i < 100; i++) if (several) { now += 16; kc_race_keys(race, now, KC_FORWARD); kc_race_step(race, now); } else kc_step(race, KC_FORWARD);
    kc_get_state(race, &second);
    const bool drives = std::hypot(first.position[0] - second.position[0], first.position[2] - second.position[2]) > 5;
    kc_destroy(race);
    return drives ? 0 : 7;
  }
  std::printf("seed %u: the web's end was not met\n", seed);
  return 1;
}

// ---- the route's frame

static int frame(const char* scene) {
  const auto ride = [](void* race) {
    Bytes seen;
    kc_reset(race);
    for (int i = 0; i < 1500; i++) {
      kc_step(race, KC_FORWARD | (i % 90 < 20 ? KC_LEFT : i % 90 > 60 ? KC_RIGHT : 0));
      if (i % 400 == 300) kc_rescue(race);
      KcState state; KcTrackState track; double at[3], distance = kc_race_distance64(race);
      kc_get_state(race, &state); kc_track_state(race, &track); kc_get_position64(race, at);
      for (const auto& [from, size] : { std::pair<const void*, size_t>{ &state, sizeof state }, { &track, sizeof track }, { at, sizeof at }, { &distance, sizeof distance } })
        seen.insert(seen.end(), static_cast<const unsigned char*>(from), static_cast<const unsigned char*>(from) + size);
    }
    return seen;
  };
  void* race = kc_create(scene); void* fresh = kc_create(scene);
  if (!race || !fresh) { std::printf("%s\n", kc_last_error()); return 2; }
  const Bytes right = ride(fresh);
  if (ride(race) != right) { std::printf("%s: a second race differs from the first\n", scene); return 3; }
  KcRaceOptions options;
  std::memset(&options, 0, sizeof options);
  options.speed = 7;
  // By a new start, and by a tick of the solo race in the middle of the other.
  for (int way = 0; way < 2; way++) {
    if (!kc_race_begin(race, &options)) return 4;
    double now = 50000;
    kc_race_schedule(race, now + 500);
    for (int i = 0; i < 200; i++) { now += 16; kc_race_keys(race, now, KC_FORWARD); kc_race_step(race, now); }
    if (way) kc_step(race, 0);
    if (ride(race) != right) { std::printf("%s: after a race of several the solo race differs (%d)\n", scene, way); return 5; }
  }
  // A tick of the solo race that drops the other one has to see its own route: along it from there on.
  kc_reset(fresh); kc_reset(race);
  if (!kc_race_begin(race, &options)) return 4;
  for (int i = 0; i < 12000; i++) {
    KcState a, b;
    kc_get_state(fresh, &a);
    float goal[3]; uint32_t keys = KC_FORWARD;
    if (kc_route_ahead(fresh, 6 + a.speedKmh * 0.1f, goal, nullptr, nullptr)) {
      const float x = goal[0] - a.position[0], z = goal[2] - a.position[2], turn = (a.forward[0] * z - a.forward[2] * x) / (std::hypot(x, z) + 1e-9f);
      keys = (a.speedKmh < 90 ? KC_FORWARD : 0) | (turn > 0.08f ? KC_RIGHT : turn < -0.08f ? KC_LEFT : 0);
    }
    kc_step(fresh, keys); kc_step(race, keys);
    kc_get_state(fresh, &a); kc_get_state(race, &b);
    double here = kc_race_distance64(fresh), there = kc_race_distance64(race);
    if (std::memcmp(&a, &b, sizeof a) != 0 || here != there) { std::printf("%s: tick %d, section %d: the solo race is on the other race's route\n", scene, i, a.section); return 6; }
  }
  std::printf("%s: the solo race has its own route again\n", scene);
  return 0;
}

int main(int count, char** given) {
  const std::string what = count > 2 ? given[1] : "";
  if ((what == "damage" || what == "calls") && count == 5) return (what == "damage" ? damage : calls)(given[2], static_cast<uint32_t>(std::strtoul(given[3], nullptr, 10)), std::atoi(given[4]));
  if (what == "fixed") return fixed(given[2]);
  if (what == "corner" && count == 5) return corner(given[2], static_cast<unsigned>(std::atoi(given[3])), given[4][0] == '1');
  if (what == "frame") return frame(given[2]);
  std::fprintf(stderr, "usage: hard damage|calls <scene> <first seed> <count> | hard fixed|frame <scene> | hard corner <scene> <seed> <0|1>\n");
  return 2;
}
