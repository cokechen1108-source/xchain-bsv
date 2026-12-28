#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>

struct Amount;
class CScript;
class CTransaction;
class uint256;
class verify_script_params;
struct PrecomputedTransactionData;
namespace task { class CCancellationToken; }

namespace pq {
// Experimental consensus ceilings, subject to independent review. Every
// authorized input executes exactly one CHECKSIG. Coinbase executes none.
inline constexpr size_t maxTxChecks = 128;
inline constexpr size_t maxBlockChecks = 1024;

// None means cancelled, nullptr means valid, otherwise the reject reason.
std::optional<const char*> VerifyInput(
    const task::CCancellationToken&, const verify_script_params&, uint32_t flags,
    const CTransaction&, unsigned index, const CScript& lock, const Amount&,
    const PrecomputedTransactionData&, const uint256& genesis);
} // namespace pq
