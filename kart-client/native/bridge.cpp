#include "bridge.h"

#include <cstring>
#include <exception>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "wasm3.h"

extern "C" int32_t kc_gate_find(const char* name, int32_t count);
extern "C" int32_t kc_gate_arity(int32_t which);
extern "C" void kc_gate_call(int32_t which, const uint64_t* cells, uint64_t* answer);

namespace {

static_assert(sizeof(KbCell) == 16, "KartBase.Cell layout");
constexpr uint32_t STACK = 1 << 20;            // wasm3's own; the physics' stack lies in its memory
constexpr int32_t MOST = 32;                   // arguments
constexpr uint64_t MEMORY = 1024ull << 20;     // the largest track needs far less

/** The physics has nothing to write to and nothing to read: what it prints is dropped. */
m3ApiRawFunction(written) {
  m3ApiReturnType(uint32_t)
  m3ApiGetArg(int32_t, file) m3ApiGetArgMem(const uint32_t*, parts) m3ApiGetArg(uint32_t, count) m3ApiGetArgMem(uint32_t*, size)
  (void)file;
  if (count > 1024) m3ApiReturn(28);
  m3ApiCheckMem(parts, count * 8) m3ApiCheckMem(size, 4)
  uint32_t all = 0;
  for (uint32_t i = 0; i < count; i++) all += parts[2 * i + 1];
  *size = all;
  m3ApiReturn(0);
}
m3ApiRawFunction(refused) { m3ApiReturnType(uint32_t) m3ApiReturn(8); }
m3ApiRawFunction(nothing) { m3ApiSuccess(); }

struct Loaded {
  std::vector<uint8_t> code;  // wasm3 reads it as long as it runs
  IM3Environment environment = nullptr;
  IM3Runtime runtime = nullptr;
  IM3Module module = nullptr;
  IM3Function find = nullptr, call = nullptr, take = nullptr, give = nullptr;
  uint32_t desk = 0, room = 0;  // a piece of its memory for the arguments
  ~Loaded() { if (runtime) m3_FreeRuntime(runtime); if (environment) m3_FreeEnvironment(environment); }

