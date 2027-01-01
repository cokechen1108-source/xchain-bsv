// Copyright (c) 2009-2010 Satoshi Nakamoto
// Copyright (c) 2009-2016 The Bitcoin Core developers
// Copyright (c) 2019 Bitcoin Association
// Distributed under the Open BSV software license, see the accompanying LICENSE.

#if defined(HAVE_CONFIG_H)
#include "config/bitcoin-config.h"
#endif

#include "chainparams.h"
#include "clientversion.h"
#include "compat.h"
#include "config.h"
#include "fs.h"
#include "init.h"
#include "net/netbase.h"
#include "noui.h"
#include "policy/pq_peer_checks.h"
#include "rpc/server.h"
#include "scheduler.h"
#include "util.h"
#include "utiltime.h"
#include "utilstrencodings.h"
#include <boost/algorithm/string/predicate.hpp>
#include <boost/thread.hpp>

#include <charconv>
#include <cstdio>
#include <filesystem>
#include <openssl/evp.h>
#include <set>
#include <string_view>


/* Introduction text for doxygen: */

/*! \mainpage Developer documentation
 *
 * \section intro_sec Introduction
 *
 * This is the developer documentation of Bitcoin SV
 * (https://bitcoinsv.io/). Bitcoin SV is a client for the digital
 * currency called Bitcoin SV, which enables
 * instant payments to anyone, anywhere in the world. Bitcoin SV uses
 * peer-to-peer technology to operate with no central authority: managing
 * transactions and issuing money are carried out collectively by the network.
 *
 * The software is a community-driven open source project, released under the
 * Open BSV license.
 *
 * \section Navigation
 * Use the buttons <code>Namespaces</code>, <code>Classes</code> or
 * <code>Files</code> at the top of the page to start navigating the code.
 */

