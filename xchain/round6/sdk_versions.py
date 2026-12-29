"""Offline interop and confirmation of previously signed v2 and new v1 transactions."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ..m2 import sdk
from ..m3 import sdk as xcai

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent/'m1'))
from accept import FIRST_REWARD, REWARD, coinbase, mine, node, ports, txid, wait, wait_tip

BASE = 'b7127c0c26a95a27e66507fe192cf816dad37983'


def build(tmp):
    # Read only the two historical SDK entry points. Do not switch the working tree.
    for name in ('m2/sdk/sdk.mjs', 'm3/sdk.mjs'):
        path = tmp/name
        path.parent.mkdir(parents=True)
        path.write_bytes(subprocess.check_output(['git','show',f'{BASE}:xchain/{name}'],cwd=ROOT))
    (tmp/'previous.mjs').write_text(
        "export * as pq from './m2/sdk/sdk.mjs'\nexport * as record from './m3/sdk.mjs'\n")
    modules = Path(os.environ['NODE_MODULES'])
    for entry, dest in [(tmp/'previous.mjs','old'),(HERE/'sdk_versions.mjs','new')]:
        subprocess.run([modules/'esbuild/bin/esbuild',entry,'--bundle','--platform=node','--format=esm',
                        '--log-level=error','--outfile='+str(tmp/(dest+'.mjs'))],
                       check=True,env=dict(os.environ,NODE_PATH=str(modules)))


def check_versions(tmp, daemon):
    build(tmp)
    with subprocess.Popen(['node',tmp/'new.mjs',tmp/'old.mjs'],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,text=True) as p:
        try:
            addresses = json.loads(p.stdout.readline())
            locks = [bytes.fromhex(sdk.lock_hex(a)) for a in addresses]
            sources = [dict(txid=txid(coinbase(h,lock)),address=address,value=REWARD,vout=0)
                       for h,(lock,address) in enumerate(zip(locks,addresses),FIRST_REWARD)]
            print(json.dumps(sources),file=p.stdin,flush=True)
            batch = json.loads(p.stdout.readline())
            assert p.wait(timeout=20)==0
        finally:
            p.stdin.close()
    original = batch['payment']
    old = original['plan']
    new = sdk.payment(sources[0],sdk.read_legacy_address(old['outputs'][0]['address']),900001,137)
    assert sdk.verify_archived_payment(new, old, original['share'], original['transaction'])
    assert not sdk.verify_share(new,original['share'])
    assert not sdk.verify_archived_payment(new,dict(old,rate=138),original['share'],original['transaction'])
    assert not sdk.verify_archived_payment(new,old,original['share'],dict(original['transaction'],fee=1))
    for src,t in zip(sources[1:],(batch['past'],batch['next'])):
        assert xcai.verify_transaction(src,t['envelope'],137,t['hex'])
        assert not xcai.verify_transaction(src,t['envelope'],137,'03000000'+t['hex'][8:])
    txs = [original['transaction'],batch['past'],batch['next']]
    wires = [bytes.fromhex(t['hex']) for t in txs]
    assert [int.from_bytes(wire[:4],'little') for wire in wires]==[2,2,1]
    one,two = ports(2)
    with node(daemon,tmp/'a',one) as a, node(daemon,tmp/'b',two,one) as b:
        wait(lambda:a('getconnectioncount')==b('getconnectioncount')==1,'connected')
        for height in range(1,FIRST_REWARD+503):
            i = height-FIRST_REWARD
            tip = mine(a,locks[i] if 0<=i<len(locks) else locks[0])
        wait_tip((a,b),tip)
        for t in txs:
            assert a('sendrawtransaction',t['hex'])==t['txid']
        ids = {t['txid'] for t in txs}
        wait(lambda:set(b('getrawmempool'))==ids,'all transactions replicated')
        tip = mine(a,locks[0],wires)
        wait_tip((a,b),tip)
        for n in (a,b):
            entries = {v['txid']:v['hex'] for v in n('getblock',tip,2)['tx']}
            assert all(entries[t['txid']]==t['hex'] and
                       n('gettxout',t['txid'],0,False)['confirmations']==1 for t in txs)
        return dict(previous_sdk=BASE, current_daemon_sha256=sha256(daemon.read_bytes()).hexdigest(),
                    network=sdk.network, same_host_peers=2, archived_originals_restored=2,
                    reject_changed_fee_version_or_wire=True, reject_old_share_for_new_signing=True,
                    javascript_rejected_foreign_prefixes=4, javascript_rejected_legacy_prefixes=4,
                    confirmed_height=a('getblockcount'), confirmed_tip=tip, same_bytes_on_both=True,
                    transactions=[dict(kind=kind,version=int.from_bytes(wire[:4],'little'),txid=t['txid'])
                                  for kind,t,wire in zip(('payment','record','record'),txs,wires)],
                    passed=True)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('enable test assertions')
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon',type=Path,required=True)
    parser.add_argument('--scratch',type=Path,required=True)
    args = parser.parse_args()
    assert sdk.network=='xchain-pq-fast-v3'
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        print(json.dumps(check_versions(Path(tmp),args.daemon.resolve()),indent=2))
