#pragma once
#if defined(HAVE_CONFIG_H)
#include "config/bitcoin-config.h"
#endif
#include <array>
#include <cstddef>
#include <cstring>
#if defined(HAVE_SYS_SELECT_H)
#include <sys/select.h>
#endif
// Preserve the upstream noexcept declaration without redeclaring the SDK
// prototype. Keep the original Darwin C library symbol and actual copy.
extern "C" void *m0_darwin_memcpy(void *, const void *, std::size_t) noexcept __asm__("_memcpy");
#define memcpy m0_darwin_memcpy
