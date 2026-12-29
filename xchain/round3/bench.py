"""Two-node, loopback-only full-budget tests; never signs real funds."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import time

from ..m2 import sdk as pq
from ..m2.tests.joint_node import Signers, joint_lock
from ..m3 import credit, sdk
from ..m3.tests.acceptance import RATE, digest
from ..pr1.credit.acceptance import TestSigner
from accept import (CHAIN, GENESIS, FIELD, LOAD, REWARD, block, check, coinbase, double,
                    keylock, mine, node, ports, signed_tx, txid, wait, wait_tip)

LIMIT = 8336 if LOAD=='1' else 1024
KINDS = ('single','dual','mix')
UNIT = 100000
now = time.monotonic_ns


def submit(rpc, txs):
    for i in range(0,len(txs),64):
        chunk = txs[i:i+64]
        replies = rpc([t.hex() for t in chunk])
        for tx,row in zip(chunk,replies):
            check(row.get('result')==txid(tx) and not row.get('error'),
                  (i,row.get('error'),'unexpected pool rejection'))


def stop_if_low(work):
    check(shutil.disk_usage(work).free >= 20_200_000_000, 'disk reserve')


def jobs(a,b,h,kind,seq):
    n = LIMIT//4 if kind=='mix' else 0
    counts = dict(single=LIMIT if kind=='single' else n,
                  dual=LIMIT//2 if kind=='dual' else n,credit=n)
    check(counts['single']+counts['credit']+2*counts['dual']==LIMIT, 'budget')
    source, dest, both = keylock(a), keylock(b), joint_lock(a,b)
    scripts = [both]*counts['dual'] + [source]*(counts['single']+n)
    prev = [(double(coinbase(h,source)),0,REWARD)]
    change = REWARD-UNIT*len(scripts)-100000
    check(change > 0, 'funding')
    fund = signed_tx(a,prev,[(UNIT,s) for s in scripts]+[(change,source)])
    parent = double(fund)
    def prepare():
        txs = []
        for i,script in enumerate(scripts):
            inp = [(parent,i,UNIT)]
            if i < counts['dual']:
                raw = signed_tx(Signers(a,b),inp,[(UNIT-10000,dest)],source_lock=script,
                                edit=lambda parts,_: b''.join(parts))
            elif i < counts['dual']+counts['single']:
                raw = signed_tx(a,inp,[(UNIT-10000,dest)])
            else:
                info = dict(txid=parent[::-1].hex(),vout=i,value=UNIT,address=a.owner.address)
                record = credit.identity(digest(f'{CHAIN}-{seq}-{i}'))
                tx = sdk.build_record(a.owner,info,record,RATE)
                check(sdk.verify_record(info,tx['envelope']), 'credit authorization')
                raw = bytes.fromhex(tx['hex'])
            txs.append(raw)
        if kind=='mix':
            txs = [t for group in zip(txs[:n],txs[n:2*n],txs[2*n:]) for t in group]
        return txs
    return counts, fund, prepare


def timing(path, offset, size):
    with path.open('rb') as f:
        f.seek(offset)
        log = f.read().decode(errors='replace')
    validate = re.findall(r'- Validate '+str(size+1)+r' transactions: ([0-9.]+)ms',log)
    connect = re.findall(r'- Connect total: ([0-9.]+)ms',log)
    check(validate and connect, (size,validate,connect))
    return dict(validate_ms=float(validate[-1]), connect_ms=float(connect[-1]),
                matched=len(validate))


def run(args):
    check(not FIELD and CHAIN==pq.network and GENESIS==pq.genesis, 'loopback SDK')
    work = args.lab/CHAIN
    work.mkdir(mode=0o700)
    stop_if_low(work)
    logs = [work/side/CHAIN/'bitcoind.log' for side in ('a','b')]
    with ExitStack() as stack:
        f = stack.enter_context((args.lab/(CHAIN+'.jsonl')).open('x'))
        def record(**data):
            print(json.dumps(data),file=f,flush=True)
            print(data.get('kind'),data.get('height'),data.get('txs'),data.get('sync_ms'),flush=True)
        wallets = [pq.create_wallet(),pq.create_wallet()]
        for w in wallets:
            stack.callback(pq.destroy_wallet,w)
        a,b = sorted(map(TestSigner,wallets),key=keylock)
        one,two = ports(2)
        rpc = stack.enter_context(node(args.daemon,work/'a',one,benchlog=True))
        peer = stack.enter_context(node(args.daemon,work/'b',two,one,benchlog=True))
        wait(lambda: rpc('getconnectioncount')==1 and peer('getconnectioncount')==1, '2 nodes')
        wait(lambda: (args.lab/'samples.jsonl').exists() and
             CHAIN in (args.lab/'samples.jsonl').read_text(), 'resource sampler', seconds=90)
        lock = keylock(a)
        height = 6+args.blocks*len(KINDS)+500
        for _ in range(height):
            tip = mine(rpc,lock)
        wait_tip([peer],tip)
        rounds = [(kind,*jobs(a,b,6+i,kind,i))
                  for i,kind in enumerate(k for k in KINDS for _ in range(args.blocks))]
        tip = mine(rpc,lock,[r[2] for r in rounds])
        wait_tip([peer],tip)
        record(kind='start', network=CHAIN, genesis=GENESIS, limit=LIMIT, blocks=args.blocks,
               daemon=sha256(args.daemon.read_bytes()).hexdigest(), height=height+1)
        for i,(kind,counts,_,prepare) in enumerate(rounds):
            stop_if_low(work)
            txs = prepare()
            height = rpc('getblockcount')+1
            check(not rpc('getrawmempool') and not peer('getrawmempool'), 'uncleared pool')
            if i==0:
                # One extra independent valid input crosses only the per-block limit.
                extra = signed_tx(a,[(double(coinbase(5,lock)),0,REWARD)],[(REWARD-10000,keylock(b))])
                _,over = block(height,tip,lock,[*txs,extra],tag=b'too-many')
                reason = rpc('submitblock',over.hex())
                check(reason=='pq-block-budget' and rpc('getbestblockhash')==tip, ('over',reason))
                record(kind='limit', checks=LIMIT+1, rejected=reason)
                del over
            start = time.time_ns()
            issue = now()
            submit(rpc,txs)
            sent = now()
            check(len(rpc('getrawmempool'))==len(txs),'pool size')
            expected = {txid(t) for t in txs}
            # All inputs are independent. Require actual native template selection.
            template = rpc('getblocktemplate')
            if len(template['transactions'])!=len(txs):
                time.sleep(6)
                template = rpc('getblocktemplate')
            check({item['txid'] for item in template['transactions']} == expected,
                  ('incomplete template',len(template['transactions']),len(txs)))
            chosen = [bytes.fromhex(item['data']) for item in template['transactions']]
            check({txid(t) for t in chosen}==expected and len(chosen)==len(txs),'template bytes')
            tip,wire=block(height,tip,lock,chosen,bits=int(template['bits'],16))
            del template, chosen, txs
            offsets = [p.stat().st_size for p in logs]
            encoded = wire.hex()
            t = now()
            verdict = rpc('submitblock',encoded)
            submitted = now()
            check(verdict is None and rpc('getbestblockhash')==tip, ('block',verdict))
            deadline = time.monotonic()+120
            while peer('getbestblockhash')!=tip:
                check(time.monotonic()<deadline, 'replica timeout')
                time.sleep(.005)
            confirmed = now()
            end = time.time_ns()
            wait(lambda: not rpc('getrawmempool') and not peer('getrawmempool'),'confirmed pool')
            timings = [timing(p,o,len(expected)) for p,o in zip(logs,offsets)]
            record(kind=kind, height=height, tip=tip, txs=len(expected), counts=counts,
                   admitted=len(expected), rejected=0, checks=LIMIT, bytes=len(wire),
                   start_ns=start,end_ns=end, admission_ms=(sent-issue)/1e6,
                   submit_ms=(submitted-t)/1e6,sync_ms=(confirmed-submitted)/1e6,
                   end_to_end_ms=(confirmed-t)/1e6,origin=timings[0],replica=timings[1])
            del wire,encoded
        record(kind='finish', height=height,tip=tip,agree=peer('getbestblockhash')==tip)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--lab',required=True,type=Path)
    p.add_argument('--daemon',required=True,type=Path)
    p.add_argument('--blocks',default=5,type=int,choices=range(1,11))
    run(p.parse_args())
