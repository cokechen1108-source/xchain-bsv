// Validation for xchain-local-v2 only.
#pragma once
#include <string>
class CTransaction;
class ICoinsViewCache;
namespace xchain::local {
bool CheckShape(const CTransaction&, int height, std::string& error);
bool CheckSpend(const CTransaction&, const ICoinsViewCache&, int height, std::string& error);
}
