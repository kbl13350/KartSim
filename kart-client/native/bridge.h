// What the Unity client is built against. It stays as it is for good: an installed client keeps it, while the physics
// behind it may be replaced by a newer one out of an update.
//
// Behind it stands the physics this library was built with (native code), or after kb_open one that was downloaded
// as WebAssembly, the same file for every system, run by wasm3. Both have the functions of kart_client.h (gateway.cpp).
#pragma once
#include <stdint.h>

#if defined(_WIN32)
#define KB_API extern "C" __declspec(dllexport)
#else
#define KB_API extern "C" __attribute__((visibility("default")))
#endif

/** One argument. A number as gateway.cpp has it; or a pointer into the caller's memory, with how many bytes lie there. */
struct KbCell {
  uint64_t value;
  int32_t bytes;   // of what a pointer points to
  int32_t way;     // 0: a number (also a race, which only the physics opens). 1: it is read, 2: it is written, 3: both
};

/** Takes this physics from now on; without one, the built-in. To be called while no race is open. 0: kb_error, the old one stays. */
KB_API int32_t kb_open(const uint8_t* wasm, int32_t size);
/** A function's number for kb_call; -1: this physics has none of that name with so many arguments. */
KB_API int32_t kb_find(const char* name, int32_t count);
/** 0: the physics broke off (kb_error). What it does wrong stays in its own memory. Calls from several threads wait for each other. */
KB_API int32_t kb_call(int32_t which, const KbCell* cells, int32_t count, uint64_t* answer);
/** Copies a text the physics answered with (UTF-8, always ended with 0). How many bytes it has, -1: there is none. */
KB_API int32_t kb_text(uint64_t address, char* out, int32_t capacity);
KB_API const char* kb_error();
