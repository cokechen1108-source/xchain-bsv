"""Real daemon acceptance with signed transactions, negative blocks and rollback.
Use only an isolated xchain-labd with a new private directory.
"""
import json, os, tempfile
from pathlib import Path
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import localnet as net
from tx import (p2pk,lock,inspect,quota,account,pending,timed,escrow,sha,txid,Tx,
                Source,GENESIS,address,decode_address,hash256)
from pq import Key,verify
from light import Headers,ReleaseGate,proof
import identity

def expect_failure(fn):
    try: fn()
    except (ValueError, IndexError): return
    raise AssertionError('expected rejection')

class Lab:
    def __init__(self,node,peer,pk):
        self.rpc,self.peer=node,peer
        self.lock=lock(p2pk(pk))
        self.rows=[]
        self.headers=Headers()
        self.headers.add(bytes.fromhex(node('getblockheader',GENESIS,False)))
    def height(self): return self.rpc('getblockcount')
    def log(self,label,**kw):
        self.rows.append(dict(test=label,**kw))
        print(json.dumps(self.rows[-1],sort_keys=True),flush=True)
    def reward(self,h):
        return txid(net.coinbase(h,self.lock))
    def accept(self,wire,label):
        got=self.rpc('sendrawtransaction',wire.hex())
        assert got==txid(wire) and got in self.rpc('getrawmempool')
        self.log('pool-'+label,txid=got,candidate=self.height()+1)
    def bad(self,wire,reason,label,pool=True):
        rpc=self.rpc
        h,prev=net.tip(rpc)
        msg=''
        if pool:
            msg=rpc('sendrawtransaction',wire.hex(),expected_error='any')['message']
            if reason.startswith('xc-'): assert reason in msg,(label,reason,msg)
        _,data=net.block(h+1,prev,self.lock,[wire],bits=net.next_bits(rpc),tag=label.encode())
        rejected=rpc('submitblock',data)
        assert rejected and reason in rejected,(label,reason,rejected)
        assert (h,prev)==net.tip(rpc)
        self.log(label,candidate=h+1,block=rejected,pool=msg)
    def mine(self,*wires):
        h=self.height()+1
        digest,body=net.mine(self.rpc,self.lock,wires)
        assert self.peer('submitblock',body) is None
        assert self.peer('getbestblockhash')==digest[::-1].hex()
        self.headers.add(bytes.fromhex(body[:160]))
        assert self.headers.work==int(self.rpc('getblockchaininfo')['chainwork'],16)
        return digest[::-1].hex()
    def to(self,h):
        assert self.height()<=h
        while self.height()<h: self.mine()

