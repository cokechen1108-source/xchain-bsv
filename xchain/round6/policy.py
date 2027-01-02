"""Compare bounded synthetic fixtures on disposable loopback nodes only."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'m1'))
from accept import (Key, REWARD, check, coinbase, double, keylock, mine, node, ports,
                    signed_tx, txid, wait, wait_tip)


def measure(fn):
    t = time.monotonic_ns()
    value = fn()
    return value, (time.monotonic_ns()-t)/1e6


def run(daemon, root, key, baseline):
    a, b = ports(2)
    lock = keylock(key)
    with node(daemon, root/'origin', a) as rpc, node(daemon, root/'peer', b, a) as peer:
        wait(lambda: rpc('getconnectioncount') == 1, 'connect')
        for _ in range(650):
            tip = mine(rpc,lock)
        wait_tip((peer,),tip)

        def spend(height, outputs, fee):
            prev = [(double(coinbase(height,lock)),0,REWARD)]
            change = REWARD-sum(v for v,_ in outputs)-fee
            return signed_tx(key,prev,outputs+[(change,lock)])

        def data(n):
            return (0,b'\x00\x6a'+bytes(n-2))

        for i,(name,outputs,fee,standard) in enumerate([
            ('large-tx',[(1000,lock)]*22000,2000,False),
            ('zero-memo', [data(65537)],100,False),
            ('split-memo', [data(32768),data(32769)],100,False),
            ('tiny-outputs',[(1,lock)]*2000,200,False),
            ('threshold',[(10,lock),data(65536)],100,True),
            ('single',[],100,True),
            ('excess-count',[(1000,lock)]*2048,200,False)
        ]):
            raw = spend(5+i,outputs,fee)
            reply,ms = measure(lambda: rpc([raw.hex()])[0])
            ok = reply['error'] is None
            reason = None if ok else reply['error']['message'][:180]
            print(json.dumps(dict(case=name,bytes=len(raw),fee_units=fee,outputs=len(outputs)+1,
                pool=ok,reason=reason,local_rpc_ms=ms)),flush=True)
            check(ok==(baseline or standard), (name,reason))
            # Independently constructed blocks remain valid, including nonstandard outputs.
            tip,ms = measure(lambda: mine(rpc,lock,[raw]))
            wait_tip((peer,),tip)
            print(json.dumps(dict(case=name+'-block',accepted=True,both_agree=True,
                                  local_submit_ms=ms)),flush=True)
        batch = [spend(h,[data(65000)],200) for h in range(15,145)]
        def add_batch():
            for start in range(0,len(batch),20):
                check(all(r['error'] is None for r in rpc([t.hex() for t in batch[start:start+20]])),
                      'bounded batch')
        _,ms = measure(add_batch)
        check(len(rpc('getrawmempool'))==len(batch),'missing transactions')
        wait(lambda: len(rpc('getblocktemplate')['transactions'])>=100,'template propagation')
        tpl = rpc('getblocktemplate')
        rows = tpl['transactions']
        selected = sum(len(v['data'])//2 for v in rows)
        check(len(rows)==len(batch) if baseline else 0<selected<8_000_000 and len(rows)<len(batch),
              ('mining limit',len(rows),selected))
        tip,submit_ms = measure(lambda: mine(rpc,lock,batch))
        wait_tip((peer,),tip)
        print(json.dumps(dict(case='block',tx_bytes=sum(map(len,batch)),tx_count=len(batch),
            total_fee_units=200*len(batch),selected_count=len(rows),selected_bytes=selected,
            admission_rpc_ms=ms,local_submit_ms=submit_ms,external_block_accepted=True,
            peer_agrees=True,baseline=baseline,daemon=sha256(daemon.read_bytes()).hexdigest())),flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--daemon',type=Path,required=True)
    cli.add_argument('--baseline',action='store_true')
    args = cli.parse_args()
    key = Key()
    try:
        with tempfile.TemporaryDirectory() as folder:
            run(args.daemon,Path(folder).resolve(),key,args.baseline)
    finally:
        key.close()
