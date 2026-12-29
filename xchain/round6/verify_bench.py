"""Synthetic block-validation checks on fast/load loopback. Never contact another host."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from .verify_probe import digest, prepare
from ..m2.tests.joint_node import Signers, joint_lock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'m1'))
from accept import (CHAIN, EPOCH, FIELD, GENESIS, LOAD, REWARD, Key, block, check,
                    coinbase, double, keylock, mine, node, signed_tx, txid)

LIMIT = 8336 if LOAD=='1' else 1024
UNIT = 100000


def output(event, **row):
    print(json.dumps(dict(network=CHAIN,event=event,**row)),flush=True)


def signed_cases(key,lock):
    # Both runs use identical transactions. Direct block fixtures model
    # consensus inputs, not a wallet authorizing unconfirmed child transfers.
    def reward(n):
        return [(double(coinbase(n,lock)),0,REWARD)]
    def spend(inputs, value):
        return signed_tx(key,inputs,[(value,lock)],version=1)
    fund = signed_tx(key,reward(6),[(UNIT,lock)]*LIMIT+
                     [(REWARD-UNIT*LIMIT-100000,lock)],version=1)
    root = double(fund)
    independent = [spend([(root,i,UNIT)],UNIT-10000) for i in range(LIMIT)]
    source = reward(7)
    chain = []
    for _ in range(LIMIT):
        value = source[0][2]-10000
        wire = spend(source,value)
        source = [(double(wire),0,value)]
        chain.append(wire)
    bad = bytearray(chain[-1])
    bad[48] ^= 1  # One signature byte. Keep its framing and all inputs intact.
    return fund, independent, chain, bytes(bad), spend(reward(8),REWARD-10000)


def counters(body):
    events = re.findall(rb'PQ_EVT (verify|miss|hit) (\d+) (\d+)', body)
    workers = {thread for kind,thread,_ in events if kind==b'verify'}
    return dict(flags=sorted({int(flag) for _,_,flag in events}),
                evp=sum(k==b'verify' for k,_,_ in events),threads=len(workers),
                hit=sum(k==b'hit' for k,_,_ in events),
                miss=sum(k==b'miss' for k,_,_ in events))


def cache_fixture(probe,key,lock):
    inputs = [(bytes(32),0,UNIT)]
    outputs = [(UNIT-10000,lock)]
    cache_cases(probe,lock,signed_tx(key,inputs,outputs,version=1),1)
    with closing(Key()) as other:
        a,b = sorted((key,other),key=keylock)
        both = joint_lock(a,b)
        raw = signed_tx(Signers(a,b),inputs,outputs,version=1,source_lock=both,
                        edit=lambda pair,_: b''.join(pair))
        cache_cases(probe,both,raw,2)


def cache_cases(probe,lock,raw,keys):
    payload = ' '.join([CHAIN,GENESIS,lock.hex(),raw.hex()])
    result = subprocess.run([probe],input=payload.encode(),capture_output=True,timeout=15,check=True)
    rows = []
    for part in result.stderr.split(b'PQ_CASE ')[1:]:
        label = part.splitlines()[0].decode()
        status = re.search(rb'PQ_RESULT (\S+)',part)[1].decode()
        counter = counters(part)
        # A two-party failure in the second check must not cache the first.
        expected = ('valid' if label in ('first','repeat','flags','output-era',
                                         'serial-valid','queue-valid') else
                    'cancelled' if label.startswith('cancel-') or label.endswith('-cancelled')
                    else 'pq-signature')
        hits = keys if label in ('repeat','serial-valid','queue-valid') else 0
        misses = (0 if hits or expected=='cancelled' else
                  1 if label in ('network','genesis','amount','output') else keys)
        check(status==expected and counter['hit']==hits and
              counter['miss']==counter['evp']==misses,label)
        rows.append(dict(case=label,result=status,**counter))
    check(len(rows)==17,'cache fixture incomplete')
    output('cache',keys=keys,cases=rows)


def run_node(binary, lab, side, traced, lock, cases):
    fund, independent, chain, bad, pooled = cases
    # Capture public flag values and aggregate counts only; discard stderr.
    with TemporaryDirectory(dir=lab) as td:
        root = Path(td)
        trace = root/'stderr'
        with trace.open('wb') as stream, node(binary,root/'data',benchlog=True,profile=stream) as rpc:
            def offset():
                return trace.stat().st_size
            def since(start):
                with trace.open('rb') as src:
                    src.seek(start)
                    return counters(src.read())
            log = root/'data'/CHAIN/'bitcoind.log'
            # Only one request per warm-up block. Check the complete chain tip
            # rather than opening five short-lived sockets at every height.
            parent = GENESIS
            genesis_time = rpc('getblockheader',parent)['time']
            for height in range(1,511):
                stamp = max(EPOCH + height*120, genesis_time + height)
                parent,empty = block(height,parent,lock,stamp=stamp)
                check(rpc('submitblock',empty.hex()) is None,'warm-up')
            check(rpc('getbestblockhash')==parent,'warm-up tip')
            mine(rpc,lock,[fund])
            marker = offset()
            check(rpc('sendrawtransaction',pooled.hex())==txid(pooled),'mempool')
            admitted = since(marker)
            marker = offset()
            mine(rpc,lock,[pooled])
            connected = since(marker)
            check(not rpc('getrawmempool'),'unexpected warm entries')
            if traced:
                check(set(connected['flags'])<=set(admitted['flags']),'flag identity')
                if side=='before':
                    check(admitted['evp']==2 and connected['evp']==1,'baseline EVP')
                else:
                    check(connected['hit'] and connected['evp']==0 and admitted['evp'] in (1,2),
                          ('verified signature reuse',admitted,connected))
                output('pool-through-block',side=side,pool=admitted,block=connected,
                       total=admitted['evp']+connected['evp'])
            # Reject a signature failure at the end of a dependent batch.
            tip = rpc('getbestblockhash')
            def candidate(height,txs):
                parent = rpc('getbestblockhash')
                stamp = max(EPOCH+height*120,rpc('getblockheader',parent)['mediantime']+1)
                return block(height,parent,lock,txs,stamp=stamp)
            _, raw = candidate(513,[*chain[:-1],bad])
            reason = rpc('submitblock',raw.hex())
            check(reason=='pq-signature' and rpc('getbestblockhash')==tip,
                  ('invalid block',side,reason))
            output('rejected',side=side,counted=traced,reason=reason,unchanged=True)
            del raw
            for idx,(shape,txs) in enumerate([('dependent',chain),('independent',independent)]):
                blockid,wire = candidate(513+idx,txs)
                marker = offset()
                pos = log.stat().st_size
                encoded = wire.hex()
                start = time.monotonic_ns()
                verdict = rpc('submitblock',encoded)
                elapsed = (time.monotonic_ns()-start)/1e6
                check(verdict is None and rpc('getbestblockhash')==blockid,(shape,side,verdict))
                with log.open('rb') as src:
                    src.seek(pos)
                    text = src.read()
                connect = re.findall(rb'- Connect total: ([0-9.]+)ms',text)
                check(len(connect)==1,'need one complete connect timing')
                info = dict(side=side,kind=shape,inputs=len(txs),block=blockid,bytes=len(wire))
                if traced:
                    counts = since(marker)
                    check(counts['evp']==LIMIT,(shape,counts))
                    if side=='after' and shape=='dependent':
                        check(counts['threads']>1,('parallel queue',counts))
                    output('full-block-counts',**info,**counts)
                else:
                    output('full-block-time',**info,connect_total_ms=float(connect[0]),
                           submit_rpc_ms=round(elapsed,3))
                del encoded, wire

def run(args):
    check(not FIELD and args.scratch.resolve().is_dir(),'isolated loopback only')
    with closing(Key()) as key, TemporaryDirectory(dir=args.scratch) as folder:
        lab = Path(folder).resolve()
        lock = keylock(key)
        cases = signed_cases(key,lock)
        for side,build in (('before',args.before.resolve()),('after',args.after.resolve())):
            daemon = build/'src/bitcoind'
            start = digest(daemon)
            probe = prepare(build,lab/side,side=='before')
            output('build',side=side,daemon=start,counted=digest(probe))
            if side=='after':
                cache_fixture(probe.parent/'cache',key,lock)
            run_node(daemon,lab,side,False,lock,cases)
            run_node(probe,lab,side,True,lock,cases)
            check(digest(daemon)==start,'unexpected binary change')
        output('complete',passed=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('before','after','scratch'):
        parser.add_argument('--'+name,type=Path,required=True)
    run(parser.parse_args())
