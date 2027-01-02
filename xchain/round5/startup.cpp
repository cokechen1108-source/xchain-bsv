// Offline, disposable test main. Not in the node build or installation.
// The runner extracts the real startup statements and genesis helpers from
// this checkout, changing only the nBits literal in its private test copy.
#include "arith_uint256.h"
#include "chainparams.h"
#include "consensus/merkle.h"
#include "script/script_num.h"
#include "util.h"
#include "utilstrencodings.h"
#include "utiltime.h"
#include <iomanip>
#include <iostream>
#include <memory>
#include <sstream>
#include <stdexcept>

namespace fixture {
#include "genesis.inc"

struct ParamsForTest {
    const CBlock block{ClosedGenesis()};
    const CBlock& GenesisBlock() const { return block; }
};

// Supply the isolated genesis to the unedited bitcoind.cpp statements.
// There is no RPC server, listener, chain state, or data directory here.
static std::unique_ptr<ParamsForTest> CreateChainParams(const std::string& id) {
    if (id != CBaseChainParams::XCHAIN_PQ)
        throw std::logic_error("unexpected test selection");
    return std::make_unique<ParamsForTest>();
}

static void startup() {
    const bool fast = false;
#include "startup.inc"
}

static std::string hex32(uint32_t n) {
    std::ostringstream s;
    s << std::hex << std::setw(8) << std::setfill('0') << n;
    return s.str();
}

static void run() {
    constexpr uint32_t stamp = 1798502400;
    gArgs.ForceSetArg("-xchainpq", "1");
    auto block = ClosedGenesis();
    block.nTime = stamp;
    const auto target = arith_uint256().SetCompact(block.nBits);
    if (block.nBits != 0x207fffff) throw std::logic_error("test target only");
    std::string valid, invalid;
    for (uint32_t n = 0; n < 1024 && (valid.empty() || invalid.empty()); ++n) {
        block.nNonce = n;
        const auto hash = block.GetHash();
        auto& result = UintToArith256(hash) <= target ? valid : invalid;
        if (result.empty())
            result = hex32(stamp) + hex32(n) + std::string(16, '0') + hash.GetHex();
    }
    if (valid.empty() || invalid.empty()) throw std::logic_error("missing fixtures");
    const auto expected = valid.substr(32);
    std::cout << "fixture\t" << stamp << '\t' << valid << '\t' << invalid << '\n';
    const auto check = [](const char* label, const std::string& proof,
                          const std::string& pin, int64_t clock) {
        gArgs.ForceSetArg("-pqgenesis", proof);
        gArgs.ForceSetArg("-pqexpected", pin);
        SetMockTime(clock);
        if (GetTime() != clock) throw std::logic_error("test clock");
        std::string outcome = "accepted";
        try { startup(); }
        catch (const std::runtime_error& err) { outcome = err.what(); }
        std::cout << label << '\t' << clock << '\t' << outcome << '\n';
    };
    check("future", valid, expected, stamp-1);
    check("equal", valid, expected, stamp);
    check("past", valid, expected, stamp+300);
    // Keep the time invalid so a missing earlier check cannot silently pass.
    check("missing-proof", "", expected, stamp-1);
    check("malformed-proof", valid.substr(1), expected, stamp-1);
    check("wrong-hash", valid.substr(0,32)+invalid.substr(32), expected, stamp-1);
    check("insufficient-work", invalid, invalid.substr(32), stamp-1);
    check("missing-pin", valid, "", stamp-1);
    check("invalid-pin", valid, std::string(64, 'Z'), stamp-1);
    check("different-pin", valid, invalid.substr(32), stamp-1);
    SetMockTime(0);
}
} // namespace fixture

int main() {
    fixture::run();
}
