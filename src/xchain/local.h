// xChain isolated experiment. No production addresses, peer discovery or real rewards.
#pragma once
#include <cstdint>

namespace xchain::local {
inline constexpr char network[] = "xchain-local-v2";
inline constexpr char timestamp[] = "xChain local v2 | isolated test | no monetary value";
inline constexpr char merkle[] = "c21a34abf29893423e395941c9ce8c32279b0805772d73cf209b523d3210065a";
inline constexpr char genesisHash[] = "552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976";
inline constexpr uint32_t time = 1767225600;
inline constexpr uint32_t bits = 0x207fffff;
inline constexpr uint32_t nonce = 0;
inline constexpr int rpcPort = 39462;
inline constexpr int p2pPort = 39463; // reserved only, peer traffic is disabled
inline constexpr int32_t window = 8;
inline constexpr int64_t spacingSeconds = 300;
inline constexpr int32_t growthHeight = 128;
inline constexpr uint64_t initialBytes = 32'000'000;
inline constexpr uint64_t expandedBytes = 33'000'000;
constexpr uint64_t capacity(int32_t height) {
    return height >= growthHeight ? expandedBytes : initialBytes;
}
} // namespace xchain::local
