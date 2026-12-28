// Strict launch policy for the local xchain-labd executable only.
#include "xchain/lab.h"
#include "xchain/local.h"
#include "rpc/server.h"
#include "util.h"

#include <charconv>
#include <filesystem>
#include <fstream>
#include <set>
#include <stdexcept>
#include <string_view>
#include <vector>

namespace xchain::lab {
namespace {
namespace files = std::filesystem;

void checkDirectory(const files::path& dir, const char* chain, const char* hashExpected) {
    if (!dir.is_absolute() || !files::is_directory(dir) || files::is_symlink(dir) ||
        dir == dir.root_path()) {
        throw std::runtime_error("provide a private absolute lab data directory");
    }
    const auto perms = files::status(dir).permissions();
    if ((perms & (files::perms::group_all | files::perms::others_all)) != files::perms::none) {
        throw std::runtime_error("lab data directory must be private (0700)");
    }
    const auto marker = dir / (std::string(".") + chain);
    if (files::is_empty(dir)) {
        std::ofstream out(marker);
        out << hashExpected << '\n';
        out.close();
        if (!out) throw std::runtime_error("cannot mark lab data directory");
        return;
    }
    // Never adopt a preexisting Bitcoin directory or follow links into one.
    if (files::is_symlink(marker) || !files::is_regular_file(marker) ||
        files::file_size(marker) != std::string_view{hashExpected}.size() + 1) {
        throw std::runtime_error("missing or malformed lab marker");
    }
    std::string hash;
    std::ifstream in(marker);
    if (!std::getline(in, hash) || hash != hashExpected) {
        throw std::runtime_error("data directory belongs to another chain");
    }
    for (const auto& item : files::directory_iterator(dir)) {
        if (item.path() != marker &&
            (item.path().filename() != chain || item.is_symlink() || !item.is_directory())) {
            throw std::runtime_error("unexpected data directory entry");
        }
    }
    for (const auto& item : files::recursive_directory_iterator(dir)) {
        if (item.is_symlink()) throw std::runtime_error("link in lab data directory");
    }
}
} // namespace

void configure(int argc, const char* const argv[]) {
    const bool v2 = gArgs.IsArgSet("-xchainlocal");
    const bool serial = v2 && gArgs.IsArgSet("-xchainserial");
    const bool p2p = v2 && gArgs.IsArgSet("-xchainp2p");
    const auto peers = gArgs.IsArgSet("-xchainpeer") ? gArgs.GetArgs("-xchainpeer")
                                                     : std::vector<std::string>{};
    if (peers.size() > 8 || (!peers.empty() && !p2p) ||
        argc != 3 + int(v2) + int(serial) + int(p2p) + static_cast<int>(peers.size()) ||
        !gArgs.IsArgSet("-datadir") || !gArgs.IsArgSet("-rpcport")) {
        throw std::runtime_error("usage: xchain-labd [-xchainlocal [-xchainserial] "
                                 "[-xchainp2p=<port> [-xchainpeer=<port> ...]]] "
                                 "-datadir=<private-directory> -rpcport=<port>");
    }
    for (int i = 1; i < argc; ++i) {
        const std::string_view arg{argv[i]};
        if (arg != "-xchainlocal" && !(serial && arg == "-xchainserial") &&
            !(p2p && (arg.starts_with("-xchainp2p=") || arg.starts_with("-xchainpeer="))) &&
            !arg.starts_with("-datadir=") && !arg.starts_with("-rpcport=")) {
            throw std::runtime_error("unsupported option");
        }
    }
    std::set<unsigned> ports;
    auto parsePort = [&ports](const std::string& raw) {
        unsigned port{};
        const auto [end, ec] = std::from_chars(raw.data(), raw.data() + raw.size(), port);
        if (ec != std::errc{} || end != raw.data() + raw.size() ||
            port < 1024 || port > 65535 || !ports.insert(port).second) {
            throw std::runtime_error("expected unique unprivileged ports");
        }
        return port;
    };
    const auto rpc = parsePort(gArgs.GetArg("-rpcport", ""));
    if (rpc == p2pPort || rpc == local::p2pPort) {
        throw std::runtime_error("reserved RPC port");
    }
    // The only opt-in transport is native v2 P2P on explicit loopback ports.
    // Cross-host connections must terminate in an authenticated tunnel.
    if (p2p) {
        const auto localPort = std::to_string(parsePort(gArgs.GetArg("-xchainp2p", "")));
        gArgs.ForceSetArg("-bind", "127.0.0.1:" + localPort);
        gArgs.ForceSetArg("-port", localPort);
        gArgs.ForceSetArg("-maxconnectionsfromaddr", "12");
        // The isolated historical test clock can lag wall time by years.
        gArgs.ForceSetArg("-maxtipage", "2147483647");
        for (const auto& peer : peers) {
            gArgs.ForceSetArg("-connect", "127.0.0.1:" + std::to_string(parsePort(peer)));
        }
    }
    checkDirectory(gArgs.GetArg("-datadir", ""), v2 ? local::network : network,
                   v2 ? local::genesisHash : genesisHash);
    for (const auto* option : {"-discover", "-dns", "-dnsseed", "-upnp",
                               "-listenonion", "-persistmempool"}) {
        gArgs.ForceSetArg(option, "0");
    }
    gArgs.ForceSetArg("-disablewallet", "1");
    gArgs.ForceSetArg("-listen", p2p ? "1" : "0");
    gArgs.ForceSetArg("-maxconnections", p2p ? "24" : "0");
    if (peers.empty()) gArgs.ForceSetArg("-connect", "0");
    gArgs.ForceSetArg("-rpcbind", "127.0.0.1");
    gArgs.ForceSetArg("-rpcallowip", "127.0.0.1");
    gArgs.ForceSetArg("-excessiveblocksize", std::to_string(v2 ? local::expandedBytes : blockBytes));
    gArgs.ForceSetArg("-maxstackmemoryusageconsensus", "100000000");
    gArgs.ForceSetArg("-minminingtxfee", v2 ? "0.00000001" : "0.000005");
    if (v2) {
        gArgs.ForceSetArg("-acceptnonstdtxn", "1");
        gArgs.ForceSetArg("-acceptnonstdoutputs", "1");
        gArgs.ForceSetArg("-maxgenesisgracefulperiod", "0");
        for (const auto* option : {"-threadsperblock", "-txnthreadsperblock",
                                   "-numstdtxvalidationthreads", "-numnonstdtxvalidationthreads"}) {
            gArgs.ForceSetArg(option, serial ? "1" : "2");
        }
    }

    RPCServer::OnPreCommand([v2](const CRPCCommand& cmd) {
        static const std::set<std::string> allowed{
            "getblockchaininfo", "getblockcount", "getblockhash", "getblock",
            "getbestblockhash", "getnetworkinfo", "getconnectioncount", "submitblock", "stop"
        };
        static const std::set<std::string> localOnly{
            "sendrawtransaction", "getrawmempool", "gettxout", "getblockheader",
            "invalidateblock", "reconsiderblock", "getchaintips", "getmempoolinfo",
            "getrawtransaction", "gettxoutproof", "getmerkleproof2", "getdifficulty",
            "getpeerinfo", "getblocktemplate"
        };
        if (!allowed.contains(cmd.name) && !(v2 && localOnly.contains(cmd.name))) {
            throw JSONRPCError(RPC_METHOD_NOT_FOUND, "RPC disabled on xchain-labd");
        }
    });
}
} // namespace xchain::lab