  uint8_t* memory(uint64_t at, uint64_t bytes) {
    size_t size = 0;
    uint8_t* start = m3_GetMemory(module, &size, 0);
    return start && at <= size && bytes <= size - at ? start + at : nullptr;
  }
  /** Room for the arguments; it stays for the next call. */
  M3Result need(uint64_t bytes) {
    if (bytes <= room) return m3Err_none;
    if (bytes > MEMORY) return "too much for the physics";
    if (desk) { const M3Result bad = m3_CallV(give, desk); desk = room = 0; if (bad) return bad; }
    const uint32_t wanted = static_cast<uint32_t>(bytes + bytes / 4 + 4096);
    if (const M3Result bad = m3_CallV(take, wanted)) return bad;
    if (const M3Result bad = m3_GetResultsV(take, &desk)) return bad;
    if (!desk || !memory(desk, wanted)) { desk = 0; return "no memory for the physics"; }
    room = wanted;
    return m3Err_none;
  }
};

std::mutex gate;
std::unique_ptr<Loaded> loaded;
thread_local std::string error;

// m3_CallV and m3_GetResultsV are variadic. Check the contract before passing any pointers.
bool matches(IM3Function fn, uint32_t args, uint32_t results) {
  if (m3_GetArgCount(fn) != args || m3_GetRetCount(fn) != results) return false;
  for (uint32_t i = 0; i < args; ++i) if (m3_GetArgType(fn, i) != c_m3Type_i32) return false;
  return !results || m3_GetRetType(fn, 0) == c_m3Type_i32;
}

M3Result prepare(Loaded& next) {
  if (!(next.environment = m3_NewEnvironment()) || !(next.runtime = m3_NewRuntime(next.environment, STACK, nullptr))) return "no memory";
  if (const M3Result bad = m3_SetResourceLimit(next.runtime, c_m3Limit_MemoryBytes, MEMORY)) return bad;
  IM3Module module = nullptr;
  if (const M3Result bad = m3_ParseModule(next.environment, &module, next.code.data(), static_cast<uint32_t>(next.code.size()))) return bad;
  // m3_LoadModule transfers ownership even on failure. ~Loaded releases it with the runtime.
  if (const M3Result bad = m3_LoadModule(next.runtime, module)) return bad;
  next.module = module;
  const struct { const char* name; const char* type; M3RawCall call; } links[] = {
    { "fd_write", "i(i*i*)", written }, { "fd_read", "i(iiii)", refused }, { "fd_close", "i(i)", refused }, { "fd_seek", "i(iIii)", refused },
    { "emscripten_notify_memory_growth", "v(i)", nothing } };
  for (const auto& link : links) {
    const M3Result bad = m3_LinkRawFunction(module, "*", link.name, link.type, link.call);
    if (bad && bad != m3Err_functionLookupFailed) return bad;
  }
  if (const M3Result bad = m3_CompileModule(module)) return bad;
  const struct { IM3Function* function; const char* name; } wanted[] = {
    { &next.find, "kc_gate_find" }, { &next.call, "kc_gate_call" }, { &next.take, "malloc" }, { &next.give, "free" } };
  for (const auto& one : wanted) if (const M3Result bad = m3_FindFunction(one.function, next.runtime, one.name)) return bad;
  IM3Function start = nullptr;
  if (const M3Result bad = m3_FindFunction(&start, next.runtime, "_initialize")) return bad;
  if (!matches(start, 0, 0) || !matches(next.find, 2, 1) || !matches(next.call, 3, 0) ||
      !matches(next.take, 1, 1) || !matches(next.give, 1, 0)) return "incompatible physics interface";
  return m3_CallV(start);
}

int32_t broken(M3Result what, IM3Runtime runtime) {
  error = what ? what : "";
  if (runtime) {
    M3ErrorInfo info{};
    m3_GetErrorInfo(runtime, &info);
    if (info.message && *info.message) (error += ": ") += info.message;
  }
  return 0;
}

constexpr uint64_t even(uint64_t bytes) { return (bytes + 15) & ~15ull; }

}  // namespace

KB_API int32_t kb_open(const uint8_t* wasm, int32_t size) try {
  const std::lock_guard<std::mutex> alone(gate);
  error.clear();
  if (!wasm && size == 0) { loaded.reset(); return 1; }
  if (!wasm || size < 8 || size > (32 << 20)) return broken("invalid physics module size", nullptr);
  std::unique_ptr<Loaded> next(new Loaded());
  next->code.assign(wasm, wasm + size);
  if (const M3Result bad = prepare(*next)) return broken(bad, next->runtime);
  loaded = std::move(next);
  return 1;
} catch (const std::exception& ex) { return broken(ex.what(), nullptr); }

KB_API int32_t kb_find(const char* name, int32_t count) {
  const std::lock_guard<std::mutex> alone(gate);
  if (!name || count < 0 || count > MOST) return -1;
  if (!loaded) return kc_gate_find(name, count);
  const size_t length = std::strlen(name) + 1;
  M3Result bad = loaded->need(length);
  int32_t which = -1;
  if (!bad) {
    uint8_t* const dest = loaded->memory(loaded->desk, length);
    if (!dest) { broken("invalid physics memory", nullptr); return -1; }
    std::memcpy(dest, name, length);
    if (!(bad = m3_CallV(loaded->find, loaded->desk, count))) bad = m3_GetResultsV(loaded->find, &which);
  }
  if (bad) { broken(bad, loaded->runtime); return -1; }
  return which;
}

