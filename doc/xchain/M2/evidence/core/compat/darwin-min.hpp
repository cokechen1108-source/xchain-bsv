#pragma once
#include <algorithm>
#include <limits>
// Darwin uses two distinct unsigned types with the same 64-bit range.
static_assert(std::numeric_limits<unsigned long>::digits == 64);
static_assert(std::numeric_limits<unsigned long long>::digits == 64);
constexpr unsigned long long min(unsigned long a, unsigned long long b) noexcept {
    return std::min<unsigned long long>(a, b);
}
constexpr unsigned long long min(unsigned long long a, unsigned long b) noexcept {
    return std::min<unsigned long long>(a, b);
}
