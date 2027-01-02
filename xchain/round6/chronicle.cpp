// Isolated test binary, never built into or installed with the node.
#include "chainparams.h"
#include "configscriptpolicy.h"
#include "core_io.h"
#include "key.h"
#include "policy/policy.h"
#include "protocol_era.h"
#include "script/interpreter.h"
#include "script/pq_signature.h"
#include "script/script_flags.h"
#include "script/scriptcache.h"
#include "script/sighashtype.h"
#include "taskcancellation.h"
#include "verify_script_flags.h"
#include "utilstrencodings.h"
#include <iostream>
#include <stdexcept>

namespace {
// Observe the exact transition branch without clearing a running node's caches.
namespace transition {
struct Counter {
    int calls{0};
    void clear() { ++calls; }
    void Clear() { ++calls; }
};
using CJournalChangeSetPtr = Counter*;
struct Config {
    const ConfigScriptPolicy& policy;
    const ConfigScriptPolicy& GetConfigScriptPolicy() const { return policy; }
};
Counter mempool, scriptCache;
void ClearCache() { scriptCache.clear(); }
#include "crossing.inc"
int measure(const ConfigScriptPolicy& settings, int height) {
    mempool.calls = scriptCache.calls = 0;
    Counter journal;
    FinalizeEraCrossing(Config{settings},height,&journal);
    if(journal.calls != mempool.calls || journal.calls != scriptCache.calls)
        throw std::runtime_error("clear sites diverged");
    return journal.calls;
}
} // namespace transition

struct VersionOnly final : BaseSignatureChecker {
    int32_t version;
    explicit VersionOnly(int32_t v) : version{v} {}
    int32_t Version() const override { return version; }
};

void require(bool ok, const char* label) {
    if (!ok) throw std::runtime_error(label);
}

void ordinary(const ConfigScriptPolicy& policy, const std::string& name, int h) {
    const auto era = GetProtocolEra(policy,h);
    const auto flags = StandardScriptVerifyFlags(era) | InputScriptVerifyFlags(era,era);
    const auto params = make_verify_script_params(policy,flags,true);
    const auto after = IsProtocolActive(era,ProtocolName::Chronicle);
    const auto limit = params.EvalScriptParams().MaxScriptNumLength();
    const auto token = task::CCancellationSource::Make()->GetToken();
    const auto run = [&](const CScript& lock,int version=1,const CScript& unlock=CScript()) {
        return VerifyScript(params,token,unlock,lock,flags,VersionOnly{version}).value();
    };
    const auto substring = run(CScript() << std::vector<uint8_t>{'a','b','c'}
        << OP_1 << OP_1 << OP_SUBSTR << std::vector<uint8_t>{'b'} << OP_EQUAL);
    const auto mul = run(CScript() << OP_3 << OP_2MUL << OP_6 << OP_EQUAL);
    const auto div = run(CScript() << OP_6 << OP_2DIV << OP_3 << OP_EQUAL);
    const auto ver = run(CScript() << OP_VER << std::vector<uint8_t>{1,0,0,0} << OP_EQUAL);
    // OP_PUSHDATA1 01 01 pushes one with a non-minimal encoding.
    const std::vector<uint8_t> nonminimal{OP_PUSHDATA1,1,1};
    const CScript unlock{nonminimal.begin(),nonminimal.end()};
    const CScript lock = CScript() << OP_1 << OP_EQUAL;
    const auto v1 = run(lock,1,unlock);
    const auto v2 = run(lock,2,unlock);
    // Exercise the ordinary signature path with an ephemeral key. No legacy
    // funding or legacy payment is submitted to the PQ network.
    CKey key;
    key.MakeNewKey(true);
    const auto pub = key.GetPubKey();
    const CScript p2pk = CScript() << std::vector<uint8_t>(pub.begin(),pub.end()) << OP_CHECKSIG;
    const Amount amount{100000};
    CMutableTransaction spend;
    spend.nVersion=1;
    spend.vin.resize(1);
    spend.vin[0].prevout=COutPoint{uint256{},0};
    spend.vout.emplace_back(Amount{99000},CScript() << OP_1);
    const uint8_t type = SIGHASH_ALL | SIGHASH_FORKID | SIGHASH_CHRONICLE;
    static_assert(type==0x61);
    std::vector<uint8_t> sig;
    require(key.Sign(SignatureHash(p2pk,CTransaction{spend},0,SigHashType{type},amount),sig),
            "ordinary signature");
    sig.push_back(type);
    spend.vin[0].scriptSig=CScript() << sig;
    const CTransaction tx{spend};
    const auto sigFlags = flags | SCRIPT_VERIFY_STRICTENC | SCRIPT_ENABLE_SIGHASH_FORKID;
    const auto hashType = VerifyScript(make_verify_script_params(policy,sigFlags,true),token,
        tx.vin[0].scriptSig,p2pk,sigFlags,TransactionSignatureChecker{&tx,0,amount}).value();
    std::cout << "ordinary\t" << name << '\t' << h << '\t' << after << '\t' << limit
              << '\t' << ScriptErrorString(substring) << '\t' << ScriptErrorString(mul)
              << '\t' << ScriptErrorString(div) << '\t' << ScriptErrorString(ver)
              << '\t' << ScriptErrorString(hashType) << '\t' << ScriptErrorString(v1)
              << '\t' << ScriptErrorString(v2) << std::endl;
    for (const auto result : {substring,mul,div,ver})
        require((result == SCRIPT_ERR_OK) == after,"ordinary instruction");
    require(v1 == SCRIPT_ERR_MINIMALDATA &&
            v2 == (after ? SCRIPT_ERR_OK : SCRIPT_ERR_MINIMALDATA),"transaction version");
    require(hashType == (after ? SCRIPT_ERR_OK : SCRIPT_ERR_ILLEGAL_CHRONICLE),"hash flag");
    // Use OP_BIN2NUM for the exact limit and the first rejected length. The
    // high byte is nonzero, so minimal encoding cannot shorten either value.
    if (h==1 && name==CBaseChainParams::XCHAIN_FAST) {
        for (const size_t n : {limit,limit+1}) {
            auto value = std::vector<uint8_t>(n);
            value.back()=1;
            const auto result = run(CScript() << value << OP_BIN2NUM << OP_DROP << OP_1);
            std::cout << "number\t" << n << '\t' << ScriptErrorString(result) << std::endl;
            require(result == (n==limit ? SCRIPT_ERR_OK : SCRIPT_ERR_INVALID_NUMBER_RANGE),"numeric limit");
        }
    }
}

void params(const std::string& name) {
    // For the closed network this only constructs its unsealed parameter template.
    const auto chain = CreateChainParams(name);
    const auto& cs = chain->GetConsensus();
    ConfigScriptPolicy policy;
    require(policy.SetGenesisActivationHeight(cs.genesisHeight) &&
            policy.SetChronicleActivationHeight(cs.chronicleHeight) &&
            policy.SetGenesisGracefulPeriod(0,nullptr),"activation settings");
    std::cout << "params\t" << name << '\t' << cs.genesisHeight << '\t' << cs.chronicleHeight
              << '\t' << policy.GetGenesisGracefulPeriod() << '\t' << policy.GetChronicleGracefulPeriod()
              << '\t' << policy.GetMaxScriptNumLength(GetProtocolEra(policy,1),false) << std::endl;
    for (int h : {0,1,2,72,73}) {
        const auto now = GetProtocolEra(policy,h);
        const auto next = GetProtocolEra(policy,h+1);
        const auto crossing = [&](ProtocolName which) {
            return IsProtocolActive(next,which) && !IsProtocolActive(now,which);
        };
        std::cout << "window\t" << name << '\t' << h
                  << '\t' << InProtocolGracePeriod(policy,ProtocolName::Chronicle,h)
                  << '\t' << crossing(ProtocolName::Genesis)
                  << '\t' << crossing(ProtocolName::Chronicle)
                  << '\t' << transition::measure(policy,h) << std::endl;
        if(h==1 || h==2 || h==73) ordinary(policy,name,h);
    }
}

void pqCase(std::string kind, const std::string& script, const std::string& raw) {
    const auto chain = CreateChainParams(CBaseChainParams::XCHAIN_FAST);
    const auto genesis = chain->GenesisBlock().GetHash();
    const auto name = chain->NetworkIDString();
    const auto data = ParseHex(script);
    const CScript lock{data.begin(),data.end()};
    ConfigScriptPolicy policy;
    require(policy.SetGenesisActivationHeight(chain->GetConsensus().genesisHeight) &&
            policy.SetChronicleActivationHeight(chain->GetConsensus().chronicleHeight) &&
            policy.SetGenesisGracefulPeriod(0,nullptr),"PQ era");
    const auto token = task::CCancellationSource::Make()->GetToken();
    CMutableTransaction input;
    require(DecodeHexTx(input,raw) && input.vin.size()==1,"fixture");
    const CTransaction tx{input};
    const PrecomputedTransactionData cache{tx};
    // Compare the active and inverse flags at the same spend height. Only
    // the global flags change in the pool retry; the UTXO keeps its own era.
    for (const auto output : {ProtocolEra::PostGenesis,ProtocolEra::PostChronicle}) {
        for (const auto global : {ProtocolEra::PostGenesis,ProtocolEra::PostChronicle}) {
            for (const bool consensus : {false,true}) {
                const auto base = consensus ? GetBlockScriptFlags(chain->GetConsensus(),0,global) :
                                              GetScriptVerifyFlags(global,chain->RequireStandard());
                const auto flags = base | InputScriptVerifyFlags(GetProtocolEra(policy,1),output);
                const auto args = make_verify_script_params(policy,flags,consensus);
                const auto result = pq::VerifyInput(token,args,flags,tx,0,lock,Amount{1'000'000},
                                                    cache,genesis,name
#ifndef ROUND5_LIBS
                                                    ,output,false
#endif
                                                    );
                require(result.has_value(),"cancelled");
                const auto reason = *result ? *result : "ok";
                std::cout << "pq\t" << kind << '\t' << (output==ProtocolEra::PostChronicle)
                          << '\t' << (global==ProtocolEra::PostChronicle) << '\t' << consensus
                          << '\t' << reason << std::endl;
            }
        }
    }
    // A conventional script is not a permitted PQ input lock.
    const auto flags = StandardScriptVerifyFlags(GetProtocolEra(policy,1)) |
                       InputScriptVerifyFlags(GetProtocolEra(policy,1),GetProtocolEra(policy,1));
    const auto result = pq::VerifyInput(token,make_verify_script_params(policy,flags,true),flags,
                                        tx,0,CScript() << OP_1,Amount{1'000'000},cache,genesis,name
#ifndef ROUND5_LIBS
                                        ,GetProtocolEra(policy,1),false
#endif
                                        );
    require(result.has_value() && *result && std::string{*result}=="pq-key-lock","legacy lock");
}
} // namespace

int main() {
    InitScriptExecutionCache();
    for (const auto& name : {CBaseChainParams::XCHAIN_PQ,CBaseChainParams::XCHAIN_FAST,CBaseChainParams::XCHAIN_LOAD})
        params(name);
#ifndef ROUND5_LIBS
    for (const auto& name : {CBaseChainParams::MAIN,CBaseChainParams::TESTNET,
                             CBaseChainParams::REGTEST,CBaseChainParams::STN,
                             CBaseChainParams::XCHAIN_PQ,CBaseChainParams::XCHAIN_FAST,
                             CBaseChainParams::XCHAIN_LOAD}) {
        const auto wait = CreateChainParams(name)->GetConsensus().coinbaseMaturity;
        require(wait == (CBaseChainParams::IsPQ(name) ? 500 : 100), "coinbase maturity");
        std::cout << "maturity\t" << name << '\t' << wait << std::endl;
    }
#endif
    std::string kind,script,raw;
    while(std::cin >> kind >> script >> raw) pqCase(kind,script,raw);
}