def main():
    if not __debug__: raise RuntimeError('assertions required')
    daemon=Path(os.environ['XCHAIN_DAEMON'])
    root=Path(tempfile.mkdtemp(prefix='accept-'))
    keys=[Key() for _ in range(10)]
    buyer,seller,vendor,platform,delegate,spare,recovery,newday,newspare,newrecovery=keys
    own=p2pk(buyer.public)
    normal=lock(own)
    pay=p2pk(vendor.public)
    credit=lock(pay)
    plat=lock(p2pk(platform.public))
    old=account(buyer.public,spare.public,recovery.public,3)
    new=account(newday.public,newspare.public,newrecovery.public,3)
    wait=pending(old,new)
    assert decode_address(address(own))==normal
    expect_failure(lambda:decode_address('xctest2:'+address(own)[5:]))
    expect_failure(lambda:decode_address(address(own)[:-1]+('1' if address(own)[-1]=='0' else '0')))
    with net.running(daemon,root/'a') as rpc, net.running(daemon,root/'b') as peer:
        lab=Lab(rpc,peer,buyer.public)
        lab.to(99)
        src=Source(lab.reward(1),0,5000000000,own)
        height=101
        def allot(period,used): return quota(buyer.public,delegate.public,pay,10,10000,period,used,160)
        policy=inspect(buyer.public,0,101000,0,pay,100000)
        out_of_bounds=inspect(buyer.public,0,101000,1,pay,100000)
        time_lock=timed(buyer.public,104,3)
        def terms(n):
            return escrow(sha(bytes([n])),buyer.public,seller.public,platform.public,sha(secret),
                          9701,300,1000,sha(b'file'),sha(b'package'),vendor.public)
        secret=os.urandom(32)
        redeems=[policy,out_of_bounds,time_lock,allot(10,0),old,old,old,
                 terms(1),terms(2),terms(3),terms(4),own,own,own,own,own,own,own,own]
        outs=[(11001 if r[0]==2 else 101000,lock(r)) for r in redeems]
        outs.append((src.value-sum(x[0] for x in outs)-1000,normal))
        refs=[src.txid+':0']
        script,doc=identity.make_sample(expiry=101,inputs=refs)
        fund=Tx([src],outs,101,script[7:])
        first=fund.signed(buyer)
        lab.bad(first,'premature','reward-immature')
        lab.mine()
        msg=fund.message()
        sig=buyer.sign(msg)
        wr=fund.witness(0,buyer.public,sig)
        lab.bad(fund.wire([b'']),'xc-witness','no-signature')
        lab.bad(fund.wire([b'\x21'+bytes(33)]),'xc-witness','legacy-key')
        lab.bad(fund.wire([wr[:3]+b'\x02'+wr[4:]]),'xc-witness','unknown-algorithm')
        lab.bad(fund.wire([fund.witness(0,buyer.public,buyer.sign(msg.replace(b'local-v2',b'other-v2')))]),'xc-signature','network')
        lab.bad(Tx([src],outs,102,script[7:]).wire([wr]),'xc-signature','expiry-resign')
        lab.bad(Tx([src],[(101000,credit)]+outs[1:],101,script[7:]).wire([wr]),'xc-signature','payee-resign')
        lab.bad(Tx([replace(src,redeem=pay)],outs,101).signed(vendor),'xc-redeem','wrong-redeem')
        lab.bad(fund.signed(vendor),'xc-key','wrong-signer')
        lab.accept(first,'mature')
        parent=rpc('getbestblockhash')
        anchor=lab.mine(first)
        assert rpc('gettxout',src.txid,0) is None
        assert rpc('gettxout',txid(first),0)['scriptPubKey']['hex']==outs[0][1].hex()
        for node in [rpc,peer]:
            raw=bytes.fromhex(node('getblock',anchor,0))
            assert raw.endswith(first)
            obj=identity.parse_tx(raw[-len(first):])
            ix=identity.Index(origin=parent,height=100).supply(doc)
            assert ix.connect(anchor,parent,[obj])==['register']
            assert identity.verify_sample(script,doc,txid(first),101,refs)['identity']
        path=proof([lab.reward(101),txid(first)],1)
        def receipt(hdr,amount=101000,dest=outs[0][1],branch=path):
            return hdr.receipt(first,101,1,2,branch,0,amount,dest)
        assert receipt(lab.headers)==1
        expect_failure(lambda:receipt(lab.headers,amount=101001))
        expect_failure(lambda:receipt(lab.headers,dest=credit))
        expect_failure(lambda:receipt(lab.headers,branch=[bytes(32)]))
        expect_failure(lambda:Headers().add(bytes(80)))
        lab.log('funding-spv-xcai',height=101,txid=txid(first),index=ix.fingerprint())
        def s(i): return fund.output(first,i,redeems[i])
        def payment(i,target=credit,amount=100000,**kw):
            return Tx([s(i)],[(amount,target)],**kw)
        def valid(i,**kw): return payment(i,**kw).signed(buyer)
        lab.bad(valid(0,target=normal),'xc-output','inspect-wrong-lock')
        lab.bad(valid(0,amount=99999),'xc-output','inspect-wrong-amount')
        lab.bad(valid(1),'xc-output','inspect-index')
        lab.bad(Tx([s(11),s(0)],[(100000,credit),(100000,normal)]).signed(buyer),'xc-source','inspect-position')
        lab.bad(valid(2),'xc-time','script-too-early')
        # Quota payment, including fee, must preserve exactly one successor.
        def spend_q(i,delta,expire=109,window=10,used=None,target=credit):
            left=101000-delta
            successor=allot(window,delta if used is None else used)
            return Tx([s(i)],[(delta-1000,target),(left,lock(successor))],expire).signed(delegate,3)
        lab.bad(spend_q(3,10001,used=10000),'xc-quota-limit','quota-plus-one')
        lab.bad(spend_q(3,10000,used=0),'xc-quota-successor','quota-reset')
        lab.bad(spend_q(3,10000,expire=110),'xc-quota-scope','quota-cross')
        lab.bad(spend_q(3,10000,target=normal),'xc-quota-scope','quota-redirect')
        qa,qb=spend_q(3,10000),spend_q(3,9000)
        def race(w):
            try: return rpc('sendrawtransaction',w.hex())
            except AssertionError as e:
                if 'conflict' not in str(e).lower() and 'spent' not in str(e).lower(): raise
                return None
        with ThreadPoolExecutor(2) as pool: results=list(pool.map(race,[qa,qb]))
        assert sum(x is not None for x in results)==1 and len(rpc('getrawmempool'))==1
        q=qa if results[0] else qb
        amt=10000 if q==qa else 9000
        lab.log('quota-race',winner=txid(q),debit=amt)
        lab.bad(payment(4).signed(spare),'xc-roles','spare-alone')
        lab.bad(payment(4).signed(recovery),'xc-roles','recovery-alone')
        def apply(i,second=recovery,dest=lock(wait)):
            return payment(i,dest).signed(spare,5,sha(new),second)
        lab.bad(apply(4,second=buyer),'xc-cosign','bad-cosigner')
        lab.bad(apply(4,dest=credit),'xc-pending','recovery-redirect')
        req1,req2=apply(4),apply(5)
        once=valid(0)
        lab.accept(once,'inspect-valid')
        lab.mine(q,req1,req2,once,valid(6))
        srcq=Source(txid(q),1,101000-amt,allot(10,amt))
        lab.bad(Tx([srcq],[(2000,credit),(srcq.value-3000,lock(allot(10,10000)))],109).signed(delegate,3),'xc-quota-limit','quota-cumulative')
        def pending_tx(req,finish):
            source=Source(txid(req),0,100000,wait)
            return Tx([source],[(99000,lock(new if finish else old))]).signed(
                newday if finish else buyer,7 if finish else 6,new if finish else b'')
        advance=pending_tx(req2,True)
        abort=pending_tx(req1,False)
        lab.bad(advance,'xc-cancel','cannot-complete-at-s+1')
        lab.bad(valid(2),'xc-time','script-at-e-1')
        expires=valid(11,expiry=103)
        lab.accept(expires,'expiry-e')
        lab.mine()
        assert txid(expires) not in rpc('getrawmempool')
        lab.bad(expires,'xc-expired','expiry-e+1')
        lab.bad(advance,'xc-cancel','cannot-complete-at-s+2')
        lab.accept(abort,'cancel-s+2')
        lab.mine(abort,valid(2))
        lab.bad(pending_tx(req2,False),'xc-finish','cannot-cancel-at-s+3')
        lab.accept(advance,'finish-s+3')
        lab.mine(advance)
        after=Tx([Source(txid(advance),0,99000,new)],[(98000,credit)])
        lab.bad(after.signed(buyer),'xc-roles','old-daily-after-recovery')
        # Transaction-level absolute and relative locks.
        absolute=Tx([replace(s(12),sequence=0xfffffffe)],[(100000,credit)],locktime=106).signed(buyer)
        relative=Tx([replace(s(13),sequence=6)],[(100000,credit)]).signed(buyer)
        lab.bad(absolute,'nonfinal','absolute-too-early')
        lab.bad(relative,'nonfinal','relative-too-early')
        def claim(i,amounts=((9701,credit),(300,plat)),expiry=137,key=seller,token=secret):
            return Tx([s(i)],amounts,expiry).signed(key,1,token)
        def refund(i,dest=normal):
            return payment(i,dest,10001).signed(buyer,2)
        lab.bad(claim(7),'xc-claim-window','claim-h+5')
        lab.mine(after.signed(newday))
        lab.bad(claim(7,token=bytes(32)),'xc-claim-proof','wrong-secret')
        lab.bad(claim(7,key=vendor),'xc-claim-proof','wrong-claim-key')
        lab.bad(claim(7,expiry=0),'xc-claim-window','missing-expiry')
        lab.bad(claim(7,expiry=138),'xc-claim-expiry','excessive-expiry')
        for label,payments in [
            ('order',[(300,plat),(9701,credit)]),('missing',[(9701,credit)]),
            ('extra',[(9701,credit),(300,plat),(1,normal)]),('duplicate',[(9701,credit),(300,credit)]),
            ('plus-one',[(9702,credit),(300,plat)]),('fee',[(9700,credit),(300,plat)]),
            ('assistant',[(9701,lock(p2pk(seller.public))),(300,plat)])]:
            lab.bad(claim(7,payments),'xc-split','split-'+label)
        lab.bad(refund(7),'xc-refund','refund-too-early')
        c=claim(7)
        for wire,label in [(absolute,'absolute'),(relative,'relative'),(c,'claim-h+6')]: lab.accept(wire,label)
        lab.mine(absolute,relative,c)
        assert rpc('gettxout',txid(c),0)['scriptPubKey']['hex']==credit.hex()
        # One valid last-block claim, one independent refund and a race ending on withdrawal.
        lab.to(109)
        roll=Tx([srcq],[(9000,credit),(srcq.value-10000,lock(allot(11,10000)))],119).signed(delegate,3)
        lab.accept(roll,'new-quota-window')
        lab.mine(roll)
        end=Source(txid(roll),1,srcq.value-10000,allot(11,10000))
        revoke=Tx([end],[(end.value-1000,normal)]).signed(buyer,4)
        lab.accept(revoke,'revoke')
        lab.mine(revoke)
        lab.to(136)
        lab.bad(refund(8),'xc-refund','refund-h+36')
        last=claim(8)
        lab.accept(last,'claim-h+36')
        lab.mine(last)
        lab.bad(claim(9),'xc-expired','claim-h+37')
        lab.bad(refund(9,credit),'xc-refund','refund-redirect')
        ret=refund(9)
        lab.accept(ret,'refund-h+37')
        lab.mine(ret)
        assert rpc('gettxout',txid(ret),0)['scriptPubKey']['hex']==normal.hex()
        assert peer('gettxout',txid(ret),0)['value']==0.00010001
        lab.log('settlements',claim=txid(c),last_claim=txid(last),refund=txid(ret))
        # A real heavier sibling branch removes a previously confirmed payment.
        parent=rpc('getbestblockhash')
        a=valid(14,expiry=139)
        b=valid(14,target=normal,expiry=140)
        lost,raw=net.mine(rpc,normal,[a],tag=b'old')
        lab.headers.add(bytes.fromhex(raw[:160]))
        prior=proof([txid(net.coinbase(139,normal,tag=b'old')),txid(a)],1)
        assert lab.headers.receipt(a,139,1,2,prior,0,100000,credit)==1
        alternative=lab.headers.chain[:-1]
        for txs in [[b],[]]:
            _,raw=net.mine(peer,normal,txs,tag=b'new')
            alternative.append(bytes.fromhex(raw[:160]))
        lab.headers.prefer(alternative)
        expect_failure(lambda:lab.headers.receipt(a,139,1,2,prior,0,100000,credit))
        net.relay(peer,rpc)
        assert rpc('gettxout',txid(a),0) is None and rpc('gettxout',txid(b),0)
        lab.log('reorg',removed=lost[::-1].hex(),tip=rpc('getbestblockhash'),height=lab.height())
        end_tip=net.tip(rpc)
    with net.running(daemon,root/'a') as a,net.running(daemon,root/'b') as b:
        assert net.tip(a)==net.tip(b)==end_tip
    assert not ReleaseGate().approve('x',1,1,3)
    for value,expected in ((999,True),(1000,True),(1001,False)):
        assert ReleaseGate(1000).approve('x',value,1,3)==expected
    gate=ReleaseGate(1000)
    assert gate.approve('x',501,1,3) and not gate.approve('y',500,1,3)
    for args in ({'connected':False},{'conflict':True},{'now':3}):
        gate=ReleaseGate(1000)
        cfg=dict(now=1,valid_until=3); cfg.update(args)
        assert not gate.approve('x',1,**cfg) and not gate.approve('y',1,1,4)
    print(json.dumps(dict(complete=True,recorded_events=len(lab.rows),restart_height=end_tip[0],
                          release_gate='simulation-only',network=net.CHAIN)))
if __name__=='__main__': main()
