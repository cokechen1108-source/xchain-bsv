// xchain-local-v2: mandatory contextual template checks in addition to BSV Script.
// No opcode or spend on any other network is assigned these semantics.
#include "xchain/spend.h"
#include "coins.h"
#include "crypto/common.h"
#include "crypto/sha256.h"
#include "streams.h"
#include "protocol_era.h"
#include <openssl/evp.h>
#include <openssl/core_names.h>
#include <openssl/params.h>
#include <algorithm>
#include <array>
#include <limits>
#include <memory>
#include <span>
#include <vector>

namespace xchain::local {
namespace {
using Bytes = std::vector<uint8_t>;
using View = std::span<const uint8_t>;
using Hash = std::array<uint8_t,32>;
constexpr size_t PK = 1312, SIG = 2420;
bool fail(std::string& error, const char* reason) { error=reason; return false; }
Hash digest(View v) {
    Hash h{};
    CSHA256().Write(v.data(),v.size()).Finalize(h);
    return h;
}
bool equal(View a, View b) { return std::ranges::equal(a,b); }
bool isLock(const CScript& s) {
    return s.size()==35 && s[0]==32 && s[33]==OP_DROP && s[34]==OP_TRUE;
}
bool matches(const CTxOut& out, View target) {
    const auto& s=out.scriptPubKey;
    return isLock(s) && equal(View{s.data()+1,32},target);
}
Hash keyLock(View keyHash) {
    Bytes p{1};
    p.insert(p.end(),keyHash.begin(),keyHash.end());
    return digest(p);
}
bool getExpiry(const CTransaction& tx, uint32_t& expiry) {
    if(tx.vout.empty()) return false;
    const auto& last=tx.vout.back();
    const auto& s=last.scriptPubKey;
    if(last.nValue.GetSatoshis()!=0 || s.size()<7 || s.size()>65545 ||
       s[0]!=OP_FALSE || s[1]!=OP_RETURN) return false;
    auto it=s.begin()+2;
    opcodetype op{};
    Bytes data;
    if(!s.GetOp(it,op,data) || it!=s.end() || data.size()<4 ||
       (CScript{} << OP_FALSE << OP_RETURN << data)!=s) return false;
    expiry=ReadLE32(data.data());
    return true;
}
bool verify(View key, View sig, View msg) {
    if(key.size()!=PK || sig.size()!=SIG) return false;
    using Pctx = std::unique_ptr<EVP_PKEY_CTX,decltype(&EVP_PKEY_CTX_free)>;
    using Pkey = std::unique_ptr<EVP_PKEY,decltype(&EVP_PKEY_free)>;
    using Md = std::unique_ptr<EVP_MD_CTX,decltype(&EVP_MD_CTX_free)>;
    Pctx ctx(EVP_PKEY_CTX_new_from_name(nullptr,"ML-DSA-44",nullptr),EVP_PKEY_CTX_free);
    if(!ctx || EVP_PKEY_fromdata_init(ctx.get())!=1) return false;
    OSSL_PARAM params[] = {
        OSSL_PARAM_construct_octet_string(OSSL_PKEY_PARAM_PUB_KEY,
            const_cast<uint8_t*>(key.data()),key.size()),OSSL_PARAM_construct_end()};
    EVP_PKEY* raw=nullptr;
    if(EVP_PKEY_fromdata(ctx.get(),&raw,EVP_PKEY_PUBLIC_KEY,params)!=1) return false;
    Pkey pk(raw,EVP_PKEY_free);
    Md md(EVP_MD_CTX_new(),EVP_MD_CTX_free);
    return md && EVP_DigestVerifyInit_ex(md.get(),nullptr,nullptr,nullptr,nullptr,pk.get(),nullptr)==1 &&
        EVP_DigestVerify(md.get(),sig.data(),sig.size(),msg.data(),msg.size())==1;
}

// Read-only predicates. Every instruction has fixed byte widths and executes once.
// 01 input[i] amount and script commitment; 02 output[i] ditto;
// 03 input[i] outpoint; 04 minimum and maximum fee. All predicates must hold.
bool inspectView(const CTransaction& tx, const ICoinsViewCache& view,
                 View code, std::string& err) {
    if(code.empty() || code[0]==0 || code[0]>32) return fail(err,"xc-view-budget");
    const auto count=code[0];
    code=code.subspan(1);
    for(unsigned j=0;j<count;++j) {
        if(code.empty()) return fail(err,"xc-view-truncated");
        const auto op=code[0];
        if(op==4) {
            if(code.size()<17) return fail(err,"xc-view-truncated");
            uint64_t total=0;
            for(const auto& vin:tx.vin) {
                const auto coin=view.GetCoinWithScript(vin.prevout);
                if(!coin || coin->IsSpent()) return fail(err,"xc-view-input");
                total+=static_cast<uint64_t>(coin->GetAmount().GetSatoshis());
            }
            const auto out=static_cast<uint64_t>(tx.GetValueOut().GetSatoshis());
            if(total<out || total-out<ReadLE64(code.data()+1) ||
               total-out>ReadLE64(code.data()+9)) return fail(err,"xc-view-fee");
            code=code.subspan(17);
            continue;
        }
        if(op<1 || op>3 || code.size()<(op==3 ? 38u : 42u))
            return fail(err,"xc-view-instruction");
        const size_t n=code[1];
        if(op==3) {
            if(n>=tx.vin.size()) return fail(err,"xc-view-index");
            const auto& ref=tx.vin[n].prevout;
            if(!equal({ref.GetTxId().begin(),32},code.subspan(2,32)) ||
               ref.GetN()!=ReadLE32(code.data()+34)) return fail(err,"xc-view-outpoint");
            code=code.subspan(38);
            continue;
        }
        const auto match=[&](const CTxOut& out){
            return matches(out,code.subspan(10,32)) &&
                static_cast<uint64_t>(out.nValue.GetSatoshis())==ReadLE64(code.data()+2);
        };
        if(op==1) {
            if(n>=tx.vin.size()) return fail(err,"xc-view-index");
            const auto source=view.GetCoinWithScript(tx.vin[n].prevout);
            if(!source || source->IsSpent() || !match(source->GetTxOut()))
                return fail(err,"xc-view-input");
        } else if(n>=tx.vout.size()-1 || !match(tx.vout[n]))
            return fail(err,"xc-view-output");
        code=code.subspan(42);
    }
    if(!code.empty()) return fail(err,"xc-view-trailing");
    return true;
}

bool validAccount(View r) {
    return r.size()==101 && r[0]==6 && ReadLE32(r.data()+97) &&
        !equal(r.subspan(1,32),r.subspan(33,32)) &&
        !equal(r.subspan(1,32),r.subspan(65,32)) &&
        !equal(r.subspan(33,32),r.subspan(65,32));
}

bool order(const CTransaction& tx, View r, View pubHash, uint8_t mode, View secret,
           uint32_t expiry, int64_t age, uint64_t value, std::string& err) {
    // order, buyer, per-order seller, platform, secret hash, amounts, item fingerprints
    if(r.size()!=281 || tx.vin.size()!=1) return fail(err,"xc-order-format");
    const auto buyer=r.subspan(33,32), seller=r.subspan(65,32), platform=r.subspan(97,32);
    const auto a=ReadLE64(r.data()+161), b=ReadLE64(r.data()+169), fee=ReadLE64(r.data()+177);
    if(equal(buyer,seller) || equal(buyer,platform) || equal(buyer,r.subspan(249,32)) ||
       !a || !b || a>=value || b>value-a || fee!=value-a-b || equal(seller,platform) ||
       equal(seller,r.subspan(249,32)) || equal(platform,r.subspan(249,32)))
        return fail(err,"xc-order-value");
    if(mode==1) {
        if(age<6 || age>36 || !expiry)
            return fail(err,"xc-claim-window");
        if(!equal(pubHash,seller) || !equal(digest(secret),r.subspan(129,32)))
            return fail(err,"xc-claim-proof");
        if(tx.vout.size()!=3 || !matches(tx.vout[0],keyLock(r.subspan(249,32))) ||
           !matches(tx.vout[1],keyLock(platform)) ||
           tx.vout[0].nValue.GetSatoshis()!=static_cast<int64_t>(a) ||
           tx.vout[1].nValue.GetSatoshis()!=static_cast<int64_t>(b))
            return fail(err,"xc-split");
    } else if(mode==2) {
        if(age<37 || !equal(pubHash,buyer) || tx.vout.size()!=2 ||
           !matches(tx.vout[0],keyLock(buyer)) ||
           tx.vout[0].nValue.GetSatoshis()!=static_cast<int64_t>(a+b))
            return fail(err,"xc-refund");
    } else return fail(err,"xc-order-branch");
    return true;
}

// A quota is a single UTXO chain. The decrement includes the miner fee.
// owner / delegate / destination lock / interval / limit / window / spent / last height
bool quota(const CTransaction& tx, View r, View key, uint8_t mode, uint32_t height,
           uint32_t expiry, uint64_t value, std::string& err) {
    if(r.size()!=125 || tx.vin.size()!=1 || equal(r.subspan(1,32),r.subspan(33,32))) return fail(err,"xc-quota-format");
    if(mode==4) {
        if(!equal(key,r.subspan(1,32)) || tx.vout.size()!=2 ||
            !matches(tx.vout[0],keyLock(key))) return fail(err,"xc-quota-revoke");
        return true;
    }
    const auto interval=ReadLE32(r.data()+97), last=ReadLE32(r.data()+121);
    const auto limit=ReadLE64(r.data()+101);
    if(mode!=3 || !equal(key,r.subspan(33,32)) || !interval || expiry<height ||
       expiry>last || expiry/interval!=height/interval || tx.vout.size()<2 ||
       tx.vout.size()>3 || !matches(tx.vout[0],r.subspan(65,32)))
        return fail(err,"xc-quota-scope");
    const auto period=height/interval, prior=ReadLE32(r.data()+109);
    const auto used=prior==period ? ReadLE64(r.data()+113) : uint64_t{0};
    const auto left=tx.vout.size()==3 ? static_cast<uint64_t>(tx.vout[1].nValue.GetSatoshis()) : 0;
    if(period<prior || left>=value || used>limit || value-left>limit-used)
        return fail(err,"xc-quota-limit");
    if(left) {
        Bytes next(r.begin(),r.end());
        WriteLE32(next.data()+109,period);
        WriteLE64(next.data()+113,used+value-left);
        if(!matches(tx.vout[1],digest(next))) return fail(err,"xc-quota-successor");
    }
    return true;
}
} // namespace

bool CheckShape(const CTransaction& tx,int height,std::string& err) {
    if(tx.IsCoinBase()) {
        if(tx.vout.size()!=1 || !isLock(tx.vout.front().scriptPubKey))
            return fail(err,"xc-coinbase");
        return true;
    }
    if(tx.nVersion!=2 || tx.vin.empty() || tx.vin.size()>64 ||
       tx.vout.size()<2 || tx.vout.size()>129) return fail(err,"xc-shape");
    uint32_t expiry{};
    if(!getExpiry(tx,expiry)) return fail(err,"xc-envelope");
    if(expiry && int64_t{height}>expiry) return fail(err,"xc-expired");
    for(size_t i=0;i+1<tx.vout.size();++i)
        if(!isLock(tx.vout[i].scriptPubKey) || tx.vout[i].nValue.GetSatoshis()<=0)
            return fail(err,"xc-lock");
    return true;
}

bool CheckSpend(const CTransaction& tx,const ICoinsViewCache& view,int height,std::string& err) {
    if(!CheckShape(tx,height,err)) return false;
    if(tx.IsCoinBase()) return true;
    uint32_t expiry{};
    if(!getExpiry(tx,expiry)) return fail(err,"xc-envelope");
    CMutableTransaction stripped(tx);
    for(auto& in:stripped.vin) in.scriptSig.clear();
    CDataStream wire(SER_NETWORK,0);
    wire << stripped;
    const auto id=digest({reinterpret_cast<const uint8_t*>(wire.data()),wire.size()});
    for(size_t i=0;i<tx.vin.size();++i) {
        const auto& in=tx.vin[i];
        const auto coin=view.GetCoinWithScript(in.prevout);
        if(!coin || coin->IsSpent()) return fail(err,"xc-missing");
        const auto value=coin->GetAmount().GetSatoshis();
        const auto sourceHeight=coin->GetHeight()==MEMPOOL_HEIGHT ? height : coin->GetHeight();
        const int64_t age=int64_t{height}-sourceHeight;
        if(age<0 || value<=0) return fail(err,"xc-source-height");
        const auto& s=in.scriptSig;
        auto it=s.begin();
        opcodetype op{};
        Bytes witness;
        if(s.size()>8192 || !s.GetOp(it,op,witness) || it!=s.end() ||
           witness.size()<4+PK+SIG || witness[0]!=1 || CScript{witness}!=s)
            return fail(err,"xc-witness");
        const uint8_t mode=witness[1];
        const size_t n=ReadLE16(witness.data()+2);
        const size_t proofSize=(mode==1 || mode==5) ? 32 : (mode==7 ? 101 : 0);
        const size_t extra=mode==5 ? PK+SIG : 0;
        if(!n || witness.size()!=4+n+PK+SIG+proofSize+extra)
            return fail(err,"xc-witness-length");
        View w(witness);
        const auto r=w.subspan(4,n), pub=w.subspan(4+n,PK),
                   sig=w.subspan(4+n+PK,SIG), secret=w.subspan(4+n+PK+SIG,proofSize);
        const auto commitment=digest(r), key=digest(pub);
        if(!matches(coin->GetTxOut(),commitment)) return fail(err,"xc-redeem");
        constexpr char domain[]="XCHAIN-xchain-local-v2-tx";
        Bytes msg(domain,domain+sizeof(domain)); // including the terminating NUL
        msg.insert(msg.end(),id.begin(),id.end());
        const auto pos=msg.size();
        msg.resize(pos+12);
        WriteLE32(msg.data()+pos,static_cast<uint32_t>(i));
        WriteLE64(msg.data()+pos+4,static_cast<uint64_t>(value));
        msg.insert(msg.end(),commitment.begin(),commitment.end());
        msg.push_back(mode);
        msg.insert(msg.end(),secret.begin(),secret.end());
        if(!verify(pub,sig,msg)) return fail(err,"xc-signature");
        switch(r[0]) {
        case 1:
            if(mode || n!=33 || !equal(r.subspan(1),key)) return fail(err,"xc-key");
            break;
        case 2:
            if(mode==1 && int64_t{expiry}>int64_t{sourceHeight}+36)
                return fail(err,"xc-claim-expiry");
            if(!order(tx,r,key,mode,secret,expiry,age,value,err)) return false;
            break;
        case 3:
            if(mode || n!=41 || !equal(r.subspan(1,32),key) ||
               int64_t{height}<ReadLE32(r.data()+33) || age<ReadLE32(r.data()+37))
                return fail(err,"xc-time");
            break;
        case 4:
            if(!quota(tx,r,key,mode,static_cast<uint32_t>(height),expiry,value,err)) return false;
            break;
        case 5: { // bounded introspection: source position/value and specified output lock/value
            if(mode || n!=83 || !equal(r.subspan(1,32),key) || i!=r[33] ||
               ReadLE64(r.data()+34)!=static_cast<uint64_t>(value))
                return fail(err,"xc-source");
            const size_t idx=r[42];
            if(idx>=tx.vout.size()-1 || !matches(tx.vout[idx],r.subspan(43,32)) ||
               ReadLE64(r.data()+75)!=static_cast<uint64_t>(tx.vout[idx].nValue.GetSatoshis()))
                return fail(err,"xc-output");
            break;
        }
        case 6: {
            if(!validAccount(r))
                return fail(err,"xc-account");
            if(mode==0 && equal(key,r.subspan(1,32))) break;
            if(mode!=5 || tx.vin.size()!=1 || tx.vout.size()!=2 ||
               !equal(key,r.subspan(33,32)) || equal(secret,commitment))
                return fail(err,"xc-roles");
            const auto recovery=w.subspan(w.size()-PK-SIG,PK);
            if(!equal(digest(recovery),r.subspan(65,32)) || !verify(recovery,w.last(SIG),msg))
                return fail(err,"xc-cosign");
            Bytes pending{7};
            pending.insert(pending.end(),r.begin()+1,r.begin()+33);
            pending.insert(pending.end(),commitment.begin(),commitment.end());
            pending.insert(pending.end(),secret.begin(),secret.end());
            pending.insert(pending.end(),r.begin()+97,r.end());
            if(!matches(tx.vout[0],digest(pending)) || tx.vout[0].nValue.GetSatoshis()<value-1000)
                return fail(err,"xc-pending");
            break;
        }
        case 7: {
            if(n!=101 || tx.vin.size()!=1 || tx.vout.size()!=2 || !ReadLE32(r.data()+97) ||
               tx.vout[0].nValue.GetSatoshis()<value-1000) return fail(err,"xc-recovery");
            if(age<ReadLE32(r.data()+97)) {
                if(mode!=6 || !equal(key,r.subspan(1,32)) || !matches(tx.vout[0],r.subspan(33,32)))
                    return fail(err,"xc-cancel");
            } else {
                if(mode!=7 || !validAccount(secret) || !equal(key,secret.subspan(1,32)) ||
                   !equal(digest(secret),r.subspan(65,32)) || !matches(tx.vout[0],r.subspan(65,32)))
                    return fail(err,"xc-finish");
            }
            break;
        }
        case 8:
            if(mode || n<34 || !equal(key,r.subspan(1,32))) return fail(err,"xc-view-key");
            if(!inspectView(tx,view,r.subspan(33),err)) return false;
            break;
        default: return fail(err,"xc-template");
        }
    }
    return true;
}
} // namespace xchain::local
