// Isolated, in-memory test of the production ML-DSA verifier and OpenSSL queue.
#include "script/pq_signature.h"
#include "protocol_era.h"
#include "script/interpreter.h"
#include "script/scriptcache.h"
#include "script/script_flags.h"
#include "streams.h"
#include "taskcancellation.h"
#include "utilstrencodings.h"
#include <openssl/err.h>
#include <atomic>
#include <iostream>
#include <thread>
#include <vector>

int main()
{
    std::string network, genesisHex;
    if (!(std::cin >> network >> genesisHex))
        return 2;
    const auto genesis = uint256S(genesisHex);
    std::vector<CScript> locks;
    std::vector<CTransaction> valid, invalid;
    for (int j = 0; j < 3; ++j) {
        std::string lockHex, rawHex;
        if (!(std::cin >> lockHex >> rawHex))
            return 3;
        const auto bytes = ParseHex(lockHex);
        locks.emplace_back(bytes.begin(), bytes.end());
        const auto raw = ParseHex(rawHex);
        CDataStream stream(raw, SER_NETWORK, 0);
        valid.emplace_back(deserialize, stream);
        CMutableTransaction other(valid.back());
        auto& unlock = other.vin.at(0).scriptSig;
        if (unlock.size() <= 5)
            return 3;
        unlock[5] ^= 1;
        invalid.emplace_back(other);
    }
    InitScriptExecutionCache();
    std::atomic<unsigned> passed{};
    std::vector<std::thread> workers;
    for (int slot = 0; slot < 4; ++slot) {
        workers.emplace_back([&,slot] {
            auto source = task::CCancellationSource::Make();
            constexpr uint32_t flags = SCRIPT_GENESIS | SCRIPT_CHRONICLE |
                SCRIPT_UTXO_AFTER_GENESIS | SCRIPT_UTXO_AFTER_CHRONICLE | SCRIPT_ENABLE_SIGHASH_FORKID;
            const verify_script_params params{eval_script_params{1000, 128, 100000, 20}, 100000};
            for (int round = 0; round < 12; ++round) {
                const size_t key = (round + slot) % locks.size();
                for (const bool good : {false, true}) {
                    const auto& tx = good ? valid[key] : invalid[key];
                    const PrecomputedTransactionData cache(tx);
                    // Seed the thread-local queue. The fixture never stores cache hits.
                    ERR_raise(ERR_LIB_USER, 1);
                    if (!ERR_peek_error())
                        return;
                    const auto verdict = pq::VerifyInput(source->GetToken(), params, flags, tx, 0,
                        locks[key], Amount{100000}, cache, genesis, network,
                        ProtocolEra::PostChronicle, false, nullptr);
                    if (!verdict || ERR_peek_error() ||
                        (good ? *verdict != nullptr :
                            !*verdict || std::string{*verdict} != "pq-signature"))
                        return;
                    ++passed;
                }
            }
        });
    }
    for (auto& t : workers)
        t.join();
    std::cout << passed << '\n';
    return passed == 96 ? 0 : 4;
}
