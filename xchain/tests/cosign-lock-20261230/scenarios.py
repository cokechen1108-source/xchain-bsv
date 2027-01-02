"""Manual v4 loopback scenarios. No changes to the node, SDK or wallet."""
import argparse
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import time

for key in ('XCHAIN_FIELD_GENESIS', 'XCHAIN_BENCH8336'):
    os.environ.pop(key, None)
base = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(base.parent), str(base/'m1'), str(base/'m2/tests')]
import accept as lab
from joint_node import Signers, joint_lock
from xchain.m2 import sdk

FINAL = 0xffffffff
WAIT = FINAL - 1
VALUE = 10_000_000
FEE = 10_000
CASES = ('gate', 'default', 'late', 'early', 'pending', 'pay-first',
         'refund-first', 'both', 'two', 'stale', 'fresh')
H = 520


def coins(value):
    scaled = Decimal(str(value)) * 100_000_000
    lab.check(scaled == int(scaled), 'precision')
    return int(scaled)


def snapshot(rpc):
    return dict(height=rpc('getblockcount'), tip=rpc('getbestblockhash'),
                normal=rpc('getrawmempool'), nonfinal=rpc('getrawnonfinalmempool'))


def submit(rpc, raw):
    # A one-element raw RPC batch preserves both success and error replies.
    reply, = rpc([raw.hex()])
    return reply


def submit_block(rpc, raw):
    try:
        return dict(result=rpc('submitblock', raw.hex()), error=None)
    except AssertionError as exc:
        method, error = exc.args[0]
        if method != 'submitblock' or not isinstance(error, dict):
            raise
        return dict(result=None, error=error)


def generate(rpc, lock, wires, tag):
    tip = rpc('getbestblockhash')
    height = rpc('getblockcount') + 1
    stamp = max(lab.EPOCH + 120*height, rpc('getblockheader', tip)['mediantime'] + 1)
    return lab.block(height, tip, lock, wires, tag.encode(), stamp=stamp)


