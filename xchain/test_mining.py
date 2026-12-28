"""Exercise worker shares, actual block submissions and independent wallet receipt checks."""
import json,os,tempfile
from pathlib import Path
from pq import Key
from pool import Pool,simulate_worker
from tx import GENESIS,Source,Tx,p2pk,lock,sha,txid,escrow
from light import Headers,proof
import localnet as net

def reject(fn,reason):
    try: fn()
    except ValueError as err:
        assert reason in str(err),str(err)
        return
    raise AssertionError('missing rejection '+reason)

def main():
    root=Path(tempfile.mkdtemp(prefix='mining-'))
    buyer,agent,platform,vendor=[Key() for _ in range(4)]
    mine_to=p2pk(buyer.public)
    payout=lock(mine_to)
    daemon=os.environ['XCHAIN_DAEMON']
    with net.running(daemon,root/'pool') as main,net.running(daemon,root/'receiver') as recv:
        p=Pool(main,payout)
        p.connect()
        j=p.issue()
        p.disconnect()
        reject(lambda:p.submit(j.token,0),'stale session')
        p.connect()
        headers=Headers()
        headers.add(bytes.fromhex(recv('getblockheader',GENESIS,False)))
        def confirm(label,txs):
            for raw in txs: assert main('sendrawtransaction',raw.hex())==txid(raw)
            job=p.issue(txs)
            reject(lambda:p.submit(job.token,simulate_worker(job,'invalid')),'not a share')
            share=simulate_worker(job,'share')
            assert p.submit(job.token,share)==('share',None)
            reject(lambda:p.submit(job.token,share),'duplicate')
            block_nonce=simulate_worker(job,'block')
            result,block=p.submit(job.token,block_nonce)
            assert result=='block' and recv('submitblock',block.hex()) is None
            assert net.tip(main)==net.tip(recv)
            headers.add(block[:80])
            assert headers.work==int(recv('getblockchaininfo')['chainwork'],16)
            reward=net.coinbase(job.height,payout,tag=job.token.to_bytes(4,'little'))
            ids=[txid(w) for w in [reward,*txs]]
            assert headers.receipt(reward,job.height,0,len(ids),proof(ids,0),0,5000000000,payout)==1
            assert recv('gettxout',ids[0],0)['scriptPubKey']['hex']==payout.hex()
            print(json.dumps(dict(template=label,height=job.height,job=job.token,share=share,
                    nonce=block_nonce,hash=txid(block[:80]),work=headers.work,transactions=len(txs))))
            return ids[0]
        first=confirm('empty',[])
        old=p.issue()
        for _ in range(100):
            _,raw=net.mine(main,payout)
            headers.add(bytes.fromhex(raw[:160]))
        reject(lambda:p.submit(old.token,0),'stale tip')
        net.relay(main,recv)
        ordinary=Tx([Source(first,0,5000000000,mine_to)],[(1000000,payout),(1000000,payout),
            (1000000,payout),(4996999000,payout)])
        initial=ordinary.signed(buyer)
        reject(lambda:p.issue([initial]),'unaccepted')
        confirm('ordinary',[initial])
        def order(i):
            terms=escrow(sha(bytes([i])),buyer.public,agent.public,platform.public,
                sha(os.urandom(32)),9701,300,1000,sha(b'file'),sha(b'pack'),vendor.public)
            return Tx([ordinary.output(initial,i,mine_to)],[(11001,lock(terms)),(987999,payout)]).signed(buyer)
        confirm('escrow',[order(0)])
        mixed=Tx([ordinary.output(initial,1,mine_to)],[(999000,lock(p2pk(vendor.public)))]).signed(buyer)
        confirm('mixed',[mixed,order(2)])
        print('PASS simulated worker and pool, stale job, disconnection, two daemon instances, verified reward proof')
if __name__=='__main__': main()
