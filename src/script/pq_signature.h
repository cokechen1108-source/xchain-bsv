#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>
#include <optional>

struct Amount;
class CScript;
class CTransaction;
enum class ProtocolEra : int;
class uint256;
class verify_script_params;
struct PrecomputedTransactionData;
namespace task { class CCancellationToken; }

namespace pq {
struct PeerChecks;
// Experimental consensus ceilings, subject to independent review. Count
// signatures, not inputs. The one- and two-key forms have fixed wire sizes.
inline constexpr size_t maxTxChecks = 128;
inline constexpr size_t maxBlockChecks(bool loopbackLoadNetwork)
{
    return loopbackLoadNetwork ? 8336 : 1024;
}
// Default pool policy only. Consensus still checks authorization at spend time.
bool StandardOutputs(const CTransaction&);
size_t SignatureCost(const CTransaction& tx);

const char* CheckForm(const CScript& lock, const CScript& unlock);

// None means cancelled, nullptr means valid, otherwise the reject reason.
std::optional<const char*> VerifyInput(
    const task::CCancellationToken&, const verify_script_params&, uint32_t flags,
    const CTransaction&, unsigned index, const CScript& lock, const Amount&,
    const PrecomputedTransactionData&, const uint256& genesis, std::string_view network,
    ProtocolEra outputEra, bool cacheStore, PeerChecks* peer = nullptr);
} // namespace pq