// Do not inherit a Bitcoin configuration, external peers, wallets or paths.
// Without a P2P port the test daemon accepts only local cookie-authenticated RPC.
static void ConfigureIsolatedPQ(int argc, const char* const argv[]) {
    namespace files = std::filesystem;
    std::set<std::string_view> seen;
    for (int i = 1; i < argc; ++i) {
        const std::string_view arg{argv[i]};
        const auto key = arg.substr(0, arg.find('='));
        if (arg != "-xchainpq=1" && arg != "-pqfast=1" && arg != "-pqbench8336=1" &&
            arg != "-debug=bench" && key != "-pqpeercheckspersecond" &&
            key != "-pqgenesis" && key != "-pqexpected" && key != "-datadir" && key != "-rpcport" &&
            key != "-pqlan" && key != "-pqpeer" && key != "-port" && key != "-connect" &&
            key != "-minminingtxfee" && key != "-maxtipage")
            throw std::runtime_error("Unsupported -xchainpq argument");
        if (key != "-connect" && key != "-pqpeer" && !seen.insert(key).second)
            throw std::runtime_error("Duplicate -xchainpq argument");
    }

    // Validate the entire decimal value here. Leave the original default and
    // initial-download decision to AppInitMain, including on ordinary restarts.
    if (gArgs.IsArgSet("-maxtipage")) {
        const auto text = gArgs.GetArg("-maxtipage", "");
        int64_t age{};
        const auto [end, err] = std::from_chars(text.data(), text.data() + text.size(), age);
        if (err != std::errc{} || end != text.data() + text.size() || age <= 0)
            throw std::runtime_error("Invalid -maxtipage: expected positive integer seconds (1..9223372036854775807)");
        if (age != DEFAULT_MAX_TIP_AGE) {
            LogPrintf("WARNING: -maxtipage=%d seconds, tip age limit %s. "
                      "Emergency restart after a network-wide shutdown only. "
                      "Remove -maxtipage and restart after the first new block.\n",
                      age, age > DEFAULT_MAX_TIP_AGE ? "relaxed" : "tightened");
        }
    }
    if (gArgs.IsArgSet("-pqpeercheckspersecond")) {
        const auto text = gArgs.GetArg("-pqpeercheckspersecond", "");
        unsigned rate{};
        const auto [end, err] = std::from_chars(text.data(), text.data() + text.size(), rate);
        if (err != std::errc{} || end != text.data() + text.size() ||
            rate == 0 || rate > pq::PeerBuckets::maxRate)
            throw std::runtime_error("Invalid -pqpeercheckspersecond (1..1000000)");
    }
    const bool fast = gArgs.GetBoolArg("-pqfast", false);
    const bool load = gArgs.GetBoolArg("-pqbench8336", false);
    if (load && (!fast || gArgs.IsArgSet("-pqlan")))
        throw std::runtime_error("-pqbench8336 requires loopback -pqfast=1 without -pqlan");
    if (gArgs.IsArgSet("-debug") && !fast)
        throw std::runtime_error("Benchmark logging requires -pqfast=1");
    if (fast && gArgs.IsArgSet("-pqgenesis"))
        throw std::runtime_error("Regression genesis is fixed");
    const files::path dir{gArgs.GetArg("-datadir", "")};
    const auto shared = files::perms::group_all | files::perms::others_all;
    if (!dir.is_absolute() || dir == dir.root_path() || !files::is_directory(dir) ||
        files::is_symlink(dir) || (files::status(dir).permissions() & shared) != files::perms::none)
        throw std::runtime_error("Use a dedicated absolute -datadir with mode 0700");
    for (const auto& entry : files::directory_iterator(dir))
        if (entry.path().filename() != ChainNameFromCommandLine() ||
            entry.is_symlink() || !entry.is_directory())
            throw std::runtime_error("Refusing a non-PQ data directory");
    for (const auto& entry : files::recursive_directory_iterator(dir))
        if (entry.is_symlink())
            throw std::runtime_error("Links are not allowed in the PQ data directory");

    std::set<unsigned> ports;
    const auto checkPort = [&ports](std::string_view value) {
        unsigned port{};
        const auto [end, err] = std::from_chars(value.data(), value.data()+value.size(), port);
        if (err != std::errc{} || end != value.data()+value.size() || port < 1024 ||
            port > 65535 || !ports.insert(port).second)
            throw std::runtime_error("Use distinct unprivileged ports for local PQ testing");
    };
    checkPort(gArgs.GetArg("-rpcport", load ? "39682" : fast ? "39672" : "39662"));
    const bool p2p = gArgs.IsArgSet("-port");
    // -pqlan requires a single literal interface and an explicit narrow
    // subnet. RPC stays on loopback. No DNS, wildcard or public interface.
    const bool lan = gArgs.IsArgSet("-pqlan");
    std::string host{"127.0.0.1"};
    CSubNet subnet;
    unsigned hostMask{};
    const auto reserved = [&hostMask](const CNetAddr& addr) {
        const auto part = addr.GetByte(0) & hostMask;
        return part == 0 || part == hostMask;
    };
    if (lan) {
        const std::string spec = gArgs.GetArg("-pqlan", "");
        const auto slash = spec.find('/');
        host = spec.substr(0, slash);
        const auto address = LookupNumeric(host.c_str());
        if (!p2p || gArgs.GetBoolArg("-pqfast", false) ||
            slash == std::string::npos || spec.size() != slash + 3 ||
            spec.find_first_not_of("0123456789", slash+1) != std::string::npos ||
            spec.substr(slash+1) < "24" || spec.substr(slash+1) > "30" ||
            !address.IsIPv4() || address.ToStringIP() != host ||
            !(address.IsRFC1918() || host == "127.0.0.1") ||
            !LookupSubNet(spec.c_str(), subnet) || !subnet.Match(address))
            throw std::runtime_error("Use -pqlan=private-IPv4/prefix (24..30) with -port，仅限封闭网有效接口");
        const auto prefix = std::stoul(spec.substr(slash + 1));
        hostMask = (1U << (32 - prefix)) - 1;
        if (reserved(address))
            throw std::runtime_error("-pqlan 不能绑定网段首地址或广播地址，请使用主机地址");
    }
    // The LAN prefix bounds configuration. Only named hosts are peers.
    std::set<std::string> peers;
    if (gArgs.IsArgSet("-pqpeer")) {
        if (!lan)
            throw std::runtime_error("-pqpeer requires -pqlan");
        for (const auto& ip : gArgs.GetArgs("-pqpeer")) {
            const auto peer = LookupNumeric(ip.c_str());
            if (!peer.IsIPv4() || peer.ToStringIP() != ip || !subnet.Match(peer) ||
                reserved(peer) || (ip == host && host != "127.0.0.1") ||
                !peers.insert(ip).second)
                throw std::runtime_error("Invalid -pqpeer: use distinct IPv4 hosts in the permitted subnet");
        }
    }
    if (p2p) {
        const auto port = gArgs.GetArg("-port", "");
        checkPort(port);
        gArgs.ForceSetArg("-bind", host + ":" + port);
    }
    if (gArgs.IsArgSet("-connect")) {
        for (const auto& peer : gArgs.GetArgs("-connect")) {
            const auto split = peer.find(':');
            const auto ip = peer.substr(0, split);
            const auto dest = LookupNumeric(ip.c_str());
            if (!p2p || split == std::string::npos || !dest.IsIPv4() ||
                dest.ToStringIP() != ip ||
                (lan ? !subnet.Match(dest) : ip != "127.0.0.1"))
                throw std::runtime_error("PQ peer outside permitted subnet");
            if (lan && reserved(dest))
                throw std::runtime_error("-connect 不能使用网段首地址或广播地址");
            if (lan && !peers.count(ip))
                throw std::runtime_error("-connect target must be listed in -pqpeer");
            const auto value = std::string_view{peer}.substr(split + 1);
            // Separate machines may legitimately use the same P2P port.
            if (ip == host)
                checkPort(value);
            else {
                unsigned n{};
                const auto [tail, err] = std::from_chars(value.data(), value.data()+value.size(), n);
                if (err != std::errc{} || tail != value.data()+value.size() || n < 1024 || n > 65535)
                    throw std::runtime_error("Invalid PQ peer port");
            }
        }
    } else {
        gArgs.ForceSetArg("-connect", "0");
    }

    if (lan && peers.empty())
        throw std::runtime_error("-pqlan requires at least one explicit -pqpeer");

    if (!fast && gArgs.GetArg("-pqgenesis", "").empty())
        throw std::runtime_error("Closed PQ v4 requires a mined -pqgenesis seal");
    // Pin an independently supplied identity before opening the data directory.
    // The loopback chains have fixed genesis blocks and may opt in for testing.
    if (!fast || gArgs.IsArgSet("-pqexpected")) {
        const auto expected = gArgs.GetArg("-pqexpected", "");
        if (expected.size() != 64 ||
            expected.find_first_not_of("0123456789abcdef") != std::string::npos)
            throw std::runtime_error("请用 -pqexpected 显式指定经独立核对的预期创世指纹（64 位小写十六进制）");
        const auto chain = CreateChainParams(ChainNameFromCommandLine());
        const auto& genesis = chain->GenesisBlock();
        const auto actual = genesis.GetHash().GetHex();
        if (actual != expected)
            throw std::runtime_error("创世指纹不一致，拒绝启动。本机=" + actual + " 预期=" + expected);
        // The pool checks the 24-hour deadline against actual chain height.
        // A restart must not assume that an existing chain is still at height 0.
        if (!fast && genesis.GetBlockTime() > GetTime())
            throw std::runtime_error("创世时间在未来，请等本机时钟自然追上，不要改系统时间或证明");
    }

    for (const auto* arg : {"-discover", "-dns", "-dnsseed", "-upnp", "-listenonion",
                            "-persistmempool", "-dsnotifylevel", "-maxgenesisgracefulperiod"})
        gArgs.ForceSetArg(arg, "0");
    gArgs.ForceSetBoolArg("-listen", p2p);
    gArgs.ForceSetBoolArg("-disablewallet", true);
    gArgs.ForceSetArg("-rpcbind", "127.0.0.1");
    gArgs.ForceSetArg("-rpcallowip", "127.0.0.1");
    gArgs.ForceSetArg("-maxconnections", p2p ? "16" : "0");
    gArgs.ForceSetArg("-maxconnectionsfromaddr", "8");
    // All isolated PQ peers must agree on the decimal byte limit.
    // The assembler retains its existing 1,000-byte headroom.
    constexpr auto blockBytes = "1000000000";
    gArgs.ForceSetArg("-excessiveblocksize", blockBytes);
    gArgs.ForceSetArg("-blockmaxsize", blockBytes);
    // Only the loopback load chain can fill this template with standard
    // transactions. Its output-heavy pool accounts for ~2.23x wire bytes.
    if (load)
        gArgs.ForceSetArg("-maxmempool", "2400"); // decimal MB; no disk spill
    gArgs.ForceSetArg("-maxtxsizepolicy", "1000000");
    gArgs.ForceSetArg("-maxstackmemoryusageconsensus", "100000000");
    // Isolated networks default to one smallest unit per byte. Explicit policy wins.
    gArgs.SoftSetArg("-minminingtxfee", "0.00001");
    gArgs.ForceSetBoolArg("-acceptnonstdtxn", true);
    gArgs.ForceSetBoolArg("-acceptnonstdoutputs", true);
    // Fail at startup if this host cannot load the required algorithm.
    auto* signature = EVP_SIGNATURE_fetch(nullptr, "ML-DSA-44", nullptr);
    if (!signature)
        throw std::runtime_error("OpenSSL ML-DSA-44 provider unavailable");
    EVP_SIGNATURE_free(signature);

    RPCServer::OnPreCommand([](const CRPCCommand& cmd) {
        // These legacy tools use EC keys and do not validate PQ authorization.
        static const std::set<std::string_view> disabled{
            "addnode", "verifyscript", "verifymessage", "signmessagewithprivkey",
            "createrawtransaction", "signrawtransaction", "validateaddress",
            "createmultisig", "generatetoaddress"};
        if (disabled.contains(cmd.name) || cmd.name.starts_with("set"))
            throw JSONRPCError(RPC_METHOD_NOT_FOUND, "Disabled on the isolated PQ network");
    });
}

