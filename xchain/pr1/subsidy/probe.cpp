// Link against the built node libraries. No node startup, disk chain or RPC.
#include "chainparams.h"
#include "chainparamsbase.h"
#include "consensus/params.h"
#include "validation.h"

#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>

static void probe(const std::string& name)
{
    const auto chain = CreateChainParams(name);
    const auto& params = chain->GetConsensus();
    const auto reward = [&](int32_t height) {
        return GetBlockSubsidy(height, params).GetSatoshis();
    };
    const int period = params.nSubsidyHalvingInterval;
    const int frequency = params.subsidyFrequency;
    if (period <= 0 || period > 2000000 || frequency <= 0 ||
        frequency > 5 || period % frequency != 0)
        throw std::runtime_error("Unsupported subsidy parameters");

    std::cout << "network " << chain->NetworkIDString() << ' '
              << params.hashGenesisBlock.ToString() << ' '
              << params.nPowTargetSpacing << ' ' << period << ' ' << frequency << ' '
              << chain->GenesisBlock().vtx.at(0)->GetValueOut().GetSatoshis() << ' '
              << reward(0) << ' ' << reward(1) << ' '
              << reward(64 * period - 1) << ' ' << reward(64 * period) << ' '
              << reward(std::numeric_limits<int32_t>::max()) << '\n';

    // Inspect the full reward path, including the first all-zero period.
    for (int i = 0; i <= 33; ++i)
    {
        const int start = i * period;
        const int end = start + period;
        int64_t total = 0;
        int lastPaid = -1;
        int nonRepeating = 0;
        for (int h = start; h < end; ++h)
        {
            const auto amount = reward(h);
            if (amount < 0 || amount > 5000000000LL)
                throw std::runtime_error("Invalid subsidy");
            total += amount;
            if (amount > 0)
                lastPaid = h;
            if (h >= start + frequency &&
                amount != reward(start + frequency + (h - start) % frequency))
                ++nonRepeating;
        }
        std::cout << "epoch " << i << ' ' << start << ' ' << end - 1 << ' '
                  << reward(end - 1) << ' ' << reward(end) << ' ' << total << ' '
                  << lastPaid << ' ' << nonRepeating;
        for (int j = 0; j < frequency; ++j)
            std::cout << ' ' << reward(start + j);
        for (int j = 0; j < frequency; ++j)
            std::cout << ' ' << reward(start + frequency + j);
        std::cout << '\n';
    }
}

int main()
{
    probe(CBaseChainParams::MAIN);
    probe(CBaseChainParams::XCHAIN_PQ);
    probe(CBaseChainParams::XCHAIN_LOAD);
    probe(CBaseChainParams::XCHAIN_FAST);
}
