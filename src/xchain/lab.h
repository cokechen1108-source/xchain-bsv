// Offline, non-monetary boot network. Never use these constants for deployment.
#pragma once

#include <cstdint>

namespace xchain::lab {
inline constexpr char network[] = "xchain-lab-v1";
inline constexpr char timestamp[] = "xChain lab v1 | isolated test | no monetary value";
inline constexpr char merkle[] = "31daef6f8d3d29b4b970ebba4520be00c66b500e4741a880a9ce983c515b50ae";
inline constexpr char genesisHash[] = "7bf4dd28e06e44864bac1a60c4bda234ba6800d48852ff3dba3e2cbb2baef093";
inline constexpr int rpcPort = 39452;
inline constexpr int p2pPort = 39453; // Reserved. No listener in this build.
inline constexpr uint64_t blockBytes = 32'000'000;
inline constexpr uint32_t bits = 0x207fffff;
inline constexpr uint32_t time = 1798416000;
inline constexpr uint32_t nonce = 0;
inline constexpr int64_t spacingSeconds = 300;
void configure(int argc, const char* const argv[]);
} // namespace xchain::lab
