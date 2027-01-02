// Private, process-local fixture. Never linked into or installed with the node.
#include "script/pq_signature.h"
#include "chainparams.h"
#include "checkqueue.h"
#include "validation.h"
#include "protocol_era.h"
#include "script/interpreter.h"
#include "script/scriptcache.h"
#include "script/script_flags.h"
#include "streams.h"
#include "taskcancellation.h"
#include "utilstrencodings.h"
#include <iostream>

int main()
{
    std::string network, genesisHex, lockHex, txHex;
    if (!(std::cin >> network >> genesisHex >> lockHex >> txHex))
        return 2;
    const auto genesis = uint256S(genesisHex);
    const auto lockBytes = ParseHex(lockHex);
    const CScript lock(lockBytes.begin(), lockBytes.end());
    const auto bytes = ParseHex(txHex);
    CDataStream stream(bytes, SER_NETWORK, 0);
    const CTransaction tx(deserialize, stream);
    const auto era = ProtocolEra::PostChronicle;
    constexpr uint32_t flags = SCRIPT_GENESIS | SCRIPT_CHRONICLE |
        SCRIPT_UTXO_AFTER_GENESIS | SCRIPT_UTXO_AFTER_CHRONICLE | SCRIPT_ENABLE_SIGHASH_FORKID;
    const verify_script_params params{eval_script_params{1000, 128, 100000, 20}, 100000};
    auto source = task::CCancellationSource::Make();
    InitScriptExecutionCache();

    const auto run = [&](const char* label, const CTransaction& input, uint32_t checks,
                         ProtocolEra outputEra, const std::string& net, const uint256& hash,
                         Amount amount = Amount{100000}) {
        std::cerr << "PQ_CASE " << label << '\n';
        const auto result = pq::VerifyInput(source->GetToken(), params, checks, input, 0,
            lock, amount, PrecomputedTransactionData(input), hash, net, outputEra, true);
        std::cerr << "PQ_RESULT " << (!result ? "cancelled" :
            *result ? *result : "valid") << '\n';
    };
    run("first", tx, flags, era, network, genesis);
    run("repeat", tx, flags, era, network, genesis);
    run("flags", tx, flags | SCRIPT_VERIFY_MINIMALDATA, era, network, genesis);
    run("output-era", tx, flags, ProtocolEra::PostGenesis, network, genesis);
    run("network", tx, flags, era, network + "-other", genesis);
    run("genesis", tx, flags, era, network, uint256{});
    run("amount", tx, flags, era, network, genesis, Amount{100001});
    CMutableTransaction changed(tx);
    changed.vin.at(0).scriptSig[5] ^= 1;
    const CTransaction forged(changed);
    run("signature", forged, flags, era, network, genesis);
    run("retry-invalid", forged, flags, era, network, genesis);
    CMutableTransaction output(tx);
    output.vout.at(0).nValue += Amount{1};
    run("output", CTransaction(output), flags, era, network, genesis);
    source->Cancel();
    run("cancel-on-warm-entry", tx, flags, era, network, genesis);
    // Exercise both production dispatch contracts, including the queue's empty
    // optional on cancellation. This local master drains its own tiny batch.
    const auto chain = CreateChainParams(network);
    const auto dispatch = [&](const CTransaction& input, bool queued, bool cancelled) {
        const auto cancel = task::CCancellationSource::Make();
        std::vector<CScriptCheck> checks;
        checks.emplace_back(params, lock, Amount{100000}, input, 0, flags, true,
                            PrecomputedTransactionData(input), chain.get(), era);
        if (cancelled)
            cancel->Cancel();
        if (!queued)
        {
            const auto verdict = checks.front()(cancel->GetToken());
            return !verdict ? "cancelled" : *verdict ? "valid" : checks.front().PQRejectReason();
        }
        CCheckQueue<CScriptCheck> queue(1);
        queue.StartCheckingSession(cancel->GetToken());
        queue.Add(checks);
        const auto verdict = queue.Wait();
        if (!verdict)
            return "cancelled";
        if (*verdict)
            return "valid";
        std::vector<CScriptCheck> failures;
        queue.TakeFailedChecks(failures);
        return failures.at(0).PQRejectReason();
    };
    for (const bool queued : {false, true})
    {
        const auto test = [&](const char* name, const CTransaction& subject, bool cancelled) {
            std::cerr << "PQ_CASE " << (queued ? "queue-" : "serial-") << name << '\n';
            const char* verdict = dispatch(subject, queued, cancelled);
            std::cerr << "PQ_RESULT " << verdict << '\n';
        };
        test("valid", tx, false);
        test("failure", forged, false);
        test("cancelled", tx, true);
    }
}
