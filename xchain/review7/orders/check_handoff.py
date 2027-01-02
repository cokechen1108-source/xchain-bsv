"""Stage 1. Synthetic local offers, a fake node and a fresh test ledger only."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders.seller import Seller
from xchain.review1.wallet.relay import relay
from xchain.review2.field.check import Fixture


def refused(call, reason=''):
    try:
        call()
    except ValueError as exc:
        assert reason in str(exc)
    else:
        raise AssertionError('expected rejection')


def exercise(base, buyer, seller):
    ledger, receipt = base/'ledger', base/'outside'/'checkout.json'
    receipt.parent.mkdir(mode=0o700)
    Seller.initialize(ledger, receipt=receipt)
    rpc = Fixture()
    source = dict(txid='01'*32, vout=0, value=20_000_000, address=buyer.address)
    rpc.coins[source['txid'], 0] = (source, 550)
    service = Seller(ledger, seller, rpc, receipt=receipt)
    joint = sdk.joint_address(buyer.address, seller.address)
    parent = sdk.payment(source, joint, 10_000_000, 1000)
    proof = sdk.sign_plan(buyer, parent)
    lock = sdk.combine(parent, [proof])
    coin = dict(parent['outputs'][0], txid=lock['txid'], vout=0)
    height = rpc.height + 1
    refund = sdk.refund(coin, buyer.address, 1000, height)
    buyer_share = sdk.sign_plan(buyer, refund)
    answer = service.prepare(parent, refund, buyer_share)
    assert service.prepare(parent, refund, buyer_share) == answer
    bundle = dict(transaction=lock, lockPlan=parent, lockShare=proof, refund=answer)
    # Two independently valid parent signatures in an offline control. The
    # buyer cannot substitute the other parent for the one fixed in the refund.
    other = sdk.sign_plan(buyer, parent)
    other_lock = sdk.combine(parent, [other])
    assert other_lock['txid'] != lock['txid']
    variants = [
        {key: val for key, val in bundle.items() if key != 'refund'},
        dict(bundle, lockShare=other, transaction=other_lock),
        dict(bundle, refund=dict(answer, shares=[buyer_share])),
        dict(bundle, refund=dict(answer, transaction=dict(answer['transaction'], fee=0))),
        dict(bundle, refund=dict(answer, plan=dict(refund, sequence=0xffffffff))),
        dict(bundle, refund=dict(answer, plan=dict(refund, version=2))),
        dict(bundle, refund=dict(answer, plan=dict(refund, buyer=seller.address))),
        dict(bundle, refund=dict(answer, plan=dict(refund, locktime=refund['locktime']+1))),
    ]
    for variant in variants:
        refused(lambda: relay(rpc, variant, 'lock'))
    assert not rpc.sent
    assert relay(rpc, bundle, 'lock') == lock['txid']
    assert rpc.sent == [lock['hex']]
    print(json.dumps(dict(event='relay', rejected=len(variants), rejectedSubstitute=True,
                          sentBeforeValid=0, originalBytesOnly=True)), flush=True)

    rpc.coins.pop((source['txid'], 0))
    rpc.coins[lock['txid'], 0] = coin, height
    rpc.height = height + 5
    bids = {}
    for amount in (20_000, 30_000, 50_000):
        plan = sdk.cumulative(coin, seller.address, amount, 1000)
        bids[amount] = plan, sdk.sign_plan(buyer, plan)
    service.accept(*bids[20_000])
    order, head, seal = service.store._paths(coin)
    old = order.read_bytes(), head.read_bytes()
    initial_receipt = receipt.read_bytes()
    service.accept(*bids[50_000])
    watcher = Seller(ledger, seller.address, rpc, receipt=receipt)
    assert watcher.status(coin)['highest'] == 50_000
    recent = order.read_bytes(), head.read_bytes()
    assert initial_receipt == receipt.read_bytes() and not seal.exists()
    # Roll back just this test order and its local checksum before checkout.
    order.write_bytes(old[0])
    head.write_bytes(old[1])
    with patch.object(sdk, 'sign_plan', side_effect=AssertionError('unexpected signing')) as sign:
        refused(lambda: service.accept(*bids[30_000]), '回退')
        refused(lambda: service.freeze(coin), '回退')
        refused(lambda: service.checkout(coin), '回退')
        refused(lambda: service.tick(coin), '回退')
        refused(lambda: service.prepare(parent, refund, buyer_share), '回退')
        refused(lambda: watcher.status(coin), '回退')
        assert sign.call_count == 0 and not seal.exists() and rpc.sent == [lock['hex']]
        # The independent receipt has not recorded an unsealed offer. A fresh
        # process with no prior knowledge cannot detect the same rollback.
        cold = Seller(ledger, seller.address, rpc, receipt=receipt)
        assert cold.status(coin)['highest'] == 20_000
    order.write_bytes(recent[0])
    head.write_bytes(recent[1])
    assert service.status(coin)['highest'] == 50_000
    service.freeze(coin)
    done = service.checkout(coin)
    assert done['highest'] == 50_000 and done['state'] == 'SENT' and len(rpc.sent) == 2
    print(json.dumps(dict(event='openOrder', blockedActiveRollback=True, observed=50_000,
                          stale=20_000, intermediateRejected=30_000, staleSignatures=0,
                          staleSends=0, coldRollbackDetected=False, finalHighest=done['highest'])))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    directory = Path(tempfile.mkdtemp(prefix='handoff-', dir=Path(os.environ['S']).resolve(strict=True)))
    with closing(sdk.create_wallet()) as a, closing(sdk.create_wallet()) as b:
        exercise(directory, a, b)
