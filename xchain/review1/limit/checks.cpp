// Process-local test. Link with the same static libraries as bitcoind.
// No network calls, clock overrides, test hooks or tracing in production.
#include "policy/pq_peer_checks.h"
#include "script/pq_signature.h"
#include "protocol_era.h"
#include "script/interpreter.h"
#include "script/scriptcache.h"
#include "script/script_flags.h"
#include "streams.h"
#include "taskcancellation.h"
#include "utilstrencodings.h"
#include <atomic>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

static void require(bool ok, const char* label)
{
    if (!ok)
        throw std::runtime_error(label);
}

int main()
{
    std::string chain, genesisHex, lockHex, txHex;
    if (!(std::cin >> chain >> genesisHex >> lockHex >> txHex))
        return 2;
    const auto genesis = uint256S(genesisHex);
    const auto lockBytes = ParseHex(lockHex);
    const CScript lock(lockBytes.begin(), lockBytes.end());
    const auto raw = ParseHex(txHex);
    CDataStream stream(raw, SER_NETWORK, 0);
    const CTransaction tx(deserialize, stream);
    constexpr uint32_t flags = SCRIPT_GENESIS | SCRIPT_CHRONICLE |
        SCRIPT_UTXO_AFTER_GENESIS | SCRIPT_UTXO_AFTER_CHRONICLE | SCRIPT_ENABLE_SIGHASH_FORKID;
    const verify_script_params params{eval_script_params{1000, 128, 100000, 20}, 100000};
    auto source = task::CCancellationSource::Make();
    InitScriptExecutionCache();
    auto run = [&](const CTransaction& input, pq::PeerChecks* peer, size_t& successful) {
        successful = 0;
        const PrecomputedTransactionData cache(input);
        for (unsigned i = 0; i < input.vin.size(); ++i)
        {
            const auto result = pq::VerifyInput(source->GetToken(), params, flags, input, i,
                lock, Amount{100000}, cache, genesis, chain, ProtocolEra::PostChronicle, true, peer);
            require(result.has_value(), "unexpected cancellation");
            if (*result)
                return std::string{*result};
            ++successful;
        }
        return std::string{"ok"};
    };
    const auto cost = pq::SignatureCost(tx);
    require(tx.vin.size() == 8 && (cost == 8 || cost == 16), "fixture shape");
    pq::PeerBuckets buckets{1}; // no full refill for the first second
    const std::string first{"127.0.0.1"}, other{"127.0.0.2"};
    pq::PeerChecks peer{buckets, first}, second{buckets, other};
    // Retain exactly enough tokens to reach the final signature.
    for (size_t i = cost; i < pq::PeerBuckets::burst; ++i)
        require(peer.take(), "reserve");
    CMutableTransaction changed(tx);
    changed.vin.back().scriptSig[5] ^= 1; // last CHECKSIG, including under 2-of-2
    const CTransaction malformed(changed);
    size_t passed{};
    require(run(malformed, &peer, passed) == "pq-signature" && passed == 7, "final failure");
    require(!peer.limited && !buckets.take(first), "charge failed signature");
    require(run(tx, &peer, passed) == pq::PeerChecks::reason && peer.limited, "source limit");

    const auto start = std::chrono::steady_clock::now();
    require(run(tx, &second, passed) == "ok" && passed == 8, "independent source");
    const auto micros = std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now() - start).count();
    pq::PeerChecks retry{buckets, first};
    require(run(tx, &retry, passed) == "ok" && passed == 8 && !retry.limited, "warm hit");
    require(!buckets.take(first), "warm hit with zero balance");
    for (size_t i = cost; i < pq::PeerBuckets::burst; ++i)
        require(second.take(), "charged too many misses");
    require(!second.take(), "charged too few misses");
    require(run(malformed, &retry, passed) == pq::PeerChecks::reason && passed == 7,
            "cached prefix, bad suffix not cached");
    require(run(malformed, nullptr, passed) == "pq-signature" && passed == 7,
            "quota must not change validity");

    // One shared address, many concurrent validation workers.
    pq::PeerBuckets simultaneous{1};
    std::atomic<unsigned> used{};
    std::vector<std::thread> threads;
    for (int i = 0; i < 8; ++i)
        threads.emplace_back([&] {
            for (int j = 0; j < 100; ++j)
                if (simultaneous.take(first))
                    ++used;
        });
    for (auto& thread : threads)
        thread.join();
    require(used == pq::PeerBuckets::burst, "shared bucket");
    std::cout << cost << ' ' << micros << ' ' << used << '\n';
}
