"""Active-branch checks with two real local nodes, controlled propagation, no transfers."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
from xchain.m2 import sdk as pq
from xchain.m3.index import Index
from xchain.m4.r8.session import Session, mine, node


def run(daemon,scratch):
    assert pq.network=='xchain-pq-fast-v4' and __debug__
    root=Path(tempfile.mkdtemp(dir=scratch,prefix='growth-'))
    with ExitStack() as stack:
        left,right=[stack.enter_context(node(daemon,root/side)) for side in ('a','b')]
        wallet=pq.create_wallet()
        stack.callback(wallet.close)
        lock=bytes.fromhex(pq.lock_hex(wallet.address))

        def copy_block(block):
            assert right('submitblock',left('getblock',block,0)) is None
            assert right('getbestblockhash')==block

        for _ in range(110):
            copy_block(mine(left,lock))
        market=Session(left,right,root/'db','a'*32)
        stack.callback(market.idx.close)
        market.height=market.idx.sync()['height']
        market.ready=True
        assert market.height==110
        block=mine(left,lock)
        market.observe()
        assert market.waiting and not market.halted
        copy_block(block)
        market.observe()
        assert not market.halted and not market.waiting and market.height==111
        with Index(':memory:') as db, Index(':memory:') as fresh:
            def during_sync(method,*args):
                if method=='getbestblockhash':
                    copy_block(mine(left,lock))
                return right(method,*args)
            assert db.sync(during_sync)['height']==111
            assert db.sync(right)['height']==112
            fresh.sync(right)
            assert fresh.snapshot()==db.snapshot()
        market.observe()
        assert market.height==112
        detached=market.tip
        for rpc in (left,right):
            rpc('invalidateblock',detached)
        copy_block(mine(left,lock,tag=b'new'))
        market.observe()
        assert market.halted and market.rollback and not market.paid_attempts
        with Index(':memory:') as fresh:
            fresh.sync(right)
            assert fresh.snapshot()==market.idx.snapshot()
        shorter=Session(left,right,root/'short','a'*32)
        stack.callback(shorter.idx.close)
        shorter.height=shorter.idx.sync()['height']
        shorter.ready=True
        for rpc in (left,right):
            rpc('invalidateblock',shorter.tip)
        shorter.observe()
        assert shorter.halted and shorter.rollback and not shorter.paid_attempts
        with Index(':memory:') as fresh:
            fresh.sync(right)
            assert fresh.snapshot()==shorter.idx.snapshot()
        print(json.dumps(dict(initial=110,lag_wait=True,caught_up=111,committed_while_growing=111,
                              next_sync=112,fresh_equal=True,same_height_halted=True,
                              shorter_halted=True,payment_attempts=0,passed=True)))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--daemon',type=Path,required=True)
    parser.add_argument('--scratch',type=Path,required=True)
    args=parser.parse_args()
    run(args.daemon.resolve(),args.scratch.resolve())
