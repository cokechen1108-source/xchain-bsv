"""Whether ordinary outputs can enter the PQ chain and be spent. Loopback test coins only."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'m1'))
from accept import (CHAIN,FIRST_REWARD,REWARD,Key,block,coinbase,double,keylock,mine,
                    node,ports,signed_tx,txid,wait,wait_tip)


def exercise(directory,daemon):
    assert CHAIN=='xchain-pq-fast-v4'
    p,q=ports(2)
    with closing(Key()) as owner,node(daemon,directory/'a',p) as a,node(daemon,directory/'b',q,p) as b:
        lock=keylock(owner)
        wait(lambda:a('getconnectioncount')==b('getconnectioncount')==1,'connected')
        def empty(height):
            assert all(peer('getblockcount')==height for peer in (a,b))
            sizes=[len(peer('getrawmempool')) for peer in (a,b)]
            assert sizes==[0,0]
            return sizes[0]
        start=empty(0)
        wait_tip((a,b),mine(a,lock))
        after=empty(1)
        for _ in range(1,FIRST_REWARD+499):
            tip=mine(a,lock)
        wait_tip((a,b),tip)
        coin=double(coinbase(FIRST_REWARD,lock))
        # OP_1 and OP_3 OP_2MUL OP_6 OP_EQUAL. Both would return true in a
        # standalone post-Chronicle interpreter with an empty unlocking script.
        dests=[b'\x51',b'\x53\x8d\x56\x87']
        amount=(REWARD-10000)//2
        parent=signed_tx(owner,[(coin,0,REWARD)],[(amount,script) for script in dests])
        assert parent[:4]==b'\x01\0\0\0'
        rejected=a('sendrawtransaction',parent.hex(),reject=True)
        assert 'pq-nonstandard-output' in rejected['message'],rejected
        tip=mine(a,lock,[parent])
        wait_tip((a,b),tip)
        assert a('getblockcount')==FIRST_REWARD+500
        rows=[]
        for i,script in enumerate(dests):
            assert all(n('gettxout',txid(parent),i,False)['scriptPubKey']['hex']==script.hex()
                       for n in (a,b))
            # Empty scriptSig is the expected ordinary-script solution, not a PQ key pair.
            spend=signed_tx(owner,[(double(parent),i,amount)],[(amount-1000,lock)],
                            source_lock=script,edit=lambda sig,pub:b'')
            error=a('sendrawtransaction',spend.hex(),reject=True)
            assert 'pq-key-lock' in error['message'],error
            height=a('getblockcount')+1
            _,attempt=block(height,tip,lock,[spend],tag=bytes([i]))
            result=a('submitblock',attempt.hex())
            assert result=='pq-key-lock',result
            for peer in (a,b):
                assert peer('getbestblockhash')==tip and peer('gettxout',txid(parent),i,False)
            rows.append(dict(lock_hex=script.hex(),created_in_block=True,peers=2,
                             pool_spend=error['message'],block_spend=result,unchanged_tip=True))
        return dict(daemon_sha256=sha256(daemon.read_bytes()).hexdigest(),network=CHAIN,
                    empty_pool_peers=2,mempool_at_height_0=start,mempool_at_height_1=after,clearing_observed=None,
                    parent_pool_rejection=rejected['message'],parent_txid=txid(parent),
                    parent_height=a('getblockcount'),tip=tip,outputs=rows,passed=True)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('enable test assertions')
    parser=argparse.ArgumentParser()
    parser.add_argument('--daemon',type=Path,required=True)
    parser.add_argument('--scratch',type=Path,required=True)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scratch) as d:
        print(json.dumps(exercise(Path(d),args.daemon.resolve()),indent=2))
