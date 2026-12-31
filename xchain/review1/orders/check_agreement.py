"""Offline signing and I/O interruption tests. Real test identities, no sockets or exported secrets."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import sys
import subprocess
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from xchain.m2 import sdk
from . import check_messages as msgs, ledger
from .check_sdk import denied
from .check_split import Chain
from .seller import Seller


class Shop:
    def __init__(self, home, buyer, seller, backend=Seller):
        self.backend = backend
        self.root, self.receipt = home/'ledger', home/'receipt'
        home.mkdir(mode=0o700)
        self.rpc = Chain()
        self.h = self.rpc.height+1
        self.buyer, self.seller = buyer, seller
        self.joint = sdk.joint_address(buyer.address, seller.address)
        backend.initialize(self.root, receipt=self.receipt)

    def start(self):
        return self.backend(self.root, self.seller, self.rpc, receipt=self.receipt)

    def request(self, i=1):
        parent = dict(address=self.buyer.address, txid=f'{i:064x}', vout=0, value=2_000_000)
        self.rpc.coins[parent['txid'], 0] = parent, self.h-2
        lock = sdk.payment(parent, self.joint, 1_000_001, 1000)
        tx = sdk.combine(lock, [sdk.sign_plan(self.buyer, lock)])
        source = dict(lock['outputs'][0], txid=tx['txid'], vout=0)
        plan = sdk.refund(source, self.buyer.address, 1000, self.h, 0)
        return lock, plan, sdk.sign_plan(self.buyer, plan)

    def confirm(self, count):
        sources = []
        for i in range(count):
            request = self.request(i+1)
            self.start().prepare(*request)
            source = request[1]['source']
            self.rpc.coins[source['txid'], 0] = source, self.h
            sources.append(source)
        self.rpc.height = self.h+5
        return sources

    def bid(self, source, amount, device=0):
        plan = sdk.cumulative(source, self.seller.address, amount, 1000)
        share = sdk.sign_plan(self.buyer, plan)
        return plan, share, msgs.message(self.buyer, plan, share, 'payment', device=device)

    def note(self, kind, source, **kwargs):
        return sdk.order_message(self.buyer, kind, source, self.buyer.address, self.seller.address, **kwargs)


def faults(path, buyer, owner):
    events = []
    stages = ('intent', 'signed')
    writes = ('private-stage', 'external-receipt', 'head', 'order')
    original = os.replace
    for point in range(8):
        for after in (False, True):
            shop = Shop(path/f'fault-{point}-{after}', buyer, owner)
            request = shop.request()
            source = request[1]['source']
            calls = []

            def fail(a, b):
                index = len(calls)
                calls.append(b)
                if index == point and not after:
                    raise OSError('before replace')
                original(a, b)
                if index == point:
                    raise OSError('after replace')

            returned = []
            with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
                try:
                    with patch.object(ledger.os, 'replace', side_effect=fail):
                        returned.append(shop.start().prepare(*request))
                except OSError:
                    pass
                assert not returned and len(calls) == point+1
                full = shop.start().prepare(*request)
                assert full == shop.start().prepare(*request) == shop.start().refund_copy(source)
                assert sdk.verify_transaction(full['plan'], full['shares'], full['transaction'])
                assert not shop.rpc.sent and signing.call_count == (2 if point == 4 and not after else 1)
                events.append(dict(stage=stages[point//4], write=writes[point%4], after=after,
                                   attempts=signing.call_count, issuedVariants=1, sent=0))
    shop = Shop(path/'repeat-fault', buyer, owner)
    request = shop.request()
    source = request[1]['source']
    with patch.object(sdk, 'sign_plan', side_effect=OSError('signing interrupted')):
        for _ in range(2):
            try:
                shop.start().prepare(*request)
            except OSError:
                pass
            else:
                raise AssertionError('interruption returned a refund')
            assert shop.start().status(source)['phase'] == 'PREPARING'
    denied(shop.start().prepare, request[0], request[1], sdk.sign_plan(buyer, request[1]))
    valid = shop.start().prepare(*request)
    assert shop.start().refund_copy(source) == valid
    # Recreate the exact legacy head-only marker. No proof of non-release is assumed.
    shop = Shop(path/'legacy', buyer, owner)
    lock, plan, share = shop.request()
    source = plan['source']
    shares = [share, sdk.sign_plan(owner, plan)]
    packet = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
    store = shop.start().store
    with store.writer():
        before = store._verify()
        marker = sha256(ledger.encoded(['pending-refund', lock, plan, share, 30])).digest()
        ledger._exclusive(store._paths(source)[1], marker)
        store._refresh(before)
    denied(shop.start().prepare, lock, plan, share)
    unaffected = shop.request(2)
    assert shop.start().prepare(*unaffected)['transaction']
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        denied(shop.start().reconcile_refund, lock, dict(packet, transaction={}))
        shop.start().reconcile_refund(lock, packet)
        assert shop.start().refund_copy(source) == packet and not signing.called
        assert not shop.rpc.sent
    # A confirmed alternate spend can end a private interruption without
    # inventing the missing original. Current UTXO absence alone never suffices.
    shop = Shop(path/'spent', buyer, owner)
    lock, plan, share = shop.request()
    request = dict(lockPlan=lock, refundPlan=plan, buyerRefundShare=share)
    parent = lock['source']
    with patch.object(sdk, 'sign_plan', side_effect=OSError('simulated interruption')):
        try:
            shop.start().prepare(lock, plan, share)
        except OSError:
            pass
        else:
            raise AssertionError('no interruption')
    assert shop.start().audit_refund(request)['originalSourceLive']
    pay = sdk.payment(parent, owner.address, 20_000, 1000)
    shares = [sdk.sign_plan(buyer, pay)]
    spent = dict(plan=pay, shares=shares, transaction=sdk.combine(pay, shares))
    del shop.rpc.coins[parent['txid'], 0]
    denied(lambda: shop.start().audit_refund(request, spent=spent, height=shop.h-1))
    shop.rpc.coins[spent['transaction']['txid'], 0] = pay['outputs'][0], shop.h-1
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        result = shop.start().audit_refund(request, spent=spent, height=shop.h-1)
        assert result['state'] == 'SOURCE_SPENT'
        denied(shop.start().prepare, lock, plan, share)
        assert not signing.called and not shop.rpc.sent
    return events


def previous(path, buyer, owner):
    commit = 'de996b4d21c5cee713e5e9bd8443cc48f194e576'
    folder = path/'prior_seller'
    folder.mkdir(mode=0o700)
    for name in ('seller', 'ledger', 'network', 'window', 'history'):
        data = subprocess.check_output(['git', 'show', f'{commit}:xchain/review1/orders/{name}.py'])
        ledger._exclusive(folder/(name + '.py'), data)
    sys.path.insert(0, str(path))
    try:
        from prior_seller.seller import Seller as Prior
    finally:
        sys.path.pop(0)
    shop = Shop(path/'old-orders', buyer, owner, backend=Prior)
    a, b, c, d = shop.confirm(4)
    old = shop.start()
    for source in (a,b,c,d):
        old.accept(*shop.bid(source, 50_000)[:2])
        if source != a:
            old.freeze(source)
    old.refund_only(b, confirmation=old.preview_refund_only(b)['confirmation'])
    sealed = old.checkout(c)
    wire = shop.rpc.sent[-1]
    original = {src['txid']:old.store._paths(src)[0].read_bytes() for src in (a,b,c,d)}
    shop.backend = Seller
    service = shop.start()
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        denied(service.checkout, a)
        denied(service.checkout, d)
        assert service.tick(d)['state'] == 'WAIT_ACK'
        assert service.tick(b)['state'] == 'REFUND_ONLY'
        assert service.tick(c)['claimId'] == sealed['claimId'] and shop.rpc.sent[-1] == wire
        assert not signing.called
        denied(service.freeze, b)
        service.refund_only(b, confirmation=service.preview_refund_only(b)['confirmation'])
        notification = service.refund_message(b)
        ack = shop.note('refund-ack', b, reply=sdk.order_digest(notification))
        assert service.confirm_refund(b, ack)['refundAgreed']
        assert shop.start().status(b)['refundAgreed']
        for source in (a,d):
            msgs.finish_freeze(service, source, buyer)
            assert service.checkout(source)['highest'] == 50_000
        assert signing.call_count == 2
    for src in (a,b,c,d):
        data = service.store._paths(src)[0]
        assert data.with_suffix('.before-handshake').read_bytes() == original[src['txid']]
        assert json.loads(data.read_bytes())['upgrade']['original'] == sha256(original[src['txid']]).hexdigest()
    return dict(commit=commit, exactLegacyOriginals=4, sealedReplayedWithoutSignature=True,
                legacyRefundAgreement=True, openAndFrozenRequiredAck=True)


def exercise(path, buyer, owner):
    shop = Shop(path/'flows', buyer, owner)
    service = shop.start()
    a, b, c, d, e, f, g, h, i, j = shop.confirm(10)
    low, high = shop.bid(a, 20_000), shop.bid(a, 50_000)
    service.accept(*low)
    assert service.freeze(a)['state'] == 'WAIT_ACK'
    request = service.freeze_request(a)
    assert shop.start().freeze_request(a) == request
    denied(service.checkout, a)
    denied(shop.start().checkout, a)
    assert shop.start().tick(a)['state'] == 'WAIT_ACK' and not shop.rpc.sent
    reply = msgs.message(buyer, *high[:2], 'higher', sdk.order_digest(request))
    higher = dict(plan=high[0], share=high[1], transaction=None, message=high[2])
    denied(service.acknowledge, a, dict(reply, network='wrong'), higher)
    denied(service.acknowledge, a, dict(reply, amount=100), higher)
    denied(service.acknowledge, b, reply, higher)
    service.acknowledge(a, reply, higher)
    assert shop.start().acknowledge(a, reply, higher)['highest'] == 50_000
    latest = service.freeze_request(a)
    assert request != latest and latest['amount'] == 50_000
    denied(service.acknowledge, a, msgs.message(buyer, *low[:2], 'ack', sdk.order_digest(request)))
    agreed = msgs.message(buyer, *high[:2], 'ack', sdk.order_digest(latest))
    assert service.acknowledge(a, agreed)['state'] == 'ACKED'
    assert shop.start().acknowledge(a, agreed)['state'] == 'ACKED'
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        shop.rpc.timeout = True
        assert shop.start().tick(a)['state'] == 'RETRY'
        shop.rpc.timeout = False
        assert shop.start().tick(a)['state'] == 'SENT'
        assert shop.rpc.sent[-2] == shop.rpc.sent[-1] and signing.call_count == 1
        assert service.status(a)['highest'] == 50_000
        denied(service.preview_refund_only, a)
    # Seller initiated, delayed freeze acknowledgment no longer valid.
    offer = shop.bid(b, 10_000)
    service.accept(*offer)
    service.freeze(b)
    late = msgs.message(buyer, *offer[:2], 'ack', sdk.order_digest(service.freeze_request(b)))
    state = service.refund_only(b, confirmation=service.preview_refund_only(b)['confirmation'])
    assert not state['refundAgreed']
    denied(service.acknowledge, b, late)
    request = service.refund_message(b)
    assert shop.start().refund_message(b) == request
    response = shop.note('refund-ack', b, reply=sdk.order_digest(request))
    assert service.confirm_refund(b, response)['refundAgreed']
    assert shop.start().tick(b)['refundAgreed']
    denied(service.accept, *shop.bid(b, 20_000))
    # Buyer initiated.
    request = shop.note('refund-request', c)
    key = service.preview_refund_only(c)['confirmation']
    state = service.refund_only(c, confirmation=key, request=request)
    assert state['refundAgreed'] and service.refund_message(c)['reply'] == sdk.order_digest(request)
    assert shop.start().refund_only(c, confirmation=key, request=request)['refundAgreed']
    # A request, freeze acknowledgment and a split are checked under one lock.
    races = []
    for which, source in zip(('manual', 'auto', 'split'), (d,e,f)):
        if which != 'split':
            service.accept(*shop.bid(source, 40_000))
            msgs.finish_freeze(service, source, buyer)
        else:
            plan = sdk.proportional(source, buyer.address, 4567, 1000)
            share = sdk.sign_plan(buyer, plan)
            frozen = msgs.message(buyer, plan, share, 'split')
            token = service.preview_split(plan, share, frozen=frozen)['confirmation']
        key = service.preview_refund_only(source)['confirmation']
        barrier = threading.Barrier(2)

        def run(is_refund):
            seller = shop.start()
            barrier.wait(timeout=5)
            try:
                if is_refund:
                    return seller.refund_only(source, confirmation=key)
                if which == 'manual':
                    return seller.checkout(source)
                if which == 'auto':
                    return seller.tick(source)
                return seller.split(plan, share, frozen=frozen, confirmation=token)
            except ValueError:
                return None

        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing, ThreadPoolExecutor(2) as pool:
            previous = len(shop.rpc.sent)
            list(pool.map(run, (True, False)))
            state = shop.start().status(source)
            assert bool(state['claimId']) != (state['state'] == 'REFUND_ONLY')
            assert len(shop.rpc.sent) - previous == signing.call_count == int(bool(state['claimId']))
            races.append(dict(kind=which, signatures=signing.call_count, result=state['state']))
    old = shop.bid(g, 20_000)
    offer = shop.bid(i, 12_000)
    service.accept(*offer)
    msgs.finish_freeze(service, i, buyer)
    freeze = service.freeze_request(i)
    stale = service.store.read(i)['ack']
    cert = shop.note('device', h, device=2)
    assert service.register_device(h, cert)['device'] == 2
    denied(shop.start().register_device, h, shop.note('device', h, device=1))
    denied(shop.start().accept, *old)
    denied(shop.start().accept, *old[:2])
    denied(shop.start().acknowledge, i, stale)
    denied(shop.start().checkout, i)
    assert shop.start().tick(i)['state'] == 'WAIT_ACK'
    updated = msgs.message(buyer, *offer[:2], 'ack', sdk.order_digest(freeze), device=2)
    assert shop.start().acknowledge(i, updated)['state'] == 'ACKED'
    assert shop.start().checkout(i)['highest'] == 12_000
    for src in (g, h, j):
        service.accept(*shop.bid(src, 40_000, 2))
    shop.rpc.height = shop.h + 25
    assert shop.start().tick(g)['phase'] == 'OPEN'
    shop.rpc.height += 1
    assert shop.start().tick(g)['state'] == 'WAIT_ACK'
    assert shop.start().tick(g)['state'] == 'WAIT_ACK'
    before = len(shop.rpc.sent)
    shop.rpc.height = shop.h + 31
    assert service.tick(g)['state'] == 'REFUND_ONLY'
    denied(service.checkout, g)
    assert len(shop.rpc.sent) == before
    return dict(offline=True, realTemporaryKeys=True, newerBid=50_000, oldBid=20_000,
                beforeAckSignatures=0, expiredAttempts=0, freezeLead=5, staleDeviceAcrossOrders=True,
                refundRequestsBothWays=True, lateAckBlocked=True, interruptedTwice=True,
                newDeviceAcknowledgedOldFreeze=True, unsignedDeviceRejected=True, alternateSpendAudited=True,
                legacyRefundReconciled=True, races=races)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    home = Path(tempfile.mkdtemp(prefix='agreement-', dir=Path(os.environ['S']).resolve(strict=True)))
    buyer, owner = sdk.create_wallet(), sdk.create_wallet()
    try:
        print(json.dumps(dict(exercise(home, buyer, owner), previous=previous(home, buyer, owner),
                              interrupts=faults(home, buyer, owner))))
    finally:
        sdk.destroy_wallet(buyer)
        sdk.destroy_wallet(owner)
