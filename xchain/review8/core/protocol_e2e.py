"""Smoke test for a public listing, a private-token omission and two linked records.

The stop and third-party record labels below are private test conventions. Neither
creates a protocol rule, calls storage nor proves that a consumer hides an offer.
"""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import tempfile

from xchain.m2 import sdk as pq
from xchain.m2.mining.light import outputs
from xchain.m2.pq_network import FAST_HASH, FAST_NAME
from xchain.m3 import sdk
from xchain.m3.chain import read_block
from xchain.m3.envelope import canonical, parse_script
from xchain.m3.tests.acceptance import Branch, check, javascript, node, prefund, report, txid
from xchain.m4 import market

RATE = 1000


def listing():
    return market.listing(description='隔离试验用合成挂单', price=15000,
                          fingerprint=sha256(b'synthetic data').hexdigest(),
                          path='store://example.invalid/fixture')


def annotation(ref):
    return dict(namespace='independent.example', type='catalog_note', ref=ref,
                content={'category': 'example'})


def stop(ref):
    return dict(namespace=market.NAMESPACE, type='stop_sharing', ref=ref,
                content={'action': 'withdraw'})


def verify(source, request, raw, js):
    check(raw[:4] == b'\x01\x00\x00\x00', 'transaction version')
    rows = outputs(raw)
    check(len(rows) == 2 and rows[1][0] == 0, 'zero-value memo')
    script = rows[1][1]
    env = parse_script(script, source['txid'], source['vout'], source['address'])
    check(set(env) == {'version', 'namespace', 'type', 'ref', 'content', 'auth'} and
          env == dict(request, version=1, auth=env['auth']), 'six fields')
    check(js('decode', source=source, script=script.hex()) == env, 'independent decode')
    check(sdk.verify_transaction(source, env, RATE, raw.hex()) and
          js('check', source=source, hex=raw.hex(), envelope=env, rate=RATE)['valid'],
          'native signature and publisher proof')
    if request['type'] == 'listing':
        body = market.read_listing(source, env)
        check(set(body) == {'description', 'price', 'fingerprint', 'path', 'token'} and
              body['token'] == '', 'private token must not be published')
        edited = dict(env, content=dict(body, price=body['price'] + 1))
        check(not sdk.verify_record(source, edited) and
              not js('verify', source=source, envelope=edited)['valid'], 'edited offer')
    return env


def offline(seller, observer, js):
    # These mock outpoints are used for encoding tests only, never submitted.
    source = dict(address=seller.address, txid='01' * 32, vout=0, value=1_000_000)
    offer = sdk.build_record(seller, source, listing(), RATE)
    verify(source, listing(), bytes.fromhex(offer['hex']), js)
    other = dict(source, address=observer, txid='02' * 32)
    note = annotation(offer['txid'])
    wire = js('build', source=other, record=note, rate=RATE)
    verify(other, note, bytes.fromhex(wire['hex']), js)
    source = dict(source, txid=offer['txid'], value=source['value']-offer['fee'])
    notice = stop(offer['txid'])
    signed = sdk.build_record(seller, source, notice, RATE)
    verify(source, notice, bytes.fromhex(signed['hex']), js)
    report('offline', passed=True, broadcast=False, records=3, sixFields=True,
           privateTokenOmitted=True, editedPriceRejected=True, crossLanguage=True)


def confirm(branch, source, request, signed, js):
    rpc = branch.rpc
    previous = rpc('getbestblockhash')
    branch.confirm(signed)
    height = rpc('getblockcount')
    block, txs = read_block(rpc, height, previous)
    check(len(txs) == 2 and txs[1][0] == signed['txid'] and
          txs[1][1].hex() == signed['hex'], 'wire in confirmed block')
    env = verify(source, request, txs[1][1], js)
    check(env == signed['envelope'], 'confirmed envelope')
    report('confirmed', kind=request['type'], ref=request['ref'], txid=signed['txid'],
           block=block, height=height, sixFields=True, pythonAndJsVerified=True)
    return signed['txid']


