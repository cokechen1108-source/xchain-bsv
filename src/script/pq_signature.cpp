#include "script/pq_signature.h"
#include "policy/pq_peer_checks.h"

#include "crypto/common.h"
#include "hash.h"
#include "protocol_era.h"
#include "script/scriptcache.h"
#include "script/interpreter.h"
#include <openssl/core_names.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/params.h>

#include <algorithm>
#include <array>
#include <memory>
#include <span>
#include <vector>

namespace pq {
namespace {
using Bytes = std::vector<uint8_t>;
constexpr uint8_t algorithm = 1;
constexpr uint8_t hashType = SIGHASH_ALL | SIGHASH_FORKID;
constexpr size_t keySize = 1312;
constexpr size_t signatureSize = 2420;
constexpr size_t keyItem = 1 + keySize;
constexpr size_t sigItem = signatureSize + 1;
constexpr size_t pushPrefix = 3;
constexpr size_t second = pushPrefix + sigItem;
constexpr size_t singleUnlock = second + pushPrefix + keyItem;
constexpr size_t keyLockBytes = 37;
constexpr char suffix[] = "/v1"; // terminating NUL is part of the message

using View = std::span<const uint8_t>;

bool IsKeyClause(View s, uint8_t opcode)
{
    return s.size() == keyLockBytes && s[0] == OP_DUP && s[1] == OP_SHA256 &&
           s[2] == 32 && s[35] == OP_EQUALVERIFY && s[36] == opcode;
}

// With two distinct key hashes A < B the script checks A, then B. Both
// checks sign the entire locking script and all outputs. No recovery path.
size_t RequiredKeys(View script)
{
    if (IsKeyClause(script, OP_CHECKSIG))
        return 1;
    if (script.size() != 2 * keyLockBytes ||
        !IsKeyClause(script.first(keyLockBytes), OP_CHECKSIGVERIFY) ||
        !IsKeyClause(script.last(keyLockBytes), OP_CHECKSIG))
        return 0;
    const auto a = script.subspan(3, 32);
    const auto b = script.subspan(keyLockBytes + 3, 32);
    return std::lexicographical_compare(a.begin(), a.end(), b.begin(), b.end()) ? 2 : 0;
}

// Only two minimal data pushes. Bound all parsing before invoking the VM.
bool IsUnlock(View s)
{
    return s.size() == singleUnlock &&
           s[0] == OP_PUSHDATA2 && ReadLE16(s.data() + 1) == sigItem &&
           s[second - 1] == hashType && s[second] == OP_PUSHDATA2 &&
           ReadLE16(s.data() + second + 1) == keyItem &&
           s[second + pushPrefix] == algorithm;
}

class Checker final : public BaseSignatureChecker
{
    const CTransaction& tx;
    unsigned index;
    const Amount& amount;
    const PrecomputedTransactionData& cache;
    std::string_view network;
    const uint256& genesis;
    const uint256 context;
    const bool store;
    PeerChecks* const peer;
    mutable std::array<uint256, 2> pending{};
    mutable size_t count{0};

public:
    Checker(const CTransaction& t, unsigned i, const Amount& a,
            const PrecomputedTransactionData& c, const uint256& g, std::string_view net,
            uint32_t flags, ProtocolEra outputEra, bool cacheStore, PeerChecks* meter)
        : tx{t}, index{i}, amount{a}, cache{c}, network{net}, genesis{g},
          context{(CHashWriter(SER_GETHASH, 0) << std::string{"pq-verified-input/v1"}
                   << GetScriptCacheKey(t, flags) << i << static_cast<int>(outputEra)
                   << std::string{net} << g).GetHash()},
          store{cacheStore}, peer{meter} {}

    void Commit() const
    {
        // Never retain partial successes from a failed or cancelled 2-of-2.
        for (size_t n = 0; n < count; ++n)
            AddKeyInScriptCache(pending[n]);
    }

    int32_t Version() const override { return tx.nVersion; }

    ScriptError CheckSigEncoding(const Bytes& sig, const Bytes& key, uint32_t) const override
    {
        if (sig.size() != sigItem || sig.back() != hashType)
            return SCRIPT_ERR_SIG_HASHTYPE;
        if (key.size() != keyItem || key.front() != algorithm)
            return SCRIPT_ERR_PUBKEYTYPE;
        return SCRIPT_ERR_OK;
    }