KB_API int32_t kb_call(int32_t which, const KbCell* cells, int32_t count, uint64_t* answer) try {
  if (!answer || (!cells && count)) return broken("missing call data", nullptr);
  *answer = 0;
  if (which < 0 || count < 0 || count > MOST) return broken("no such call", nullptr);
  const std::lock_guard<std::mutex> alone(gate);
  for (int32_t i = 0; i < count; ++i) {
    const KbCell& arg = cells[i];
    if (arg.bytes < 0 || arg.way < 0 || arg.way > 3 || (arg.bytes && (!arg.way || !arg.value)))
      return broken("invalid physics argument", nullptr);
  }
  uint64_t numbers[MOST + 1]{};
  if (!loaded) {
    if (kc_gate_arity(which) != count) return broken("invalid physics function", nullptr);
    for (int32_t i = 0; i < count; i++) numbers[i] = cells[i].value;
    kc_gate_call(which, numbers, answer);
    return 1;
  }
  // On the desk: the cells, the answer's cell, then what the pointers point to.
  const uint64_t top = even(8ull * static_cast<uint64_t>(count + 1));
  uint64_t bytes = top;
  for (int32_t i = 0; i < count; i++) if (cells[i].way && cells[i].value) bytes += even(static_cast<uint64_t>(cells[i].bytes));
  if (const M3Result bad = loaded->need(bytes)) return broken(bad, loaded->runtime);
  uint8_t* desk = loaded->memory(loaded->desk, bytes);
  if (!desk) return broken("the physics' memory is gone", nullptr);
  uint64_t at = top;
  for (int32_t i = 0; i < count; i++) {
    const KbCell& cell = cells[i];
    numbers[i] = cell.value;
    if (!cell.way || !cell.value) continue;
    numbers[i] = loaded->desk + at;
    if (cell.way & 1) std::memcpy(desk + at, reinterpret_cast<const void*>(static_cast<uintptr_t>(cell.value)), static_cast<size_t>(cell.bytes));
    else std::memset(desk + at, 0, static_cast<size_t>(cell.bytes));
    at += even(static_cast<uint64_t>(cell.bytes));
  }
  numbers[count] = 0;
  std::memcpy(desk, numbers, 8 * static_cast<size_t>(count + 1));
  const uint32_t place = loaded->desk + 8 * static_cast<uint32_t>(count);
  if (const M3Result bad = m3_CallV(loaded->call, which, loaded->desk, place)) return broken(bad, loaded->runtime);
  desk = loaded->memory(loaded->desk, bytes);  // it may have grown and moved
  if (!desk) return broken("the physics' memory is gone", nullptr);
  std::memcpy(answer, desk + 8 * count, 8);
  at = top;
  for (int32_t i = 0; i < count; i++) {
    const KbCell& cell = cells[i];
    if (!cell.way || !cell.value) continue;
    if (cell.way & 2) std::memcpy(reinterpret_cast<void*>(static_cast<uintptr_t>(cell.value)), desk + at, static_cast<size_t>(cell.bytes));
    at += even(static_cast<uint64_t>(cell.bytes));
  }
  return 1;
} catch (const std::exception& ex) { return broken(ex.what(), nullptr); }

KB_API int32_t kb_text(uint64_t address, char* out, int32_t capacity) {
  if (capacity < 0 || (capacity > 0 && !out)) return -1;
  if (capacity > 0) *out = 0;
  if (!address) return -1;
  const std::lock_guard<std::mutex> alone(gate);
  const char* text;
  size_t most;
  if (loaded) {
    size_t size = 0;
    const uint8_t* start = m3_GetMemory(loaded->module, &size, 0);
    if (!start || address >= size) return -1;
    text = reinterpret_cast<const char*>(start + address);
    most = static_cast<size_t>(size - address);
  } else {
    text = reinterpret_cast<const char*>(static_cast<uintptr_t>(address));
    most = 1 << 20;
  }
  if (most > (1 << 20)) most = 1 << 20;
  const size_t length = strnlen(text, most);
  if (length == most) return -1;
  if (capacity > 0) {
    const size_t part = length < static_cast<size_t>(capacity) - 1 ? length : static_cast<size_t>(capacity) - 1;
    std::memcpy(out, text, part);
    out[part] = 0;
  }
  return static_cast<int32_t>(length);
}

KB_API const char* kb_error() { return error.c_str(); }
