"""Check identical decisions on serial/parallel validators and across a reorganization."""
import json,os,tempfile
from pathlib import Path
import localnet as net
from pq import Key
from tx import *  # wire helpers only

def main():
    root=Path(tempfile.mkdtemp(prefix='view-'))
    daemon=os.environ['XCHAIN_DAEMON']
    key,merchant=Key(),Key()
    a,b=p2pk(key.public),p2pk(merchant.public)
    la,lb=lock(a),lock(b)
    with net.running(daemon,root/'multi') as x,net.running(daemon,root/'serial',serial=True) as y:
        def connect(*txs):
            h,prev=net.tip(x)
            candidate,wire=net.block(h+1,prev,la,txs,bits=net.next_bits(x))
            for node in (x,y):
                res=node('submitblock',wire)
                assert res is None and net.tip(node)==(h+1,candidate),res
            return candidate[::-1].hex()
        def reject(raw,reason):
            h,prev=net.tip(x)
            _,wire=net.block(h+1,prev,la,[raw],bits=net.next_bits(x))
            for node in (x,y):
                err=node('sendrawtransaction',raw.hex(),expected_error='any')
                assert reason in err['message'],err
                assert node('submitblock',wire)==reason
                assert net.tip(node)==(h,prev)
            print('PASS both validators rejected',reason)
        for _ in range(101): connect()
        def source(h): return Source(txid(net.coinbase(h,la)),0,5000000000,a)
        # Anchor to a distinct real outpoint. Each faulty case is re-signed.
        extra=source(2)
        rules=[('input',1,extra.value,a),('outpoint',1,extra),('output',0,10000,b),('fee',1000,1000)]
        program=view_lock(key.public,rules)
        oob=view_lock(key.public,[('input',2,extra.value,a)])
        too_many=b'\x08'+sha(key.public)+b'\x21'+(b'\x04'+u64(1)+u64(2))*33
        schedule=timed(key.public,0,3)
        fund=Tx([source(1)],[(20000,lock(r)) for r in [program,oob,too_many,schedule]]+[(10000,la)]*26)
        raw=fund.signed(key)
        connect(raw)
        ref=fund.output(raw,0,program)
        aux=fund.output(raw,4,a)
        outs=[(10000,lb),(5000009000,la)]
        def spend(first=ref,second=extra,payments=outs):
            return Tx([first,second],payments).signed(key)
        reject(spend(payments=list(reversed(outs))),'xc-view-output')
        reject(spend(payments=[(10000,la),outs[1]]),'xc-view-output')
        reject(spend(payments=[(10000,lb),(5000008999,la)]),'xc-view-fee')
        reject(spend(second=aux,payments=[(10000,lb),(19000,la)]),'xc-view-input')
        reject(spend(second=source(3)),'xc-view-outpoint')
        reject(spend(first=fund.output(raw,1,oob)),'xc-view-index')
        reject(spend(first=fund.output(raw,2,too_many)),'xc-view-budget')
        good=spend()
        for node in (x,y): assert node('sendrawtransaction',good.hex())==txid(good)
        adjacent=[Tx([fund.output(raw,i,a)],[(9000,lb)]).signed(key) for i in range(5,29)]
        connect(good,*adjacent)
        # Sources now at 102, spend valid at 105. Roll back to candidate 104.
        adjacent_tip=connect()
        timed_spend=Tx([fund.output(raw,3,schedule)],[(19000,lb)],expiry=105).signed(key)
        for node in (x,y):
            assert node('sendrawtransaction',timed_spend.hex())==txid(timed_spend)
            node('invalidateblock',adjacent_tip)
            assert txid(timed_spend) not in node('getrawmempool')
        reject(timed_spend,'xc-time')
        for node in (x,y):
            node('reconsiderblock',adjacent_tip)
            assert node('getblockcount')==104
        # Expiry E-1, E, E+1 and rewind to E.
        early=Tx([aux],[(9000,lb)],expiry=106).signed(key)
        for node in (x,y): assert node('sendrawtransaction',early.hex())==txid(early)
        connect(timed_spend)
        assert all(txid(early) in node('getrawmempool') for node in (x,y))
        mark=connect()
        reject(early,'xc-expired')
        for node in (x,y):
            node('invalidateblock',mark)
            assert node('sendrawtransaction',early.hex())==txid(early)
        connect(early)
        print('PASS accepted 25 independent spends, rollback of age and expiry, tip',net.tip(x)[0])
if __name__=='__main__': main()
