"""Native v2 P2P tests. Only the origin receives submitblock/sendrawtransaction RPCs."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import time

import localnet as net
from light import Headers, proof
from pq import Key
from tx import Source, Tx, lock, p2pk, txid


def report(**fields):
    print(json.dumps(fields, sort_keys=True), flush=True)


def header_chain(rpc):
    h = Headers()
    for i in range(rpc('getblockcount')+1):
        h.add(bytes.fromhex(rpc('getblockheader', rpc('getblockhash', i), False)))
    net.check(h.work == int(rpc('getblockchaininfo')['chainwork'], 16), 'chain work mismatch')
    return h


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--stress', action='store_true',help='1024 signed transfers on three nodes')
    stress = ap.parse_args().stress
    d = os.environ['XCHAIN_DAEMON']
    root = Path(tempfile.mkdtemp(prefix='peers-'))
    one, two, three = net.free_ports(3)
    for i, flag in enumerate(('-xchainpeer=41234', '-xchainp2p=0', '-xchainp2p=65536',
                              '-xchainp2p=0.0.0.0:40789', '-xchainp2p=peer.example',
                              '-xchainp2p=-1','-xchainp2p=8')):
        bad = root / str(i)
        bad.mkdir(mode=0o700)
        net.reject(d, bad, flag)
    key = Key()
    own = p2pk(key.public)
    payout = lock(own)
    receiver = lock(p2pk(Key().public))
    with net.running(d, root/'A', p2p=one) as a:
        for i in range(110):
            net.mine(a, payout)
        common = a('getbestblockhash')
        with net.running(d, root/'B', p2p=two, peers=[one]) as b, \
             net.running(d, root/'C', serial=True, p2p=three, peers=[two]) as c:
            net.wait_tip(c, common)
            net.check([n('getconnectioncount') for n in (a,b,c)] == [1,2,1], 'topology')
            for n in (a,b,c):
                peers = n('getpeerinfo')
                net.check(peers and all(p['addr'].startswith('127.0.0.1:') and p['version'] > 0
                                        for p in peers), 'unexpected peer')
                n('addnode','127.0.0.1:12345','onetry',expected_error=-32601)
            report(initial=110, topology='A-B-C', handshake='ok')
            # Make a fan-out and spend its outputs concurrently. No test-only relay.
            batches,width = (10,103) if stress else (2,64)
            count = 1024 if stress else 128
            funding, txs = [], []
            # Keep room for the change and envelope in every funding transaction.
            for height in range(1,batches+1):
                size = min(width, count-len(txs))
                source = Source(txid(net.coinbase(height, payout)), 0, 5000000000, own)
                split = Tx([source], [(100000, payout)]*size + [(5000000000-100000*size-2000, payout)])
                fan = split.signed(key)
                funding.append(fan)
                txs.extend(Tx([split.output(fan,i,own)], [(99000,receiver)]).signed(key)
                           for i in range(size))
            net.mine(a, payout, funding)
            net.wait_tip(c, a('getbestblockhash'))
            ids = {txid(raw) for raw in txs}
            net.check(len(ids)==len(txs)==count, 'workload mismatch')
            t0 = time.monotonic()
            with ThreadPoolExecutor(max_workers=4) as executor:
                res = list(executor.map(lambda raw: a('sendrawtransaction',raw.hex()), txs))
            sent = time.monotonic()
            net.check(set(res) == ids, 'not admitted')
            net.wait_for(lambda: set(c('getrawmempool')) == ids, 'transactions to C', 50)
            net.check(set(b('getrawmempool')) == ids, 'B mempool')
            seen = time.monotonic()
            digest, raw_block = net.mine(a,payout,txs)
            net.wait_tip(c,digest[::-1].hex())
            done = time.monotonic()
            for n in (a,b,c):
                net.check(n('getrawmempool') == [], 'mined transactions remain')
                net.check(n('getblock',digest[::-1].hex(),0) == raw_block, 'block changed')
            headers = header_chain(c)
            branch = proof([txid(net.coinbase(112,payout))] + [txid(tx) for tx in txs], count)
            net.check(headers.receipt(txs[-1],112,count,count+1,branch,0,99000,receiver)==1, 'receipt')
            report(signed=count, bytes=len(raw_block)//2, parallel_rpc=4,
                   admission_ms=round(1000*(sent-t0)), propagation_tail_ms=round(1000*(seen-sent)),
                   block_ms=round(1000*(done-seen)), receipt='verified')
        # B stays offline. A and C both extend the shared head on different branches.
        with net.running(d, root/'C', p2p=three) as c:
            for _ in range(4):
                net.mine(c, payout, tag=b'winning')
        net.mine(a,payout,tag=b'losing')
        before = a('getbestblockhash')
        with net.running(d, root/'B', p2p=two, peers=[one]) as b:
            net.wait_tip(b,before)
            net.check(b('getblockcount') == 113, 'short chain')
            with net.running(d, root/'C', p2p=three, peers=[two]) as c:
                winner = c('getbestblockhash')
                net.wait_tip(a, winner)
                net.check(winner != before and a('getblockcount') == 116, 'fork not replaced')
                headers.prefer(header_chain(a).chain)
                net.check(headers.receipt(txs[-1],112,count,count+1,branch,0,99000,receiver)==5, 'depth')
                net.check(all(n('getblockhash',113) != before for n in (a,b,c)), 'orphan still active')
                report(replaced_height=113, height=116, tip=winner, work=headers.work)
            # Leave B running to test reconnect with the same data directory and port.
            for _ in range(16):
                net.mine(a,payout)
            net.wait_tip(b, a('getbestblockhash'))
            with net.running(d, root/'C', p2p=three, peers=[two]) as c:
                net.wait_tip(c, a('getbestblockhash'))
                net.check(c('getblockcount')==132,'restarted node missed blocks')
                report(restart_height=132, growth_crossed=True, tip=c('getbestblockhash'))


if __name__ == '__main__':
    main()
