"""E-01. Compare live order paths on fresh local ledgers and an in-memory test chain."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
from time import perf_counter
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders import journal, ledger
from xchain.review1.orders.seller import Seller
from xchain.review1.wallet.relay import relay
from xchain.review2.field.check import Fixture
from xchain.review8.seller.check import log, reject


class Desk:
    def __init__(self, owner):
        base = Path(tempfile.mkdtemp(dir=os.environ['S'])).resolve()
        self.root = base / 'ledger'
        self.receipt = base / 'checkout' / 'latest'
        self.events = base / 'append' / 'events'
        for folder in (self.receipt.parent, self.events.parent):
            folder.mkdir(mode=0o700)
        self.owner = owner
        self.rpc = Fixture()
        Seller.initialize(self.root, receipt=self.receipt, journal=self.events)
        self.live = self.start()

    def start(self):
        return Seller(self.root, self.owner, self.rpc, receipt=self.receipt, journal=self.events)


def prepare(buyer, owner, count, copies=1):
    """Same signed lock transactions and bids in each independently initialized ledger."""
    desks = [Desk(owner) for _ in range(copies)]
    joint = sdk.joint_address(buyer.address, owner.address)
    bids = {}
    for i in range(count):
        parent = dict(txid=f'{i+1:064x}', vout=0, value=20_000_000, address=buyer.address)
        lock = sdk.payment(parent, joint, 10_000_000, 1000)
        share = sdk.sign_plan(buyer, lock)
        tx = sdk.combine(lock, [share])
        coin = dict(lock['outputs'][0], txid=tx['txid'], vout=0)
        height = desks[0].rpc.height + 1
        refund = sdk.refund(coin, buyer.address, 1000, height)
        proof = sdk.sign_plan(buyer, refund)
        bid = sdk.cumulative(coin, owner.address, 50_000 + i, 1000)
        bids[tx['txid']] = bid, sdk.sign_plan(buyer, bid)
        for desk in desks:
            rpc = desk.rpc
            rpc.coins[parent['txid'], 0] = parent, height-50
            packet = desk.live.prepare(lock, refund, proof, pause=1)
            pair = dict(lockPlan=lock, lockShare=share, transaction=tx, refund=packet, pause=1)
            assert relay(rpc, pair, 'lock') == tx['txid']
            rpc.coins.pop((parent['txid'], 0))
            rpc.coins[coin['txid'], 0] = coin, height
    for desk in desks:
        desk.rpc.height += 6
        for plan, share in bids.values():
            assert desk.live.accept(plan, share)['highest'] == plan['outputs'][0]['value']
        assert desk.live.store.lock_ids() == sorted(bids) and len(desk.rpc.sent) == count
    return desks


def measure(desk, batch):
    live = desk.live
    store = live.store
    audit = store.journal
    before = len(desk.rpc.sent)
    rows = []
    with patch.object(audit, '_read', wraps=audit._read) as reads, \
            patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signs:
        start = perf_counter()
        if batch:
            live.watch(rows.append, once=True)
        else:
            for txid in store.lock_ids():
                rows.append(dict(lockId=txid, **live.tick(store.source_for(txid))))
        elapsed = perf_counter() - start
    assert not signs.called and len(desk.rpc.sent) == before
    assert all(r['state'] == 'READY' and r['phase'] == 'OPEN' and
               r['tip'] == desk.rpc.height and r['attempts'] == 0 for r in rows)
    return rows, dict(seconds=round(elapsed, 6), fullReads=reads.call_count,
                      signatures=signs.call_count, broadcasts=len(desk.rpc.sent)-before)


def compare(buyer, owner):
    count = 32
    single, batched = prepare(buyer, owner, count, copies=2)
    for step in (0, 1):
        single.rpc.height += step
        batched.rpc.height += step
        rows, old = measure(single, False)
        results, new = measure(batched, True)
        assert len(rows) == count and rows == results
        assert sorted(r['highest'] for r in rows) == list(range(50_000, 50_000+count))
        assert new['fullReads'] < old['fullReads']
        log('E01-monitor', orders=count, advancedBy=step, matching=True, tick=old, watch=new)
    batched.live = batched.start()
    assert measure(batched, True)[0] == rows
    log('E01-restart', orders=count, observationsPersisted=True)


def guard_fields(buyer, owner):
    desk, = prepare(buyer, owner, 2)
    store = desk.live.store
    source = store.source_for(store.lock_ids()[0])
    before = desk.events.read_bytes()
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signs:
        with store.writer():
            for field in ('best', 'phase', 'claim', 'refund', 'owner'):
                row = store.read(source)
                if field == 'best':
                    row['best']['plan']['outputs'][0]['value'] += 1
                else:
                    row[field] = 'invalid'
                reject(store.save_observations, [(source, row)])
            reject(store.save_observations, [(source, store.read(source))] * 2)
        assert not signs.called and len(desk.rpc.sent) == 2 and desk.events.read_bytes() == before
        assert desk.start().status(source) == desk.live.status(source)
    log('E01-fields', amount=True, phase=True, claim=True, refund=True, owner=True,
        duplicateRejected=True, signatures=0, broadcasts=0)


def faults(buyer, owner):
    for stage in ('between-orders', 'before-head', 'before-append', 'before-ack', 'tamper'):
        desk, = prepare(buyer, owner, 2)
        live = desk.live
        store = live.store
        desk.rpc.height += 1
        emitted = []
        writes = []
        replace = ledger._replace

        def interrupt(*args, **kwargs):
            raise OSError('simulated interruption')

        def write(path, body):
            if ((stage == 'before-head' and len(writes) == 1) or
                    (stage == 'between-orders' and len(writes) == 2)):
                interrupt()
            replace(path, body)
            writes.append(path)
            if stage == 'tamper' and len(writes) == 3:
                # Corrupt the already-written first order inside this test ledger.
                writes[0].write_bytes(writes[0].read_bytes() + b' ')

        if stage == 'before-append':
            hook = patch.object(store.journal, 'append', side_effect=interrupt)
        elif stage == 'before-ack':
            hook = patch.object(journal, '_replace', side_effect=interrupt)
        else:
            hook = patch.object(ledger, '_replace', side_effect=write)
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signs:
            with hook as fault:
                reject(live.watch, emitted.append, once=True)
                assert fault.called
            reject(desk.start)
            reject(live.watch, emitted.append, once=True)
            assert not emitted and not signs.called and len(desk.rpc.sent) == 2
        log('E01-fault', stage=stage, restartDenied=True, currentDenied=True,
            emitted=0, signatures=0, broadcasts=0)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    with closing(sdk.create_wallet()) as buyer, closing(sdk.create_wallet()) as owner:
        compare(buyer, owner)
        guard_fields(buyer, owner)
        faults(buyer, owner)
