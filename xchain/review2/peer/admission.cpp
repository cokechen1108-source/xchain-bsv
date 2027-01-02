// Linked with the node's own libraries. No node, chain, outbound calls or
// custom bind address. stdin is an accepted loopback socket from the test.
#include "net/pq_peer_admission.h"
#include <iostream>

int main(int argc, char** argv)
{
    ArgsManager args;
    args.ParseParameters(argc, argv);
    const pq::PeerAdmission policy{args};
    sockaddr_storage remote{};
    socklen_t size{sizeof(remote)};
    CService source;
    if (getpeername(0, reinterpret_cast<sockaddr*>(&remote), &size) ||
        !source.SetSockAddr(reinterpret_cast<const sockaddr*>(&remote)) ||
        source.ToStringIP() != "127.0.0.1")
        return 2;
    // Report on a separate pipe. Do not read or write any peer bytes.
    const bool admitted = policy.allows(source);

    // In-memory inputs only. Never attempt to bind or connect to any of these.
    const char* options[] = {"test", "-pqlan=192.168.50.10/28",
                             "-pqpeer=192.168.50.11", "-pqpeer=192.168.50.13"};
    args.ParseParameters(4, options);
    const pq::PeerAdmission lan{args};
    if (!lan.allows(LookupNumeric("192.168.50.11", 12001)) ||
        !lan.allows(LookupNumeric("192.168.50.11", 12002)) ||
        !lan.allows(LookupNumeric("192.168.50.13")) ||
        lan.allows(LookupNumeric("192.168.50.12")) ||
        lan.allows(LookupNumeric("192.168.50.17")) ||
        lan.allows(source))
        return 4;
    args.ParseParameters(1, options);
    const pq::PeerAdmission loopback{args};
    if (!loopback.allows(source) || loopback.allows(LookupNumeric("127.0.0.2")))
        return 5;
    std::cout << (admitted ? "admit\n" : "deny\n");
}
