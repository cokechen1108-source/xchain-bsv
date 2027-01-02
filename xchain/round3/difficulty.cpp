// Offline only: never submit these headers or treat their hashes as PoW.
#include "arith_uint256.h"
#include "block_index.h"
#include "chainparams.h"
#include "config.h"
#include "pow.h"
#include "script/pq_signature.h"
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <vector>

class Simulation final : public GlobalConfig {
    const std::unique_ptr<CChainParams> chain{CreateChainParams(CBaseChainParams::XCHAIN_PQ)};
public:
    const CChainParams& GetChainParams() const override { return *chain; }
};

using Temp = CBlockIndex::TemporaryBlockIndex;

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    const uint64_t rate = std::stoull(argv[1]);
    if (rate == 0 || rate > UINT64_MAX / 120) return 2;
    const arith_uint256 work{rate * 120};
    // floor((2^256 - work) / work), as in upstream ComputeTarget.
    const auto bits = arith_uint256((-work) / work).GetCompact();
    CBlockHeader genesis;
    genesis.nVersion = 1;
    genesis.nBits = bits;
    genesis.nTime = 1798502400;
    Temp anchor(genesis);
    const auto target = arith_uint256().SetCompact(bits);
    std::cout << std::setprecision(15)
              << "rate " << rate << ' ' << std::hex << bits << std::dec << ' '
              << target.GetHex() << ' ' << GetBlockProof(*anchor.get()).GetHex() << ' '
              << arith_uint256().SetCompact(0x1d00ffff).getdouble()/target.getdouble() << '\n';
    // Other hashrates are calculator-only. The simulated chain uses its real parameters.
    if (rate != 234000000000000ULL) return 0;
    Simulation cfg;
    const auto& network = cfg.GetChainParams();
    const auto& cs = network.GetConsensus();
    if (network.GenesisBlock().nBits != bits || cs.nPowTargetSpacing != 120 ||
        cs.daaHeight != 147 || cs.fPowNoRetargeting || network.DefaultConsistencyChecks() ||
        network.TestBlockCandidateValidity()) return 3;
    std::cout << "flags " << network.DefaultConsistencyChecks() << ' '
              << network.TestBlockCandidateValidity() << ' ' << network.RequireStandard()
              << ' ' << cs.powLimit.GetHex() << ' ' << pq::maxBlockChecks(false)
              << ' ' << pq::maxBlockChecks(true) << ' ' << pq::maxTxChecks
              << ' ' << network.GenesisBlock().GetHash().GetHex() << '\n';
    for (const double multiple : {0.5, 1., 2., 10.}) {
        std::vector<std::unique_ptr<Temp>> history;
        history.push_back(std::make_unique<Temp>(genesis));
        double wall = 0;
        for (int h = 1; h <= 1200; ++h) {
            CBlockIndex& prev = *history.back()->get();
            CBlockHeader candidate;
            candidate.nVersion = 4;
            candidate.hashPrevBlock = prev.GetBlockHash();
            candidate.nTime = prev.GetBlockTime()+1;
            candidate.nBits = GetNextWorkRequired(&prev, &candidate, cfg);
            if (h <= 147 && candidate.nBits != bits) return 4;
            const auto value = arith_uint256().SetCompact(candidate.nBits);
            if (value == 0 || value > UintToArith256(cs.powLimit)) return 5;
            Temp reference(candidate);
            const double seconds = GetBlockProof(*reference.get()).getdouble() / (rate * multiple);
            wall += seconds;
            // A miner updates its timestamp to at least MTP+1. Compare it to the
            // synthetic observation clock, with no clock skew or random arrivals.
            const auto observed = int64_t(genesis.nTime) + int64_t(std::floor(wall));
            candidate.nTime = std::max<int64_t>(observed, prev.GetMedianTimePast()+1);
            const int64_t drift = int64_t(candidate.nTime) - observed;
            const auto spacing = candidate.nTime - prev.GetBlockTime();
            if (!std::isfinite(seconds) || spacing <= 0 || candidate.nTime <= prev.GetMedianTimePast()
                || drift > MAX_FUTURE_BLOCK_TIME ||
                candidate.nBits != GetNextWorkRequired(&prev, &candidate, cfg)) return 6;
            history.push_back(std::make_unique<Temp>(prev, candidate));
            std::cout << "block " << multiple << ' ' << h << ' ' << std::hex
                      << candidate.nBits << std::dec << ' ' << spacing << ' ' << seconds << ' '
                      << wall << ' ' << drift << ' ' << candidate.nTime << '\n';
        }
    }
}
