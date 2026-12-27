// All of kart_client.h behind two functions: find one by its name, call it with every argument in a cell of 8 bytes.
// So a new version of the physics may have new functions without a new host (bridge.cpp), and the WebAssembly build,
// which the client can download, is called like the one it was built with.
//
// Cells: an integer as int64, a pointer as its address in this library's own memory, a float or double as its bits
// (a float in the low half). The answer is a cell, too.
#include "kart_client.h"

#include <cstring>
#include <type_traits>
#include <utility>

namespace {

template <typename T> T fromCell(uint64_t cell) {
  if constexpr (std::is_pointer_v<T>) return reinterpret_cast<T>(static_cast<uintptr_t>(cell));
  else if constexpr (std::is_floating_point_v<T>) { T value; std::memcpy(&value, &cell, sizeof value); return value; }
  else return static_cast<T>(cell);
}

template <typename T> uint64_t toCell(T value) {
  if constexpr (std::is_pointer_v<T>) return static_cast<uint64_t>(reinterpret_cast<uintptr_t>(value));
  else if constexpr (std::is_floating_point_v<T>) { uint64_t cell = 0; std::memcpy(&cell, &value, sizeof value); return cell; }
  else return static_cast<uint64_t>(static_cast<int64_t>(value));
}

template <auto Function> struct Gate;
template <typename Answer, typename... Arguments, Answer (*Function)(Arguments...)> struct Gate<Function> {
  static constexpr int32_t count = sizeof...(Arguments);
  template <size_t... At> static uint64_t with(const uint64_t* cells, std::index_sequence<At...>) {
    (void)cells;
    if constexpr (std::is_void_v<Answer>) { Function(fromCell<Arguments>(cells[At])...); return 0; }
    else return toCell(Function(fromCell<Arguments>(cells[At])...));
  }
  static uint64_t call(const uint64_t* cells) { return with(cells, std::index_sequence_for<Arguments...>()); }
};

struct Entry { const char* name; int32_t count; uint64_t (*call)(const uint64_t*); };
#define KC_GATE(name) { #name, Gate<&name>::count, Gate<&name>::call },
const Entry entries[] = {
#include "gateway_list.h"
};
constexpr int32_t known = static_cast<int32_t>(sizeof entries / sizeof entries[0]);

}  // namespace

/** The number of a function for kc_gate_call, -1 when this version has none of that name or it takes another count of arguments. */
KC_API int32_t kc_gate_find(const char* name, int32_t count) {
  for (int32_t i = 0; i < known; i++) if (std::strcmp(entries[i].name, name) == 0) return entries[i].count == count ? i : -1;
  return -1;
}

extern "C" int32_t kc_gate_arity(int32_t which) {
  return which >= 0 && which < known ? entries[which].count : -1;
}

KC_API void kc_gate_call(int32_t which, const uint64_t* cells, uint64_t* answer) {
  if (which >= 0 && which < known) *answer = entries[which].call(cells);
}
