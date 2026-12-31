"""Offline seller regression. Real test signatures, simulated chain, no network or secret logging."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Barrier
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders import check_messages as msgs
from xchain.review1.wallet import seller_console
from xchain.review2.field.check import Fixture
from .check_sdk import denied
from .ledger import encoded
from .seller import CLOSURE_DOMAIN, Seller


class Chain(Fixture):
    timeout = False
    conflict = None
    queued = None

    def __call__(self, method, *args):
        if method == 'gettxout' and args[0] == self.conflict and args[2]:
            return None
        if method == 'getrawmempool' and self.queued:
            return [self.queued]
        result = super().__call__(method, *args)
        if self.timeout and method == 'sendrawtransaction':
            raise TimeoutError()
        return result


def run(path, buyer, owner):
    chain = Chain()
    receipt, root = path/'independent', path/'seller'
    Seller.initialize(root, receipt=receipt)

    def restart(rate=1000, who=owner):
        return Seller(root, who, chain, receipt=receipt, rate=rate)

    for rate in (None, True, 0, -1, 1.0, 100_000_001):
        denied(restart, rate)
    service = restart()
    joint = sdk.joint_address(buyer.address, owner.address)
    height = chain.height + 1
    offers = []
    for index in range(1, 9):
        parent = dict(address=buyer.address, txid=f'{index:064x}', vout=0, value=2_000_000)
        chain.coins[parent['txid'], 0] = parent, height-2
        lock = sdk.payment(parent, joint, 1_000_001, 1000)
        tx = sdk.combine(lock, [sdk.sign_plan(buyer, lock)])
        source = dict(lock['outputs'][0], txid=tx['txid'], vout=0)
        plan = sdk.refund(source, buyer.address, 1000, height, 0)
        share = sdk.sign_plan(buyer, plan)
        args = (lock, plan, share)
        if index == 8:
            original = service.store.prepare_write
            def fault(src, value):
                if value['phase'] == 'OPEN':
                    raise OSError()
                return original(src, value)
            with patch.object(service.store, 'prepare_write', side_effect=fault), \
                    patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
                try:
                    service.prepare(*args)
                except OSError:
                    pass
                else:
                    raise AssertionError('fault injection failed')
                # No signature was ever returned. The complete saved request
                # authorizes resumption, and every later retry returns those bytes.
                recovered = restart().prepare(*args)
                assert restart().prepare(*args) == recovered
                assert signing.call_count == 2
            break
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
            for invalid in (dict(plan, version=2), dict(plan, locktime=0), dict(plan, sequence=0xffffffff),
                            dict(plan, outputs=[dict(plan['outputs'][0], value=9)]),
                            dict(plan, outputs=[dict(plan['outputs'][0], address=owner.address)])):
                denied(service.prepare, lock, invalid, share)
            denied(restart(2000).prepare, *args)
            assert not signing.called
            full = service.prepare(*args)
            assert full == restart(2000).prepare(*args)
            assert signing.call_count == 1
        assert sdk.verify_transaction(plan, full['shares'], full['transaction'])
        if index == 1:
            first_refund = path/'first-refund.json'
            first_refund.write_bytes(encoded(full))
        if index == 6:
            refund_file = path/'seller-refund.json'
            refund_file.write_bytes(encoded(full))
        chain.coins[source['txid'], 0] = source, height
        offers.append(source)
    first, second, third, fourth, fifth, sixth, seventh = offers
    chain.height = height+4

    def proposal(source, bps=3333, rate=1000):
        plan = sdk.proportional(source, buyer.address, bps, rate)
        return plan, sdk.sign_plan(buyer, plan)

    def bid(source, amount, rate=1000):
        plan = sdk.cumulative(source, owner.address, amount, rate)
        share = sdk.sign_plan(buyer, plan)
        return plan, share, msgs.offer(buyer, plan, share)

    def frozen(plan, share):
        return msgs.message(buyer, plan, share, "split")

    plan, share = proposal(first)
    denied(service.preview_split, plan, share)
    chain.height += 1
    proof = frozen(plan, share)
    preview = service.preview_split(plan, share, frozen=proof)
    assert preview['highest'] == 0 and preview['fee'] == 7625
    assert preview['seller']['value'] == (first['value'] - 7625) * 3333 // 10000
    assert preview['seller']['value'] + preview['buyer']['value'] == first['value'] - 7625
    wrong, other = proposal(first, 4000)
    denied(service.preview_split, wrong, share)
    denied(service.preview_split, dict(plan, version=2), share)
    denied(lambda: service.split(wrong, other, frozen=frozen(wrong, other), confirmation=preview['confirmation']))
    denied(lambda: service.split(plan, share, frozen=proof, confirmation=None))
    assert not chain.sent and not service.store._paths(first)[2].exists()
    chain.conflict = first['txid']
    assert service.tick(first)['state'] == 'CONFLICT_PENDING'
    denied(lambda: service.split(plan, share, frozen=proof, confirmation=preview['confirmation']))
    denied(service.accept, *bid(first, 20_000))
    assert not service.store._paths(first)[2].exists()
    chain.conflict = None

    # A new bid while the operator is reading the summary invalidates that approval.
    service.accept(*bid(first, 30_000))
    denied(lambda: service.split(plan, share, frozen=proof, confirmation=preview['confirmation']))
    request = path/'buyer-proposal.json'
    request.write_bytes(encoded(dict(plan=plan, share=share, transaction=None, message=proof)))
    notification = path/'closure.json'
    denied(service.closure, first)
    with patch.object(sys.stdin, 'isatty', return_value=True), redirect_stderr(StringIO()) as prompt:
        with patch('builtins.input', return_value='取消'):
            denied(seller_console.process, service, 'split', request)
        assert not chain.sent and not service.store._paths(first)[2].exists()
        chain.timeout = True
        with patch('builtins.input', return_value='分账'), \
                patch.object(sdk, 'sign_message', wraps=sdk.sign_message) as issue:
            first_sent = seller_console.process(service, 'split', request, notification)
            assert issue.call_count == 1
        assert first_sent['state'] == 'RETRY' and first_sent['closureSaved']
        assert all(name not in encoded(first_sent) for name in (b'proof', b'publicKey', b'signature'))
        assert all(str(term) in prompt.getvalue() for term in
                   ('不会删除原退款单', '零头留给买家', '3333/10000', buyer.address, owner.address,
                    preview['fee'], preview['buyer']['value'], preview['seller']['value'], sdk.network))
    chain.timeout = False
    with patch.object(sdk, 'sign_message', wraps=sdk.sign_message) as issue:
        readonly = restart(2000, owner.address)
        notice = readonly.closure(first)
        assert set(notice) == {'lockId', 'claimId', 'proof'}
        assert notice['claimId'] == first_sent['claimId'] and notice['lockId'] == first['txid']
        message = f"{sdk.network}/{sdk.genesis}/closed/{first['txid']}/{first_sent['claimId']}"
        assert CLOSURE_DOMAIN == 'https://checkout.xchain.invalid'
        assert sdk.verify_message(CLOSURE_DOMAIN, message, notice['proof'])
        assert sdk.public_address(notice['proof']['publicKey']) == owner.address
        assert not sdk.verify_message(CLOSURE_DOMAIN, message+'0', notice['proof'])
        assert not sdk.verify_message('https://other.invalid', message, notice['proof'])
        assert notification.read_bytes() == encoded(notice) and notification.stat().st_mode & 0o777 == 0o600
        denied(seller_console.process, readonly, 'closure', first_refund, notification)
        exported = path/'recovered.json'
        summary = seller_console.process(readonly, 'closure', first_refund, exported)
        assert summary['closureSaved'] and 'proof' not in summary and not issue.called
        assert exported.read_bytes() == notification.read_bytes() and len(chain.sent) == 1
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        chain.conflict = first['txid']
        assert restart().tick(first)['state'] == 'CONFLICT_PENDING' and len(chain.sent) == 1
        chain.queued = first_sent['claimId']
        assert restart().tick(first)['state'] == 'QUEUED' and len(chain.sent) == 1
        chain.conflict = chain.queued = None
        replay = restart(2000, owner.address).tick(first)
        assert replay['state'] == 'SENT' and replay['claimId'] == first_sent['claimId']
        assert len(chain.sent) == 2 and chain.sent[0] == chain.sent[1]
        denied(service.freeze, first)
        denied(service.checkout, first)
        denied(service.preview_split, plan, share)
        assert not signing.called
    chain.height += 1
    del chain.coins[first['txid'], 0]
    for index, out in enumerate(plan['outputs']):
        chain.coins[replay['claimId'], index] = out, chain.height
    confirmed = restart().tick(first)
    assert confirmed['state'] == 'SPLIT' and not confirmed['spentAgain']
    del chain.coins[replay['claimId'], 1]
    assert service.tick(first)['spentAgain'] and len(chain.sent) == 2

    # Restore the entire earlier financial state of one still-open order. In v1
    # the two snapshots shared the same independent receipt until checkout.
    assert service.accept(*bid(second, 20_000))['highest'] == 20_000
    data, head, seal = service.store._paths(second)
    old = data.read_bytes(), head.read_bytes()
    old_receipt = receipt.read_bytes()
    assert service.accept(*bid(second, 50_000))['highest'] == 50_000
    current = data.read_bytes(), head.read_bytes()
    assert receipt.read_bytes() != old_receipt
    data.write_bytes(old[0])
    head.write_bytes(old[1])
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        denied(restart)
        denied(service.freeze, second)
        denied(service.checkout, second)
        assert not signing.called and not seal.exists()
    data.write_bytes(current[0])
    head.write_bytes(current[1])
    assert restart().status(second)['highest'] == 50_000
    msgs.finish_freeze(service, second, buyer)
    chain.conflict = second['txid']
    denied(service.checkout, second)
    assert not seal.exists()
    chain.conflict = None
    barrier = Barrier(2)

    def checkout(_):
        local = restart()
        barrier.wait(timeout=5)
        try:
            return local.checkout(second)
        except ValueError:
            return None

    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing, ThreadPoolExecutor(2) as pool:
        wins = [v for v in pool.map(checkout, range(2)) if v]
        assert len(wins) == signing.call_count == 1 and wins[0]['highest'] == 50_000
    assert restart().closure(second)['claimId'] == wins[0]['claimId']
    denied(service.preview_split, *proposal(second))

    updated = restart(2000)
    pay = bid(third, 60_000, 2000)
    denied(service.accept, *pay)
    assert updated.accept(*pay)['highest'] == 60_000
    changed = proposal(third, rate=2000)
    assert updated.preview_split(*changed, frozen=frozen(*changed))['fee'] == 2 * 7625

    # Only an explicit seller decision can give up existing accepted payments.
    denied(service.preview_refund_only, second)
    old = service.preview_refund_only(sixth)
    service.accept(*bid(sixth, 20_000))
    denied(lambda: service.refund_only(sixth, confirmation=old['confirmation']))
    with patch.object(sys.stdin, 'isatty', return_value=True), redirect_stderr(StringIO()) as prompt:
        with patch('builtins.input', return_value='取消'):
            denied(seller_console.process, service, 'refund-only', refund_file)
        assert service.tick(sixth)['state'] == 'READY'
        with patch('builtins.input', return_value='仅退款'):
            status = seller_console.process(service, 'refund-only', refund_file)
        assert status['state'] == 'REFUND_ONLY' and '永久停止' in prompt.getvalue()
    denied(restart().freeze, sixth)
    denied(restart().accept, *bid(sixth, 30_000))
    denied(restart().preview_split, *proposal(sixth))

    proposals = [proposal(fourth, bps) for bps in (1000, 8000)]
    proofs = {p["sellerBps"]: frozen(p, s) for p,s in proposals}
    approvals = [service.preview_split(*offer, frozen=proofs[offer[0]["sellerBps"]])['confirmation'] for offer in proposals]
    barrier = Barrier(2)

    def split(index):
        local = restart()
        barrier.wait(timeout=5)
        try:
            return local.split(*proposals[index], frozen=proofs[proposals[index][0]["sellerBps"]], confirmation=approvals[index])
        except ValueError:
            return None

    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing, ThreadPoolExecutor(2) as pool:
        wins = [v for v in pool.map(split, range(2)) if v]
        assert len(wins) == signing.call_count == 1 and wins[0]['state'] == 'SENT'

    # A split and a normal checkout race on exactly the same seller ledger.
    service.accept(*bid(seventh, 50_000))
    offer = proposal(seventh)
    proofs[offer[0]["sellerBps"]] = frozen(*offer)
    approval = service.preview_split(*offer, frozen=proofs[offer[0]["sellerBps"]])['confirmation']
    barrier = Barrier(2)

    def compete(is_split):
        local = restart()
        barrier.wait(timeout=5)
        try:
            if is_split:
                return local.split(*offer, frozen=proofs[offer[0]["sellerBps"]], confirmation=approval)
            msgs.finish_freeze(local, seventh, buyer)
            return local.checkout(seventh)
        except ValueError:
            return None

    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing, ThreadPoolExecutor(2) as pool:
        wins = [v for v in pool.map(compete, (True, False)) if v]
        assert len(wins) == signing.call_count == 1 and wins[0]['state'] == 'SENT'
        assert service.closure(seventh)['claimId'] == wins[0]['claimId']
    pending = proposal(fifth)
    pending_proof = frozen(*pending)
    token = service.preview_split(*pending, frozen=pending_proof)['confirmation']
    service.freeze(third)
    chain.height = height + 30
    assert restart().tick(sixth)['state'] == 'REFUND_ONLY'
    chain.height = height + 31
    count = len(chain.sent)
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        denied(lambda: service.split(*pending, frozen=pending_proof, confirmation=token))
        denied(service.checkout, third)
        for source in (second, third, fourth, fifth, sixth):
            expected = 'CLAIM_UNRESOLVED' if source in (second, fourth) else 'REFUND_ONLY'
            assert restart().tick(source)['state'] == expected
        assert not signing.called and len(chain.sent) == count
    return dict(offline=True, realTestSignatures=True, staleUnsealedBidBlocked=True,
                concurrentCheckoutSignatures=1, concurrentSplitSignatures=1,
                splitConfirmed=confirmed['state'], exactTimeoutRetry=True, deadlineNewSends=0,
                pendingConflictBlocked=True, ownQueuedRecognized=True, explicitRefundOnly=True,
                sameClosureAfterTimeout=True, noProofInStatus=True, mixedCheckoutSignatures=1,
                changedFee=15250, splitFee=7625, splitRejectedByOperator=True,
                staleConfirmationRejected=True, interruptedRefundAttempts=2, issuedRefundVariants=1)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    path = Path(tempfile.mkdtemp(prefix='split-', dir=Path(os.environ['S']).resolve(strict=True)))
    buyer, owner = sdk.create_wallet(), sdk.create_wallet()
    try:
        print(json.dumps(run(path, buyer, owner)))
    finally:
        sdk.destroy_wallet(buyer)
        sdk.destroy_wallet(owner)
