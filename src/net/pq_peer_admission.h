#ifndef BITCOIN_NET_PQ_PEER_ADMISSION_H
#define BITCOIN_NET_PQ_PEER_ADMISSION_H

#include "net/netbase.h"
#include "util.h"
#include <set>

namespace pq {

// ConfigureIsolatedPQ rejects bad or missing LAN lists at startup. Keep
// membership exact here too, independent of source port or handshake data.
class PeerAdmission {
    std::set<CNetAddr> allowed;

public:
    explicit PeerAdmission(ArgsManager& args) {
        if (!args.IsArgSet("-pqlan")) {
            allowed.insert(LookupNumeric("127.0.0.1"));
            return;
        }
        CSubNet subnet;
        if (!args.IsArgSet("-pqpeer") ||
            !LookupSubNet(args.GetArg("-pqlan", "").c_str(), subnet))
            return;
        for (const auto& ip : args.GetArgs("-pqpeer")) {
            const auto addr = LookupNumeric(ip.c_str());
            if (addr.IsIPv4() && addr.ToStringIP() == ip && subnet.Match(addr))
                allowed.insert(addr);
        }
    }

    bool allows(const CNetAddr& source) const {
        return allowed.count(source) != 0;
    }
};

} // namespace pq

#endif // BITCOIN_NET_PQ_PEER_ADMISSION_H
