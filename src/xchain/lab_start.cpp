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
    if (argc != 3 + int(v2) + int(serial) || !gArgs.IsArgSet("-datadir") || !gArgs.IsArgSet("-rpcport")) {
        throw std::runtime_error("usage: xchain-labd [-xchainlocal [-xchainserial]] -datadir=<private-directory> -rpcport=<port>");
    }
    for (int i = 1; i < argc; ++i) {
        const std::string_view arg{argv[i]};
        if (arg != "-xchainlocal" && !(serial && arg == "-xchainserial") &&
            !arg.starts_with("-datadir=") && !arg.starts_with("-rpcport=")) {
            throw std::runtime_error("unsupported option");
        }
    }
    const auto portArg = gArgs.GetArg("-rpcport", "");
    unsigned port{};
    const auto [end, ec] = std::from_chars(portArg.data(), portArg.data() + portArg.size(), port);
    if (ec != std::errc{} || end != portArg.data() + portArg.size() ||
        port < 1024 || port > 65535 || port == p2pPort || port == local::p2pPort) {
        throw std::runtime_error("invalid unprivileged RPC port");
    }
    checkDirectory(gArgs.GetArg("-datadir", ""), v2 ? local::network : network,
                   v2 ? local::genesisHash : genesisHash);
    for (const auto* option : {"-listen", "-discover", "-dns", "-dnsseed", "-upnp",
                               "-listenonion", "-maxconnections", "-persistmempool"}) {
        gArgs.ForceSetArg(option, "0");
    }
    gArgs.ForceSetArg("-disablewallet", "1");
    gArgs.ForceSetArg("-connect", "0");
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
            "getrawtransaction", "gettxoutproof", "getmerkleproof2", "getdifficulty"
        };
        if (!allowed.contains(cmd.name) && !(v2 && localOnly.contains(cmd.name))) {
            throw JSONRPCError(RPC_METHOD_NOT_FOUND, "RPC disabled on xchain-labd");
        }
    });
}
} // namespace xchain::lab
