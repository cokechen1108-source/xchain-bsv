"""Two SDKs sign independently. Check bytes, native validation, policy and real UTXOs."""
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from time import perf_counter_ns
import argparse
import json
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent/'m1'))
sys.path.insert(0, str(HERE.parent/'sdk'))
import sdk
from accept import (FIRST_REWARD, REWARD, check, coinbase, mine, node, ports, report, txid,
                    wait, wait_tip)


@contextmanager
def js_peer(tmp):
    entry = tmp/'signer.mjs'
    subprocess.run(['node', '-e', """
const modules = process.env.NODE_MODULES
require(modules ? modules+'/esbuild' : 'esbuild').buildSync({
  entryPoints: [process.argv[1]], outfile: process.argv[2], bundle:true,
  target:'node20', platform:'node', format:'esm', nodePaths: modules ? [modules] : []
})
""", str(HERE/'js_signer.mjs'), str(entry)], check=True)
    with subprocess.Popen(['node', str(entry)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        def call(method, *args):
            print(json.dumps(dict(method=method, args=args)), file=proc.stdin, flush=True)
            return json.loads(proc.stdout.readline())
        try:
            yield json.loads(proc.stdout.readline()), call
        finally:
            proc.stdin.close()
            check(proc.wait(timeout=15) == 0, 'JS test peer exit')


def units(x):
    return int(Decimal(str(x))*100_000_000)


def check_from_peer(remote_hex, plan, js, signatures):
    """Extract authorizations from the peer's actual wire bytes, not the signing buffer."""
    wire = bytes.fromhex(remote_hex)
    length = signatures * 3740
    check(int.from_bytes(wire[:4], "little") == 1 and wire[4] == 1 and wire[41:44] == b'\xfd'+length.to_bytes(2, 'little'),
          'one input with canonical unlock')
    proofs = []
    for offset in range(44, 44+length, 3740):
        pair = wire[offset:offset+3740]
        check(len(pair) == 3740 and pair[:3] == b'\x4d\x75\x09'
              and pair[2423:2428] == b'\x41\x4d\x21\x05\x01', 'two minimal pushes')
        proof = dict(publicKey=pair[2428:].hex(), signature=pair[3:2423].hex())
        check(sdk.verify_share(plan, proof) and js('verifyShare', plan, proof),
              'peer proof verified in both wallets')
        proofs.append(proof)
    check(sdk.combine(plan, proofs)['hex'] == js('combine', plan, proofs)['hex'] == remote_hex,
          'peer transaction matches intent including all outputs')


def exercise(peers, wallet, bob, js):
    a, b = peers
    alice = wallet.address
    joint = sdk.joint_address(alice, bob)
    check(joint == js('jointAddress', bob, alice), 'consistent signer order')
    lock = bytes.fromhex(sdk.lock_hex(alice))
    wait(lambda: a('getconnectioncount') == b('getconnectioncount') == 1, 'connected')
    for _ in range(FIRST_REWARD + 502):
        tip = mine(a, lock)
    wait_tip(peers, tip)
    mining = [units(n('getsettings')['minminingtxfee']) for n in peers]
    pool = [units(n('getmempoolinfo')['mempoolminfee']) for n in peers]
    check(mining == [1, 10000], 'two mining fee policies')
    report('fee-config', mining_per_kB=mining, mempool_per_kB=pool)

    def reward(h):
        return dict(txid=txid(coinbase(h, lock)), vout=0, value=REWARD, address=alice)

    def transact(label, method, *args):
        plan = getattr(sdk, method)(*args)
        check(js(method, *args) == plan, 'same plan')
        price = sdk.quote(plan)
        check(price == js('quote', plan), 'same quote')
        owners = sdk.members(plan['source']['address'])
        shares = []
        for owner in owners:
            proof = sdk.sign_plan(wallet, plan) if owner == alice else js('sign', plan)
            check(sdk.verify_share(plan, proof) and js('verifyShare', plan, proof),
                  'both implementations verify each proof')
            shares.append(proof)
        tx = sdk.combine(plan, shares)
        check(tx == js('combine', plan, shares[::-1]), 'identical wire bytes')
        raw = bytes.fromhex(tx['hex'])
        fee = plan['source']['value'] - sum(out['value'] for out in plan['outputs'])
        size = len(raw)
        check(size == price['bytes'] and fee == price['fee'] ==
              (size*plan['rate']+999)//1000, 'fee by measured wire size')
        start = perf_counter_ns()
        tid = a('sendrawtransaction', tx['hex'])
        rpc_us = (perf_counter_ns()-start)//1000
        check(tid == tx['txid'] == txid(raw), 'same txid in both SDKs and node')
        wait(lambda: tid in b('getrawmempool'), 'peer mempool')
        relay_us = (perf_counter_ns()-start)//1000
        check_from_peer(b('getrawtransaction', tid, False), plan, js, len(owners))

        def included(n):
            return any(t['data'] == tx['hex'] for t in n('getblocktemplate')['transactions'])

        want = [fee*1000 >= size*r for r in mining]
        for n, yes in zip(peers, want):
            if yes:
                wait(lambda: included(n), 'template inclusion')
        actual = [included(n) for n in peers]
        check(actual == want and actual[0], 'template fee selection')
        tip = mine(a, lock, [raw])
        wait_tip(peers, tip)
        source = plan['source']
        for n in peers:
            check(n('gettxout', source['txid'], source['vout']) is None, 'spent')
            for i, dest in enumerate(plan['outputs']):
                utxo = n('gettxout', tid, i)
                check(utxo['scriptPubKey']['hex'] == sdk.lock_hex(dest['address']) and
                      units(utxo['value']) == dest['value'] and utxo['confirmations'] == 1,
                      'new output confirmed')
        report(label, txid=tid, tip=tip, wire_version=int.from_bytes(raw[:4], "little"), rate=price['rate'], signatures=len(shares),
               bytes=size, fee=fee, outputs=len(plan['outputs']), templates=actual,
               submit_rpc_us=rpc_us, peer_observed_us=relay_us, utxos_checked_on=2,
               peer_wire_verified=['python', 'js'])
        return dict(txid=tid, vout=0, **plan['outputs'][0])

    change = transact('python-direct', 'payment', reward(FIRST_REWARD), bob, 15000000, 250)
    transact('js-direct', 'payment', change, alice, 3000000, 10000)
    for i, choice in enumerate(('release', 'split')):
        source = transact('fund-'+choice, 'payment', reward(FIRST_REWARD+1+i), joint, 9000001, 10000)
        transact('joint-'+choice, choice, source, *([bob, 250] if not i else [10000]))
    report('sdk-node-complete', passed=True, height=a('getblockcount'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix='two-sdks-', dir=args.scratch))
    p, q = ports(2)
    wallet = sdk.create_wallet()
    try:
        with js_peer(root) as (bob, js), node(args.daemon, root/'a', p) as a, \
             node(args.daemon, root/'b', q, p, minfee='0.00010000') as b:
            exercise((a, b), wallet, bob, js)
    finally:
        sdk.destroy_wallet(wallet)