def live(root, db, daemon, seller, observer, js):
    folder = root/'fast'
    addresses = [seller.address, observer]
    locks = [bytes.fromhex(pq.lock_hex(address)) for address in addresses]
    with node(daemon, folder, expected_genesis=FAST_HASH) as rpc:
        check(rpc('getconnectioncount') == 0, 'only a standalone fast node is allowed')
        rewards, proof = prefund(rpc, locks)
        report('prefunded', **proof)
        branch = Branch(rpc, locks[0], {})
        with sdk.Client(rpc, db) as index:
            index.sync()
            source, other = [index.source(address, txid(raw), 0)
                             for address, raw in zip(addresses, rewards)]
            signed = index.publish(seller, source, listing(), RATE)
            index.sync()
            check(index.get(signed['txid']) is None, 'pending record must stay invisible')
            offer = confirm(branch, source, listing(), signed, js)
            index.sync()
            listed = index.get(offer)
            check(listed and listed['author'] == seller.address and
                  listed['content'] == listing()['content'], 'confirmed offer')
            change = index.source(seller.address, offer, 0)
            before = index.snapshot()
        # Leave the local index disconnected while two more records are confirmed.
        note = annotation(offer)
        signed = js('publish', rpc=rpc, source=other, record=note, rate=RATE)
        linked = confirm(branch, other, note, signed, js)
        notice = stop(offer)
        signed = sdk.publish(rpc, seller, change, notice, RATE)
        withdrawn = confirm(branch, change, notice, signed, js)
        tip = rpc('getbestblockhash')

    with sdk.Client(None, db) as reader:
        check(reader.snapshot() == before and reader.get(withdrawn) is None, 'offline snapshot')
    with node(daemon, folder, expected_genesis=FAST_HASH) as rpc:
        check(rpc('getbestblockhash') == tip and rpc('getconnectioncount') == 0, 'restart')
        with sdk.Client(rpc, db) as index:
            delta = index.sync()
            check(delta['added'] == 2 and delta['removed'] == 0 and
                  delta['records'] == 3 and not delta['rejected'], 'catch up')
            note_row, stop_row = index.get(linked), index.get(withdrawn)
            check(index.get(offer) == listed and note_row['author'] == observer and
                  stop_row['author'] == seller.address and observer != seller.address,
                  'separate publishers and unchanged original')
            for filters, expected in [
                (dict(ref=offer), [note_row, stop_row]),
                (dict(ref=offer, namespace=market.NAMESPACE, kind='stop_sharing',
                      address=seller.address), [stop_row]),
                (dict(ref=offer, namespace=market.NAMESPACE, kind='stop_sharing',
                      address=observer), []),
            ]:
                check(index.history(**filters) == js('query', filters=filters) == expected,
                      'independent query')
            state = index.snapshot()
            check(index.sync()['added'] == 0 and index.snapshot() == state, 'idempotent sync')
        with sdk.Client(rpc, root/'rebuilt.sqlite') as fresh:
            result = fresh.sync()
            check(result['added'] == result['height']+1 and fresh.snapshot() == state,
                  'full index rebuild')
    report('replay', blocksCaughtUp=delta['added'], totalBlocks=result['added'],
           records=result['records'], tip=tip, snapshotSha256=sha256(canonical(state)).hexdigest(),
           readOnlyWhileDisconnected=True, rebuiltEqual=True, originalRetained=True,
           publisherFiltered=True, pendingExcluded=True, privateTokenOmitted=True,
           editedPriceRejected=True, storageAndDisplayTested=False)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument('--offline', action='store_true')
    mode.add_argument('--daemon', type=Path)
    cli.add_argument('--scratch', type=Path, required=True)
    opt = cli.parse_args()
    check(__debug__ and pq.network == FAST_NAME and pq.genesis == FAST_HASH, 'fast-v4 only')
    check(opt.scratch.is_absolute() and not opt.scratch.is_symlink() and
          opt.scratch.is_dir() and opt.scratch.stat().st_uid == os.getuid()
          and not opt.scratch.stat().st_mode & 0o077, 'private scratch directory required')
    root = Path(tempfile.mkdtemp(prefix='protocol-', dir=opt.scratch))
    db = root/'active.sqlite'
    with closing(sdk.create_wallet()) as seller, javascript(root, db) as (observer, js):
        if opt.offline:
            offline(seller, observer, js)
            return
        daemon = opt.daemon.resolve(strict=True)
        report('start', network=pq.network, run=root.name, daemon=sha256(daemon.read_bytes()).hexdigest())
        live(root, db, daemon, seller, observer, js)
    report('complete', passed=True, broadcast=True, network=pq.network, stopped=True)


if __name__ == '__main__':
    main()
