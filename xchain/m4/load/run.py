"""Time-paced native M2 transfers on two loopback-only nodes. No real funds."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT/'xchain/m1')]
from accept import (FIRST_REWARD, REWARD, block, check, coinbase, mine, node, ports, txid,
                    wait, wait_tip)
from xchain.m2 import sdk
from xchain.m2.sdk import _openssl, sdk as wire

RATES = (10, 25, 45)
FEE_RATE = 1000
SECOND = 1_000_000_000
clock = time.monotonic_ns


def guard(run):
    free = shutil.disk_usage(run).free
    size = sum(p.stat().st_blocks*512 for p in run.rglob('*') if p.is_file())
    check(free >= 20_000_000_000 and size < 280*1024*1024, 'storage guard')
    return free, size


def stats(values):
    data = sorted(values)
    check(data, 'missing timing samples')
    return dict(n=len(data), minimum=data[0], mean=round(sum(data)/len(data), 3),
                p50=data[math.ceil(len(data)*0.5)-1], p95=data[math.ceil(len(data)*0.95)-1],
                maximum=data[-1])


def emit(out, obj):
    print(json.dumps(obj, sort_keys=True), file=out, flush=True)


def source(h, lock, addr):
    return dict(txid=txid(coinbase(h,lock)), vout=0, value=REWARD, address=addr)


def phase(rpc, peer, wallet, dest, lock, coins, rate, duration, run, log, samples):
    verify, submit, blocks, elapsed, chunks = [], [], [], [], []
    wall_start = time.time_ns()
    start = clock()
    finish = start + duration*SECOND
    count = 0
    print('start', rate, flush=True)
    while clock() < finish:
        free, size = guard(run)
        batch, sizes = {}, []
        for i in range(rate):
            # The requested rate is an offered schedule. Never skip a failed input.
            due = start + (count+i)*SECOND//rate
            pause = due-clock()
            if pause > 0:
                time.sleep(pause/SECOND)
            coin = coins[i]
            plan = sdk.payment(coin, dest.address, 100000, FEE_RATE)
            proof = sdk.sign_plan(wallet, plan)
            key, sig = (bytes.fromhex(proof[name]) for name in ('publicKey','signature'))
            msg = wire._tx(plan)
            t = clock()
            good = _openssl.verify(key,msg,sig)
            verified = clock()-t
            check(good, 'offline verification')
            # combine additionally rechecks authorization, outside the timed sample.
            signed = sdk.combine(plan,[proof])
            raw = bytes.fromhex(signed['hex'])
            before = clock()
            tid = rpc('sendrawtransaction',signed['hex'])
            took = clock()-before
            check(tid == txid(raw) == signed['txid'] and tid not in batch, 'submission')
            batch[tid] = raw
            sizes.append(len(raw))
            coins[i] = dict(txid=tid,vout=1,**plan['outputs'][1])
            verify.append(verified)
            submit.append(took)
            emit(samples,dict(target=rate,seq=count+i,verify_ns=verified,
                              admission_ns=took,bytes=len(raw)))
        check(set(batch)==set(rpc('getrawmempool')), 'native mempool ids')
        wait(lambda: {r['txid'] for r in rpc('getblocktemplate')['transactions']}==set(batch),
             'template',seconds=10)
        chosen = rpc('getblocktemplate')['transactions']
        txs = [bytes.fromhex(t['data']) for t in chosen]
        check(len(batch)==len(txs) and {txid(raw):raw for raw in txs}==batch, 'template bytes')
        h = rpc('getblockcount')+1
        best, body = block(h,rpc('getbestblockhash'),lock,txs, bits=int(rpc('getblocktemplate')['bits'],16))
        body_hex = body.hex()
        t = clock()
        result = rpc('submitblock',body_hex)
        done = clock()
        check(result is None and rpc('getbestblockhash')==best,'submitted block')
        wait_tip((peer,),best)
        check(peer('getblock',best,0)==body_hex, 'peer wire mismatch')
        check(not rpc('getrawmempool') and not peer('getrawmempool'), 'mempool not drained')
        observed = clock()
        count += len(txs)
        blocks.append(len(body))
        elapsed.append(done-t)
        chunks.append(observed-t)
        emit(log,dict(target=rate,height=h,hash=best,txs=len(txs),tx_bytes=sum(sizes),
                      block_bytes=len(body),submit_block_ns=done-t,dual_confirm_ns=observed-t,
                      end_ns=observed,free_before=free,run_allocated_bytes=size))
        # Hold to the wall-clock phase length if the last batch finished early.
        if count >= rate*duration:
            time.sleep(max(0,(finish-clock())/SECOND))
    end = clock()
    result = dict(target=rate,start_ns=start,end_ns=end,seconds=(end-start)/SECOND,
                  unix_start_ns=wall_start,unix_end_ns=time.time_ns(),
                  successful=count,confirmed_both=count,actual_tps=round(count*SECOND/(end-start),4),
                  blocks=len(blocks),block_bytes=stats(blocks),verify_ns=stats(verify),
                  admission_ns=stats(submit),submit_block_ns=stats(elapsed),dual_confirm_ns=stats(chunks))
    print('phase',rate,count,'transactions',result['actual_tps'],'tx/s',flush=True)
    return result


def verify_coins(peers, coins, lock, confirmations=1):
    from decimal import Decimal
    for rpc in peers:
        for c in coins:
            out = rpc('gettxout',c['txid'],c['vout'],False)
            check(out and out['confirmations'] >= confirmations and out['scriptPubKey']['hex']==lock.hex()
                  and Decimal(str(out['value']))*100000000==c['value'],'confirmed change')
        check(not rpc('getrawmempool'),'pending after load')


def main(args):
    run, out, daemon = args.run.resolve(strict=True), args.out, args.daemon.resolve(strict=True)
    check(1<=args.seconds<=45 and not (run/'a').exists(), 'fresh run, 1..45 seconds per stage')
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    start_free,_ = guard(run)
    p,q = ports(2)
    with ExitStack() as stack:
        sender, dest = sdk.create_wallet(),sdk.create_wallet()
        stack.callback(sender.close)
        stack.callback(dest.close)
        lock = bytes.fromhex(sdk.lock_hex(sender.address))
        coins = [source(i,lock,sender.address) for i in range(FIRST_REWARD,FIRST_REWARD+max(RATES))]
        setup = max(RATES)+105
        with node(daemon,run/'a',p) as rpc, node(daemon,run/'b',q,p) as peer:
            wait(lambda: rpc('getconnectioncount') == peer('getconnectioncount') == 1, 'peering')
            for _ in range(setup):
                best = mine(rpc,lock)
            wait_tip((peer,),best)
            verify_coins([rpc,peer],coins,lock,confirmations=101)
            (run/'ready').touch(exist_ok=False)
            try:
                wait(lambda: (run/'rss.jsonl').exists() and (run/'rss.jsonl').stat().st_size>0,
                     'start RSS sampler',seconds=60)
                utc = datetime.now(timezone.utc).isoformat()
                with (out/'blocks.jsonl').open('x') as log, (out/'transactions.jsonl').open('x') as samples:
                    phases = [phase(rpc,peer,sender,dest,lock,coins,r,args.seconds,run,log,samples)
                              for r in RATES]
            finally:
                (run/'stop').touch(exist_ok=False)
            wait(lambda:(run/'sampled').exists(),'sampler exit',seconds=8)
            best = rpc('getbestblockhash')
            height = rpc('getblockcount')
            check(height==setup+sum(x['blocks'] for x in phases),'height')
            verify_coins([rpc,peer],coins,lock)
        with node(daemon,run/'a',p) as rpc, node(daemon,run/'b',q,p) as peer:
            wait_tip((rpc,peer),best)
            verify_coins([rpc,peer],coins,lock)
    rss = [json.loads(row) for row in (run/'rss.jsonl').read_text().splitlines()]
    for row in phases:
        data = [r for r in rss if row['unix_start_ns']<=r['unix_ns']<=row['unix_end_ns']]
        row['rss_bytes'] = {k:stats([r[k] for r in data]) for k in ('a','b')}
    shutil.copyfile(run/'rss.jsonl',out/'rss.jsonl')
    total = sum(row['confirmed_both'] for row in phases)
    seconds = (phases[-1]['end_ns']-phases[0]['start_ns'])/SECOND
    free, storage = guard(run)
    report = dict(started_utc=utc,daemon=sha256(daemon.read_bytes()).hexdigest(),genesis=sdk.genesis,
                  network=sdk.network,confirmation_nodes=2,warmup_blocks=setup,fee_per_kb=FEE_RATE,
                  load_seconds=seconds,confirmed_both=total,confirmed_tps=round(total/seconds,4),
                  final_height=height,final_tip=best,restart_checked_on_both=True,confirmed_change_outputs=len(coins),
                  rejections=0,errors=0,phases=phases,rss_samples=len(rss),
                  free_start=start_free,free_end=free,allocated_run_bytes=storage)
    with (out/'summary.json').open('x') as f:
        json.dump(report,f,indent=2,sort_keys=True)
        print(file=f)
    print('PASS',total,round(seconds,3),report['confirmed_tps'],storage,flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--daemon',type=Path,required=True)
    parser.add_argument('--seconds',type=int,default=42,help='per stage')
    args = parser.parse_args()
    try:
        main(args)
    except Exception as exc:
        if args.run.is_dir():
            (args.run/'stop').touch(exist_ok=True)
        # Preserve the failure without dumping a wire transaction or a cookie.
        print('FAILED',type(exc).__name__,flush=True)
        raise