    bool CheckSig(const Bytes& sig, const Bytes& key, const CScript& script,
                  bool) const override
    {
        if (CheckSigEncoding(sig, key, 0) != SCRIPT_ERR_OK ||
            !RequiredKeys({script.data(), script.size()}))
            return false;
        // Fixed ALL|FORKID. Include the spent amount, outpoint, full lock,
        // sequence, all outputs and transaction lock time via upstream BIP143.
        const auto hash = SignatureHashBIP143(script, tx, index, SigHashType{hashType},
                                              amount, &cache);
        // Share BSV's bounded, salted, mutex-protected cache, but never cache a
        // whole-script verdict. Always run encoding, VM limits and cancellation.
        // BIP143 binds the lock and amount; the actual key and signature bind
        // each distinct CHECKSIG even in a two-party input.
        const auto entry = (CHashWriter(SER_GETHASH, 0)
                            << context << hash << key << sig).GetHash();
        if (IsKeyInScriptCache(entry, !store))
            return true;
        // Charge actual misses only, including a failed final signature.
        if (peer && !peer->take())
            return false;
        Bytes msg(network.size() + sizeof(suffix) + 64);
        auto it = std::copy(network.begin(), network.end(), msg.begin());
        it = std::copy_n(suffix, sizeof(suffix), it);
        it = std::copy(genesis.begin(), genesis.end(), it);
        std::copy(hash.begin(), hash.end(), it);

        using Import = std::unique_ptr<EVP_PKEY_CTX, decltype(&EVP_PKEY_CTX_free)>;
        using Key = std::unique_ptr<EVP_PKEY, decltype(&EVP_PKEY_free)>;
        using Digest = std::unique_ptr<EVP_MD_CTX, decltype(&EVP_MD_CTX_free)>;
        // Reuse only per-thread storage. Import a fresh public key every time,
        // and release any reference to it before the next verification.
        static thread_local Import ctx{nullptr, EVP_PKEY_CTX_free};
        static thread_local Digest md{nullptr, EVP_MD_CTX_free};
        struct Cleanup {
            ~Cleanup() {
                if (md && EVP_MD_CTX_reset(md.get()) != 1)
                    md.reset();
                ERR_clear_error();
            }
        } cleanup;
        if (!ctx)
            ctx.reset(EVP_PKEY_CTX_new_from_name(nullptr, "ML-DSA-44", nullptr));
        if (!ctx || EVP_PKEY_fromdata_init(ctx.get()) != 1)
        {
            ctx.reset();
            return false;
        }
        OSSL_PARAM params[] = {
            OSSL_PARAM_construct_octet_string(OSSL_PKEY_PARAM_PUB_KEY,
                const_cast<uint8_t*>(key.data() + 1), keySize),
            OSSL_PARAM_construct_end()};
        EVP_PKEY* raw = nullptr;
        const int imported = EVP_PKEY_fromdata(ctx.get(), &raw, EVP_PKEY_PUBLIC_KEY, params);
        Key pub{raw, EVP_PKEY_free};
        if (imported != 1 || !pub)
        {
            ctx.reset();
            return false;
        }
        if (!md)
            md.reset(EVP_MD_CTX_new());
        const bool valid = md &&
               EVP_DigestVerifyInit_ex(md.get(), nullptr, nullptr, nullptr, nullptr,
                                       pub.get(), nullptr) == 1 &&
               EVP_DigestVerify(md.get(), sig.data(), signatureSize, msg.data(), msg.size()) == 1;
        if (valid && store && count < pending.size())
            pending[count++] = entry;
        return valid;
    }
};
} // namespace

bool StandardOutputs(const CTransaction& tx)
{
    size_t dataRemaining = 65536; // Per transaction, including all data script headers.
    return std::all_of(tx.vout.begin(), tx.vout.end(), [&](const auto& output) {
        const auto& s = output.scriptPubKey;
        if (RequiredKeys({s.data(), s.size()}))
            return output.nValue >= Amount{10};
        if (s.size() > dataRemaining)
            return false;
        dataRemaining -= s.size();
        return output.nValue == Amount{0} &&
               ((!s.empty() && s[0] == OP_RETURN) ||
                (s.size() >= 2 && s[0] == OP_FALSE && s[1] == OP_RETURN));
    });
}

size_t SignatureCost(const CTransaction& tx)
{
    if (tx.IsCoinBase())
        return 0;
    if (tx.vin.size() > maxTxChecks)
        return maxTxChecks + 1;
    // Valid authorizations have an exact length forced below, before VM
    // execution. A shorter or noncanonical pair cannot invoke two checks.
    return tx.vin.size() + std::count_if(tx.vin.begin(), tx.vin.end(),
        [](const auto& in) { return in.scriptSig.size() == 2 * singleUnlock; });
}

const char* CheckForm(const CScript& lock, const CScript& unlock)
{
    const auto keys = RequiredKeys({lock.data(), lock.size()});
    if (!keys)
        return "pq-key-lock";
    const View data{unlock.data(), unlock.size()};
    // The last push is on top of the stack: B's pair is pushed before A's.
    if (data.size() != keys * singleUnlock || !IsUnlock(data.first(singleUnlock)) ||
        (keys == 2 && !IsUnlock(data.last(singleUnlock))))
        return "pq-encoding";
    return nullptr;
}

std::optional<const char*> VerifyInput(
    const task::CCancellationToken& token, const verify_script_params& params, uint32_t flags,
    const CTransaction& tx, unsigned index, const CScript& lock, const Amount& amount,
    const PrecomputedTransactionData& cache, const uint256& genesis, std::string_view network,
    ProtocolEra outputEra, bool cacheStore, PeerChecks* peer)
{
    const auto& unlock = tx.vin[index].scriptSig;
    if (const char* reason = CheckForm(lock, unlock))
        return reason;
    const Checker checker{tx, index, amount, cache, genesis, network, flags, outputEra, cacheStore, peer};
    const auto result = VerifyScript(params, token, unlock, lock, flags, checker);
    if (peer && peer->limited)
        return PeerChecks::reason;
    if (!result)
        return std::nullopt;
    if (*result != SCRIPT_ERR_OK)
        return "pq-signature";
    checker.Commit();
    return nullptr;
}
} // namespace pq
