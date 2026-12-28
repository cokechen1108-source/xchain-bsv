"""Exercise full quota exhaustion, reserved change, reversal and a competing revocation."""
import os,tempfile
from pathlib import Path
import localnet as net
from pq import Key
from tx import Source,Tx,p2pk,quota,lock,txid

def main():
    owner,delegate,payee=Key(),Key(),Key()
    fund,recipient=p2pk(owner.public),p2pk(payee.public)
    normal,dest=lock(fund),lock(recipient)
    def policy(used,period=1):
        return quota(owner.public,delegate.public,recipient,100,10000,period,used,150)
    root=Path(tempfile.mkdtemp(prefix='quota-'))
    with net.running(os.environ['XCHAIN_DAEMON'],root/'a') as a,net.running(os.environ['XCHAIN_DAEMON'],root/'b') as b:
        for _ in range(100): net.mine(a,normal)
        source=Source(txid(net.coinbase(1,normal)),0,5000000000,fund)
        balance=policy(0)
        tx=Tx([source],[(10000,lock(balance)),(20000,lock(balance)),(4999969000,normal)])
        wire=tx.signed(owner)
        net.mine(a,normal,[wire])
        net.relay(a,b)
        full,partial=[tx.output(wire,i,balance) for i in range(2)]
        exhaust=Tx([full],[(9000,dest)],150).signed(delegate,3)
        valid=Tx([partial],[(9000,dest),(10000,lock(policy(10000)))],150).signed(delegate,3)
        invalid=[
          (Tx([partial],[(9000,dest),(5000,lock(policy(10000))),(5000,normal)],150).signed(delegate,3),'xc-quota-scope'),
          (Tx([partial],[(9000,dest),(10000,normal)],150).signed(delegate,3),'xc-quota-successor'),
          (Tx([partial],[(9000,dest),(10000,lock(policy(10000)))],151).signed(delegate,3),'xc-quota-scope'),
          (Tx([full],[(9000,dest)],150).signed(owner,3),'xc-quota-scope')]
        for w,reason in invalid:
            assert reason in a('sendrawtransaction',w.hex(),expected_error='any')['message']
        for w in [exhaust,valid]: assert a('sendrawtransaction',w.hex())==txid(w)
        net.mine(a,normal,[exhaust,valid])
        assert a('gettxout',txid(exhaust),1,False) is None
        assert a('gettxout',txid(valid),1,False)['scriptPubKey']['hex']==lock(policy(10000)).hex()
        revokes=[Tx([s],[(s.value-1000,normal)]).signed(owner,4) for s in (full,partial)]
        net.mine(b,normal,revokes)
        net.mine(b,normal)
        net.relay(b,a)
        assert net.tip(a)==net.tip(b)
        for node in (a,b):
            for w in [exhaust,valid]:
                assert node('gettxout',txid(w),0,False) is None
                assert txid(w) not in node('getrawmempool')
            for w in revokes: assert node('gettxout',txid(w),0,False)
        print('PASS independent allowances, fee-inclusive equality, exhaustion, invalid successors and revocation after fork')
if __name__=='__main__': main()
