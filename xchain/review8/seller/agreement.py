"""Offline negotiated refund regressions. Temporary identities, synthetic UTXOs only."""
from contextlib import closing, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
import os
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.wallet.seller_console import process
from xchain.review8.core.inventory import inventory
from .check import Order, log, reject
from .monitor import prepare


def yes(_):
    return True


def packet(order, buyer, offer):
    sell, buy = offer['parts']
    coin = order.coin
    net = sdk.cumulative_quote(coin['value'], offer['rate'])['withChange'][1] + 10
    amount = net * sell // (sell+buy)
    plan = sdk.negotiated(coin, order.owner.address, amount, offer['rate'])
    first, second = plan['outputs']
    assert first == dict(address=buyer.address, value=net-amount)
    assert second == dict(address=order.owner.address, value=amount)
    assert sdk.verify_share(plan, offer['share'])
    shares = [sdk.sign_plan(buyer, plan), offer['share']]
    return dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))


def checks(a, b):
    o = Order(a, b)
    o.receive(20_000)
    live = o.live
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        for parts in ((0,1), (-1,2), (1,True), (.5,1), (2**53,1), (1,10**9), (10**9,1)):
            reject(live.propose, o.coin, *parts, yes)
        reject(live.propose, o.coin, 1, 1, lambda _: False)
        reject(live.propose, o.coin, 1, 1, lambda _: o.receive(30_000) or True)
        assert live.status(o.coin)['highest'] == 30_000 and not sign.called
        o.rpc.height -= 1
        reject(live.propose, o.coin, 1, 1, yes)
        o.rpc.height += 1
        assert not sign.called and len(o.rpc.sent) == 1
    log('S08-terms', invalid=7, cancelled=True, changedDuringApproval=True, fiveConfirmationsBlocked=True)

    # The same amount (even a non-highest bid) cannot reuse an ordinary buyer signature.
    net = sdk.cumulative_quote(o.coin['value'], 1000)['withChange'][1] + 10
    proposal, output = o.base/'terms', o.base/'offer'
    proposal.write_text(json.dumps(dict(source=o.coin, sellerParts=20_000, buyerParts=net-20_000)))
    notice = StringIO()
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign, redirect_stderr(notice), \
            patch('builtins.input', return_value='确认分账') as answer:
        process(live, 'propose', proposal, output)
        assert '历史双签' in notice.getvalue() and '30000' in notice.getvalue() and answer.call_count == 1
        assert o.start().tick(o.coin)['state'] == 'WAIT_BUYER'
        process(o.start(True), 'export-offer', proposal, o.base/'copy')
        assert output.read_bytes() == (o.base/'copy').read_bytes()
        reject(o.start().propose, o.coin, 1, 1, yes)
        reject(o.start().accept, *o.bids[50_000])
        reject(o.start().freeze, o.coin)
        reject(o.start().checkout, o.coin)
        assert sign.call_count == 1
    offer = json.loads(output.read_bytes())
    pending = inventory(None, ledger=o.root)
    assert not pending['incomplete'] and [r['type'] for r in pending['transactions']] == [
        '退款', '协商分账（仅卖家签字）']
    reply = packet(o, a, offer)
    old, old_share = o.bids[20_000]
    assert not sdk.verify_share(reply['plan'], old_share) and not sdk.verify_share(old, offer['share'])
    against = deepcopy(reply)
    against['shares'][0] = old_share
    reject(live.settle, against)
    against = deepcopy(reply)
    against['plan']['outputs'].reverse()
    reject(live.settle, against)
    against = deepcopy(reply)
    against['transaction']['txid'] = '00'*32
    reject(live.settle, against)
    assert len(o.rpc.sent) == 1
    signed = o.base/'signed'
    signed.write_text(json.dumps(reply))
    assert signed.stat().st_size <= 65536
    with patch.object(sdk, 'sign_plan', side_effect=AssertionError('must never sign again')):
        result = process(o.start(True), 'settle', signed)
        assert [r['type'] for r in inventory(None, ledger=o.root)['transactions']] == ['退款', '协商分账']
        assert result['state'] == 'SENT' and result['highest'] == 30_000 and result['sellerNet'] == 20_000
        reject(live.settle, reply)
        assert o.start(True).tick(o.coin)['attempts'] == 2
        assert o.rpc.sent[1:] == [reply['transaction']['hex']]*2
    log('S08-console', sameAmountIsolated=True, reexportExact=True, mismatches=3, signerCalls=1,
        originalBidKept=True, retryOriginalOnly=True)

    for sell, buy in ((1, 1), (2, 7), (99, 1), (2**53-1, 2**53-2)):
        o = Order(a, b)
        offer = o.live.propose(o.coin, sell, buy, yes)
        reply = packet(o, a, offer)
        assert o.start(True).settle(reply)['state'] == 'SENT'
    log('S08-ratio', ratios=4, withoutBid=True, remainderToBuyer=True)

    o = Order(a, b)
    o.receive(50_000)
    reply = packet(o, a, o.live.propose(o.coin, 3, 2, yes))
    o.rpc.height = o.deadline
    reject(o.live.export_offer, o.coin)
    assert o.start().status(o.coin)['state'] == 'PAUSED'
    o.observe_refund()
    reject(o.live.settle, reply)
    assert len(o.rpc.sent) == 2
    log('S08-refund', expiredExportBlocked=True, originalRefundWins=True, noFurtherRelay=True)

    o = Order(a, b)
    o.receive(20_000)
    reserve = o.live.store.reserve
    def move(*args):
        reserve(*args)
        o.rpc.height = o.deadline-3
    with patch.object(o.live.store, 'reserve', side_effect=move), patch.object(sdk, 'sign_plan') as sign:
        reject(o.live.propose, o.coin, 1, 1, yes)
        reject(o.start)
        assert not sign.called
    log('S08-cutoff', crossedDuringSync=True, signingBlocked=True, restartBlocked=True)

    desk, = prepare(a, b, 3)
    store = desk.live.store
    coins = [store.source_for(txid) for txid in store.lock_ids()]
    desk.live.propose(coins[0], 3, 2, yes)
    desk.live.freeze(coins[1])
    rows = []
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        desk.live.watch(rows.append, once=True)
        assert [r['state'] for r in rows] == ['WAIT_BUYER', 'SENT', 'READY']
        assert sign.call_count == 1 and len(desk.rpc.sent) == 4
        assert sign.call_args.args[1]['source'] == coins[1]
    log('E01-mixed', orders=3, isolatedCheckout=True, signs=1, sends=1)


if __name__ == '__main__':
    if not __debug__ or sdk.network != 'xchain-pq-fast-v4':
        raise SystemExit('only isolated fast fixtures with assertions')
    os.umask(0o077)
    with patch('socket.socket', side_effect=AssertionError('offline only')), \
            closing(sdk.create_wallet()) as buyer, closing(sdk.create_wallet()) as seller:
        checks(buyer, seller)
