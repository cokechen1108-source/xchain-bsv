#include "script/pq_signature.h"

#include "crypto/common.h"
#include "script/interpreter.h"
#include <openssl/core_names.h>
#include <openssl/evp.h>
#include <openssl/params.h>

#include <algorithm>
#include <array>
#include <memory>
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
constexpr char domain[] = "xchain-pq-m1/v1"; // terminating NUL is part of the message

// DUP SHA256 <hash of tagged public key> EQUALVERIFY CHECKSIG.
// The script itself verifies possession. No redeem script or metadata.
bool IsKeyLock(const CScript& s)
{
    return s.size() == 37 && s[0] == OP_DUP && s[1] == OP_SHA256 &&
           s[2] == 32 && s[35] == OP_EQUALVERIFY && s[36] == OP_CHECKSIG;
}

// Only two minimal data pushes. Bound all parsing before invoking the VM.
bool IsUnlock(const CScript& s)
{
    return s.size() == second + pushPrefix + keyItem &&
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
    const uint256& genesis;

public:
    Checker(const CTransaction& t, unsigned i, const Amount& a,
            const PrecomputedTransactionData& c, const uint256& g)
        : tx{t}, index{i}, amount{a}, cache{c}, genesis{g} {}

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
        if (CheckSigEncoding(sig, key, 0) != SCRIPT_ERR_OK || !IsKeyLock(script))
            return false;
        // Fixed ALL|FORKID. Include the spent amount, outpoint, full lock,
        // sequence, all outputs and transaction lock time via upstream BIP143.
        const auto hash = SignatureHashBIP143(script, tx, index, SigHashType{hashType},
                                              amount, &cache);
        std::array<uint8_t, sizeof(domain) + 64> msg{};
        auto it = std::copy_n(domain, sizeof(domain), msg.begin());
        it = std::copy(genesis.begin(), genesis.end(), it);
        std::copy(hash.begin(), hash.end(), it);

        using Import = std::unique_ptr<EVP_PKEY_CTX, decltype(&EVP_PKEY_CTX_free)>;
        using Key = std::unique_ptr<EVP_PKEY, decltype(&EVP_PKEY_free)>;
        using Digest = std::unique_ptr<EVP_MD_CTX, decltype(&EVP_MD_CTX_free)>;
        Import ctx{EVP_PKEY_CTX_new_from_name(nullptr, "ML-DSA-44", nullptr), EVP_PKEY_CTX_free};
        if (!ctx || EVP_PKEY_fromdata_init(ctx.get()) != 1)
            return false;
        OSSL_PARAM params[] = {
            OSSL_PARAM_construct_octet_string(OSSL_PKEY_PARAM_PUB_KEY,
                const_cast<uint8_t*>(key.data() + 1), keySize),
            OSSL_PARAM_construct_end()};
        EVP_PKEY* raw = nullptr;
        const int imported = EVP_PKEY_fromdata(ctx.get(), &raw, EVP_PKEY_PUBLIC_KEY, params);
        Key pub{raw, EVP_PKEY_free};
        Digest md{EVP_MD_CTX_new(), EVP_MD_CTX_free};
        return imported == 1 && pub && md &&
               EVP_DigestVerifyInit_ex(md.get(), nullptr, nullptr, nullptr, nullptr,
                                       pub.get(), nullptr) == 1 &&
               EVP_DigestVerify(md.get(), sig.data(), signatureSize, msg.data(), msg.size()) == 1;
    }
};
} // namespace

std::optional<const char*> VerifyInput(
    const task::CCancellationToken& token, const verify_script_params& params, uint32_t flags,
    const CTransaction& tx, unsigned index, const CScript& lock, const Amount& amount,
    const PrecomputedTransactionData& cache, const uint256& genesis)
{
    if (!IsKeyLock(lock))
        return "pq-key-lock";
    const auto& unlock = tx.vin[index].scriptSig;
    if (!IsUnlock(unlock))
        return "pq-encoding";
    const auto result = VerifyScript(params, token, unlock, lock, flags,
                                     Checker{tx, index, amount, cache, genesis});
    if (!result)
        return std::nullopt;
    return *result == SCRIPT_ERR_OK ? nullptr : "pq-signature";
}
} // namespace pq
