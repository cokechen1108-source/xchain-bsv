"""Two local processes, three independent sealed envelopes and one on-chain spend.
Only the opaque test fixtures and synthetic credentials cross an anonymous pipe.
"""
import multiprocessing as mp
import os
import tempfile
from pathlib import Path
from cryptography.exceptions import InvalidTag
import localnet as net
from tx import account, address, lock, p2pk, Source, Tx, sha, txid
from pq import Key
from wallet import ordinary, seal, restore, ROLES

def receiver(pipe):
    with pipe:
        sealed,passwords,ids,source,amount,recipient=pipe.recv()
        restored=[restore(blob,r,p,k) for blob,r,p,k in zip(sealed,ROLES,passwords,ids)]
        redeem=account(*(k.public for k in restored),5)
        if source.redeem!=redeem: raise ValueError('wrong account lock')
        spend=Tx([source],[(amount-1000,recipient)])
        pipe.send((sha(redeem),spend.signed(restored[0])))

def denied(fn):
    try: fn()
    except (InvalidTag,ValueError): return
    raise AssertionError('missing rejection')

def main():
    seeds=[os.urandom(32) for _ in ROLES]
    pw=[os.urandom(32) for _ in ROLES]
    sealed=[seal(s,r,p) for s,r,p in zip(seeds,ROLES,pw)]
    keys=[Key(s) for s in seeds]
    ids=[sha(k.public) for k in keys]
    redeem=account(*(k.public for k in keys),5)
    del seeds,keys
    x=sealed[0]
    denied(lambda:restore(x,'daily',pw[1],ids[0]))
    denied(lambda:restore(x,'spare',pw[0],ids[0]))
    denied(lambda:restore(x.replace(b'local-v2',b'local-v1'),'daily',pw[0],ids[0]))
    denied(lambda:restore(x[:-1]+bytes([x[-1]^1]),'daily',pw[0],ids[0]))
    denied(lambda:restore(x,'daily',pw[0],ids[1]))
    payer=Key()
    mine=p2pk(payer.public)
    home=lock(mine)
    payout=lock(redeem)
    daemon=os.environ['XCHAIN_DAEMON']
    work=Path(tempfile.mkdtemp(prefix='backup-'))
    with net.running(daemon,work/'source') as a,net.running(daemon,work/'restored') as b:
        for _ in range(100): net.mine(a,home)
        source=Source(txid(net.coinbase(1,home)),0,5000000000,mine)
        funds=100000
        dest=address(redeem)
        change=source.value-funds-1000
        txn=Tx([source],[(funds,payout),(change,home)],105)
        ordinary(txn,payer.public,dest,funds,1000,105)
        for outputs in [[(funds,payout),(change,payout)],[(funds,payout),(change-1,home),(1,payout)]]:
            denied(lambda:ordinary(Tx([source],outputs,105),payer.public,dest,funds,1000,105))
        denied(lambda:ordinary(txn,payer.public,'xctest2:'+dest[5:],funds,1000,105))
        wire=txn.signed(payer)
        net.mine(a,home,[wire])
        net.relay(a,b)
        selected=txn.output(wire,0,redeem)
        coin=b('gettxout',selected.txid,0)
        assert coin['scriptPubKey']['hex']==payout.hex() and round(coin['value']*100000000)==funds
        ctx=mp.get_context('spawn')
        parent,child=ctx.Pipe()
        worker=ctx.Process(target=receiver,args=(child,))
        worker.start()
        child.close()
        try:
            parent.send((sealed,pw,ids,selected,funds,home))
            assert parent.poll(30)
            commitment,spend=parent.recv()
            assert commitment==sha(redeem)
        finally:
            parent.close()
            worker.join(timeout=10)
            if worker.is_alive():
                worker.terminate()
                worker.join()
        assert worker.exitcode==0
        assert b('sendrawtransaction',spend.hex())==txid(spend)
        net.mine(b,home,[spend])
        net.relay(b,a)
        for rpc in (a,b):
            assert rpc('gettxout',selected.txid,0) is None
            assert round(rpc('gettxout',txid(spend),0)['value']*100000000)==funds-1000
        print('PASS sealed roles, 5 restore rejections, 3 ordinary quote rejections, fresh process, two nodes, restored 100000, spent 99000 + 1000 fee',txid(spend))
if __name__=='__main__': main()
