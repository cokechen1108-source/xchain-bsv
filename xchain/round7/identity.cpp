// Read parameters from the same libraries as the release node, without selecting a chain.
#include "chainparams.h"
#include "streams.h"
#include "utilstrencodings.h"
#include <iostream>

int main() {
    for (const auto& id : {CBaseChainParams::XCHAIN_PQ, CBaseChainParams::XCHAIN_FAST,
                           CBaseChainParams::XCHAIN_LOAD}) {
        const auto base = CreateBaseChainParams(id);
        const auto params = CreateChainParams(id);
        const auto& genesis = params->GenesisBlock();
        const auto& rules = params->GetConsensus();
        CDataStream stream(SER_NETWORK, PROTOCOL_VERSION);
        stream << genesis.GetBlockHeader();
        if (rules.hashGenesisBlock != genesis.GetHash()) return 1;
        std::cout << params->NetworkIDString() << '\t' << base->DataDir()
                  << '\t' << params->GetDefaultPort() << '\t' << base->RPCPort()
                  << '\t' << HexStr(params->NetMagic()) << '\t' << HexStr(params->DiskMagic())
                  << '\t' << HexStr(stream.begin(), stream.end())
                  << '\t' << (id == CBaseChainParams::XCHAIN_PQ ? "unsealed" : genesis.GetHash().GetHex())
                  << '\t' << rules.chronicleHeight << '\t' << rules.coinbaseMaturity
                  << '\t' << rules.nPowTargetSpacing << '\t' << rules.daaHeight << '\n';
    }
}