def test(args, log, a, b, buyer, seller):
    peers = {'A': a, 'B': b}
    for name, rpc in peers.items():
        network, genesis = rpc('getblockchaininfo')['chain'], rpc('getblockhash', 0)
        connections = rpc('getconnectioncount')
        lab.check(network == sdk.network == lab.FAST_CHAIN == 'xchain-pq-fast-v4'
                  and genesis == sdk.genesis == lab.FAST_GENESIS
                  and not rpc('getblockcount') and not connections, 'chain isolation')
        log('identity', node=name, network=network, genesis=genesis, peers=connections,
            sha256=sha256(args.daemon.read_bytes()).hexdigest())
    lock = lab.keylock(buyer)
    keys = sorted((buyer, seller), key=lab.keylock)
    joint = joint_lock(*keys)
    addresses = dict(buyer=sdk.public_address(buyer.tagged[1:].hex()),
                     seller=sdk.public_address(seller.tagged[1:].hex()))
    addresses['joint'] = sdk.joint_address(addresses['buyer'], addresses['seller'])
    scripts = {k: bytes.fromhex(sdk.lock_hex(v)) for k, v in addresses.items()}
    lab.check(joint == scripts['joint'] and lock == scripts['buyer'] and
              scripts['seller'] == lab.keylock(seller), 'addresses and scripts')
    log('setup', H=H, value=VALUE, addresses=addresses, fee_units=FEE,
        unit_per_coin=100000000, target_seconds=120, cases=CASES,
        domain_verified=True, block_transport='local submitblock, no p2p')

    def advance(height):
        for _ in range(a('getblockcount'), height):
            # Empty blocks have the same coinbase on both isolated nodes.
            tip = lab.mine(a, lock)
            lab.check(b('submitblock', a('getblock', tip, 0)) is None, 'empty block')
        lab.check(a('getblockcount') == height and
                  a('getbestblockhash') == b('getbestblockhash'), 'shared tip')

    advance(H-1)
    funding = {}
    funding_rows = {}
    for i, case in enumerate(CASES):
        height = lab.FIRST_REWARD + i
        reward = lab.coinbase(height, lock)
        source = a('gettxout', lab.txid(reward), 0, False)
        lab.check(source['coinbase'] and source['confirmations'] >= 500 and
                  coins(source['value']) == lab.REWARD, 'mature reward')
        raw = lab.signed_tx(buyer, [(lab.double(reward), 0, lab.REWARD)],
                            [(VALUE, joint), (lab.REWARD-VALUE-FEE, lock)])
        funding[case] = raw
        funding_rows[case] = dict(txid=lab.txid(raw), vout=0, value=VALUE, coinbase_height=height,
                                  reward=lab.txid(reward), confirmations=source['confirmations'],
                                  change=lab.REWARD-VALUE-FEE, fee=FEE, bytes=len(raw))
    tip, packed = generate(a, lock, list(funding.values()), 'fund')
    for rpc in (a, b):
        lab.check(rpc('submitblock', packed.hex()) is None and rpc('getbestblockhash') == tip,
                  'fund block')
    log('funding', H=H, block=tip, sources=funding_rows, buyer_signatures_per_lock=1)
    advance(H+5)
    for rpc in (a, b):
        for row in funding_rows.values():
            item = rpc('gettxout', row['txid'], 0, False)
            lab.check(item['confirmations'] == 6 and item['scriptPubKey']['hex'] == joint.hex()
                      and coins(item['value']) == VALUE, 'lock maturity')
    log('ready', height=a('getblockcount'), confirmations=6, both_verified=True)

    wires, receipts = {}, {}

    def sign(case, kind, height, seq, amount=0, fee=FEE):
        key = case+'/'+kind
        outs = ([('seller', amount)] if amount else []) + [('buyer', VALUE-fee-amount)]
        raw = lab.signed_tx(Signers(*keys), [(lab.double(funding[case]), 0, VALUE)],
                            [(n, scripts[role]) for role, n in outs],
                            version=1, sequence=seq, locktime=height, source_lock=joint,
                            edit=lambda parts, _: b''.join(parts))
        tx = a('decoderawtransaction', raw.hex())
        lab.check(tx['version'] == 1 and tx['locktime'] == height and len(tx['vin']) == 1
                  and tx['vin'][0]['sequence'] == seq and tx['vin'][0]['vout'] == 0
                  and tx['vin'][0]['txid'] == lab.txid(funding[case])
                  and tx['txid'] == lab.txid(raw), 'wire fields '+key)
        lab.check([(coins(v['value']), v['scriptPubKey']['hex']) for v in tx['vout']] ==
                  [(n, scripts[role].hex()) for role, n in outs], 'outputs '+key)
        wires[key], receipts[key] = raw, outs
        log('signed', name=key, tip=H+5, source=lab.txid(funding[case]), vout=0,
            txid=lab.txid(raw), version=1, signatures=2, sequence=hex(seq), locktime=height,
            buyer=VALUE-fee-amount, seller=amount, fee=fee, size=len(raw))

    for case in CASES:
        sign(case, 'refund', H+(37 if case == 'late' else 36),
             FINAL if case == 'default' else WAIT)
        if case in ('pay-first', 'stale'):
            sign(case, 'part', 0, FINAL, 2_000_000)
        if case in ('early', 'pending', 'pay-first', 'refund-first', 'both', 'two', 'stale'):
            sign(case, 'pay', 0, FINAL, 6_000_000)
    sign('early', 'same-seq', 0, WAIT, 6_000_000)
    sign('early', 'higher-fee', H+36, WAIT, fee=FEE*2)
    advance(H+35)

    def send(name, to='A'):
        rpc = peers[to]
        before = snapshot(rpc)
        reply = submit(rpc, wires[name])
        after = snapshot(rpc)
        log('send', name=name, node=to, target=before['height']+1, before=before,
            rpc=reply, after=after)
        return reply

    def trial(label, names):
        before = snapshot(a)
        bid, raw = generate(a, lock, [wires[k] for k in names], label)
        result = submit_block(a, raw)
        after = snapshot(a)
        log('candidate', label=label, names=names, node='A', target=before['height']+1,
            block=bid, rpc=result, before=before, after=after, became_tip=after['tip'] == bid)
        lab.check(before['tip'] == after['tip'], 'unexpected active tip, incompatible next height')

    def confirm(label, names):
        bid, raw = generate(a, lock, [wires[k] for k in names], label)
        for node, rpc in peers.items():
            before = snapshot(rpc)
            result = submit_block(rpc, raw)
            after = snapshot(rpc)
            log('block', node=node, label=label, target=before['height']+1, names=names,
                block=bid, before=before, rpc=result, after=after, became_tip=after['tip'] == bid)
            lab.check(after['tip'] == bid, 'cannot advance '+label)
            decoded = rpc('getblock', bid, 2)['tx'][1:]
            lab.check([row['hex'] for row in decoded] == [wires[k].hex() for k in names],
                      'confirmed wire bytes')
            for name in names:
                rawtx = wires[name]
                tid = lab.txid(rawtx)
                case = name.split('/')[0]
                source = lab.txid(funding[case])
                lab.check(rpc('gettxout', source, 0, False) is None, 'joint spent')
                got = {'seller': 0, 'buyer': 0}
                for i, (role, units) in enumerate(receipts[name]):
                    entry = rpc('gettxout', tid, i, False)
                    lab.check(entry and entry['confirmations'] == 1 and
                              entry['scriptPubKey']['hex'] == scripts[role].hex() and
                              coins(entry['value']) == units, 'confirmed amount and lock')
                    got[role] += units
                log('settled', name=name, node=node, height=after['height'], block=bid,
                    txid=tid, source=source, source_spent=True, fee=VALUE-sum(got.values()),
                    verified_output_scripts=True, exact_bytes=True, **got)

    send('gate/refund')
    trial('too-early', ['gate/refund'])
    send('default/refund')
    send('early/refund')
    send('early/higher-fee')
    send('early/same-seq')
    send('early/pay')
    send('pending/refund')
    # A block is constructed explicitly, independently of any miner's policy.
    confirm('H+36', ['default/refund', 'early/pay'])
    log('at-boundary', node='A', state=snapshot(a))
    send('gate/refund')
    send('fresh/refund')
    send('pending/pay')
    send('late/refund')
    trial('late-by-one', ['late/refund'])
    send('pay-first/pay')
    send('pay-first/refund')
    send('refund-first/refund')
    send('refund-first/pay')
    trial('two-conflicting-in-one-block', ['both/pay', 'both/refund'])
    send('stale/part')
    send('stale/pay')
    send('two/pay')
    send('two/refund', 'B')
    log('opposite-views', A=snapshot(a), B=snapshot(b))
    confirm('H+37', ['gate/refund', 'fresh/refund', 'pending/pay', 'pay-first/pay',
                     'refund-first/refund', 'both/pay', 'two/refund', 'stale/part'])
    for loser in ('pay-first/refund', 'refund-first/pay', 'stale/pay', 'two/pay'):
        send(loser)
    trial('spent-payment-source', ['pay-first/refund'])
    trial('spent-refund-source', ['refund-first/pay'])
    send('late/refund')
    confirm('H+38', ['late/refund'])
    for node, rpc in peers.items():
        log('final', node=node, state=snapshot(rpc), peers=rpc('getconnectioncount'),
            unspent_locks=[case for case, row in funding_rows.items()
                           if rpc('gettxout', row['txid'], 0, False) is not None])


def main():
    parser = argparse.ArgumentParser()
    for opt in ('daemon', 'scratch', 'out'):
        parser.add_argument('--'+opt, type=Path, required=True)
    args = parser.parse_args()
    lab.check(lab.HOST == '127.0.0.1' and not lab.FIELD and lab.LOAD != '1'
              and lab.DOMAIN == (lab.FAST_CHAIN + '/v1\x00').encode()
              + bytes.fromhex(lab.FAST_GENESIS)[::-1], 'fast chain only')
    with args.out.open('x') as stream:
        def log(event, **row):
            print(json.dumps(dict(event=event, when_ns=time.time_ns(), **row), sort_keys=True),
                  file=stream, flush=True)
        with tempfile.TemporaryDirectory(dir=args.scratch, prefix='nodes-') as work:
            with closing(lab.Key()) as buyer, closing(lab.Key()) as seller, \
                    lab.node(args.daemon, Path(work)/'a') as a, \
                    lab.node(args.daemon, Path(work)/'b') as b:
                test(args, log, a, b, buyer, seller)
        log('complete', stopped=True)


if __name__ == '__main__':
    main()