void WaitForShutdown(boost::thread_group *threadGroup, const task::CCancellationToken& shutdownToken) {

    // Tell the main threads to shutdown.
    while (!shutdownToken.IsCanceled()) {
        MilliSleep(200); // NOLINT(cppcoreguidelines-avoid-magic-numbers)
    }
    if (threadGroup) {
        Interrupt(*threadGroup);
        threadGroup->join_all();
    }
}

//////////////////////////////////////////////////////////////////////////////
//
// Start
//
// NOLINTBEGIN(cppcoreguidelines-pro-bounds-pointer-arithmetic)
// NOLINTBEGIN(cppcoreguidelines-pro-type-vararg)
// NOLINTNEXTLINE(cppcoreguidelines-avoid-c-arrays)
bool AppInit(int argc, char *argv[]) {
    RenameThread("main");
    boost::thread_group threadGroup;
    CScheduler scheduler;

    // FIXME: Ideally, we'd like to build the config here, but that's currently
    // not possible as the whole application has too many global state. However,
    // this is a first step.
    auto& config = GlobalConfig::GetModifiableGlobalConfig();

    bool fRet = false;

    //
    // Parameters
    //
    // main()
    gArgs.ParseParameters(argc, argv);

    // Process help and version before taking care about datadir
    if (gArgs.IsArgSet("-?") || gArgs.IsArgSet("-h") ||
        gArgs.IsArgSet("-help") || gArgs.IsArgSet("-version")) {
        std::string strUsage = strprintf(_("%s"), _(PACKAGE_NAME)) +
                               " " + _("version") + " " + FormatFullVersion() +
                               "\n";

        if (gArgs.IsArgSet("-version")) {
            strUsage += FormatParagraph(LicenseInfo());
        } else {
            strUsage += "\n" + _("Usage:") + "\n" +
                        "  bitcoind [options]                     " +
                        strprintf(_("Start %s Daemon"), _(PACKAGE_NAME)) + "\n";

            strUsage += "\n" + HelpMessage(HMM_BITCOIND, config);
        }

        std::cout << strUsage << '\n';
        return true;
    }

    try
    {
        const bool pq = gArgs.IsArgSet("-xchainpq");
        if (!pq && (gArgs.IsArgSet("-pqpeercheckspersecond") || gArgs.IsArgSet("-pqfast") || gArgs.IsArgSet("-pqlan") || gArgs.IsArgSet("-pqpeer") ||
                    gArgs.IsArgSet("-pqbench8336") || gArgs.IsArgSet("-pqexpected") || gArgs.IsArgSet("-pqgenesis"))) {
            std::cerr << "PQ startup rejected: -xchainpq=1 is required\n";
            return false;
        }
        if (pq) {
            try {
                ConfigureIsolatedPQ(argc, argv);
            } catch (const std::exception& e) {
                // No data directory or chain has been selected for logging.
                std::cerr << "PQ startup rejected: " << e.what() << '\n';
                return false;
            }
        }
        if(!fs::is_directory(GetDataDir(false)))
        {
            std::ignore = fprintf(stderr,
                                  "Error: Specified data directory \"%s\" does not exist.\n",
                                  gArgs.GetArg("-datadir", "").c_str());
            return false;
        }

        try
        {
            if (!pq) {
                gArgs.ReadConfigFile(gArgs.GetArg("-conf", BITCOIN_CONF_FILENAME));
                if (gArgs.IsArgSet("-xchainpq") || gArgs.IsArgSet("-pqpeercheckspersecond") || gArgs.IsArgSet("-pqfast") || gArgs.IsArgSet("-pqlan") || gArgs.IsArgSet("-pqpeer") ||
                    gArgs.IsArgSet("-pqbench8336") || gArgs.IsArgSet("-pqexpected") || gArgs.IsArgSet("-pqgenesis"))
                    throw std::runtime_error("-xchainpq must be specified on the command line");
            }
        }
        catch(const std::exception& e)
        {
            std::cerr << "Error reading configuration file: " << e.what() << '\n';
            return false;
        }

        // Check for -testnet or -regtest parameter (Params() calls are only
        // valid after this clause)
        try
        {
            SelectParams(ChainNameFromCommandLine(), MagicBytesFromCommandLine());
        }
        catch(const std::exception& e)
        {
            std::cerr << "Error: " << e.what() << '\n';
            return false;
        }

        // Fill config with block size data
        config.SetDefaultBlockSizeParams(Params().GetDefaultBlockSizeParams());

        // maxstackmemoryusageconsensus and excessiveblocksize are required parameters
        if(!gArgs.IsArgSet("-maxstackmemoryusageconsensus") || !gArgs.IsArgSet("-excessiveblocksize"))
        {
            std::cerr << "Mandatory consensus parameter is not set. In order to "
                         "start bitcoind you must set the "
                         "following consensus parameters: "
                         "\"excessiveblocksize\" and "
                         "\"maxstackmemoryusageconsensus\". In order to start "
                         "bitcoind with no limits you can set "
                         "both of these parameters to 0 however it is strongly "
                         "recommended to ensure you understand "
                         "the implications of this setting.\n\n"
                         "For more information of how to choose these settings "
                         "safely for your use case refer to: "
                         "https://node.bitcoinsv.io/sv-node/installation/"
                         "sv-node/genesis-settings/";
            return false;
        }
        if (!gArgs.IsArgSet("-minminingtxfee"))
        {
            std::cerr << "Mandatory policy parameter is not set. In order to "
                         "start bitcoind you must set the "
                         "following policy parameters: \"minminingtxfee\"";
            return false;
        }

        // Command-line RPC
        bool fCommandLine = false;
        for (int i = 1; i < argc; i++)
            if (!IsSwitchChar(argv[i][0]) &&
                !boost::algorithm::istarts_with(argv[i], "bitcoin:"))
                fCommandLine = true;

        if(fCommandLine)
        {
            std::cerr << "Error: There is no RPC client functionality in "
                         "bitcoind anymore. Use the bitcoin-cli utility "
                         "instead.\n";
            exit(EXIT_FAILURE);
        }
        // -server defaults to true for bitcoind
        gArgs.SoftSetBoolArg("-server", true);
        // Set this early so that parameter interactions go to console
        InitLogging();
        InitParameterInteraction();
        if (!AppInitBasicSetup()) {
            // InitError will have been called with detailed error, which ends
            // up on console
            exit(1);
        }
        if (!AppInitParameterInteraction(config)) {
            // InitError will have been called with detailed error, which ends
            // up on console
            exit(1);
        }
        if (!AppInitSanityChecks()) {
            // InitError will have been called with detailed error, which ends
            // up on console
            exit(1);
        }
        if (gArgs.GetBoolArg("-daemon", false)) {
#if HAVE_DECL_DAEMON
            std::cout << "Bitcoin server starting\n";

            // Daemonize
            if (daemon(1, 0)) {
                // don't chdir (1), do close FDs (0)
                std::cerr << "Error: daemon() failed: " << strerror(errno) << '\n';
                return false;
            }
#else
            std::cerr << "Error: -daemon is not supported on this operating system\n";
            return false;
#endif // HAVE_DECL_DAEMON
        }

        fRet = AppInitMain(config, threadGroup, scheduler, GetShutdownToken());
    }
    catch(const std::exception& e)
    {
        PrintExceptionContinue(&e, "AppInit()");
    }
    catch(...)
    {
        PrintExceptionContinue(nullptr, "AppInit()");
    }
    GetAppInitCompleted().store(true);

    if (!fRet) {
        Interrupt(threadGroup);
        // threadGroup.join_all(); was left out intentionally here, because we
        // didn't re-test all of the startup-failure cases to make sure they
        // don't result in a hang due to some
        // thread-blocking-waiting-for-another-thread-during-startup case.
    } else {
        LogPrintf("Preload wait for shutdown\n");
        WaitForShutdown(&threadGroup, GetShutdownToken());
        LogPrintf("Preload wait for shutdown done\n");
    }
    LogPrintf("Checking Thread shutdown\n");
    Shutdown();

    return fRet;
}
// NOLINTEND(cppcoreguidelines-pro-type-vararg)
// NOLINTEND(cppcoreguidelines-pro-bounds-pointer-arithmetic)

int main(int argc, char *argv[]) { // NOLINT(bugprone-exception-escape)
    SetupEnvironment();

    // Connect bitcoind signal handlers
    noui_connect();

    return (AppInit(argc, argv) ? EXIT_SUCCESS : EXIT_FAILURE);
}
