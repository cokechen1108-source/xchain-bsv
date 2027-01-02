"""S-03/S-04/S-08. Real fast chain, local extension, temporary identities and test coins only."""
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import tempfile

from xchain.m2 import sdk
from xchain.m2.wallet import browser_qa as qa
from xchain.review1.wallet.acceptance import count, message, refused
from xchain.review3.wallet.browser import fill, relay, request, seal, seller_at
from xchain.review8.wall import accept, launch
from xchain.round3.field.common import loopback


def negotiated(a, rpc, service, coin, script, password):
    seller = service.owner
    net = sdk.cumulative_quote(coin['value'], 1000)['withChange'][1] + 10
    high, agreed = net * 4 // 5, net * 3 // 5
    fill(a, 'cumulative', coin, seller, high)
    bid = a.approve(dict(source=coin), dashboard=True)
    assert service.accept(bid['plan'], bid['share'])['highest'] == high
    assert request(a, 'cumulative', coin, seller, amount=agreed)['code'] == 'AMOUNT'
    confirmations = []

    def confirm(terms):
        assert terms['highest'] == high and terms['seller']['value'] == agreed
        assert terms['buyer']['value'] == net-agreed and terms['fee'] == coin['value']-net
        confirmations.append(terms['parts'])
        return True

    offer = service.propose(coin, 3, 2, confirm)
    assert confirmations == [[3, 2]] and service.export_offer(coin) == offer
    refused(lambda: service.freeze(coin))
    refused(lambda: service.checkout(coin))
    before = count(a.page)
    for bad in (dict(offer, parts=[2, 3]), dict(offer, rate=1001), dict(offer, share=bid['share']),
                dict(offer, source=dict(coin, vout=1))):
        assert not request(a, 'negotiated', coin, seller, agreement=bad)['ok']
    assert count(a.page) == before and not rpc('getrawmempool')
    fill(a, 'cumulative', coin, seller, high)
    a.page.select_option('#mode', 'negotiated')
    a.page.fill('#share', json.dumps(offer))
    with a.ctx.expect_page() as pending:
        a.page.click('#review')
    popup = pending.value
    popup.wait_for_selector('#approve:enabled')
    rows = popup.inner_text('#rows')
    assert all(x in rows for x in ('历史双签交易', '3 比 2', coin['txid'], seller,
               f'{high:,}', f'{agreed:,}', f'{net-agreed:,}', f'{coin["value"]-net:,}'))
    with popup.expect_event('close'):
        popup.click('#approve')
    a.page.wait_for_selector('#result')
    packet = json.loads(a.download('#download'))
    assert count(a.page) == before+1 and sdk.verify_transaction(**packet)
    assert [o['value'] for o in packet['plan']['outputs']] == [net-agreed, agreed]
    assert packet['shares'][1] == offer['share'] and not rpc('getrawmempool')
    a.page.click('#lock')
    assert a.setup(password, unlock=True) == packet['plan']['outputs'][0]['address']
    assert message(a.page, 'retrieve', source=coin, amount='negotiated')['result'] == packet
    assert request(a, 'negotiated', coin, seller, agreement=offer)['code'] == 'ALREADY_SIGNED'
    assert request(a, 'cumulative', coin, seller, amount=high+10)['code'] == 'ALREADY_SIGNED'
    assert count(a.page) == before+1
    result = service.settle(packet)
    tx = packet['transaction']['txid']
    assert result['state'] == 'SENT' and result['highest'] == high and rpc('getrawmempool') == [tx]
    refused(lambda: service.settle(packet))
    qa.mine(rpc, script, [bytes.fromhex(packet['transaction']['hex'])])
    paid = service.tick(coin)
    assert paid['state'] == 'PAID' and paid['claimId'] == tx and paid['highest'] == high
    assert rpc('gettxout', coin['txid'], 0, False) is None
    for i, out in enumerate(packet['plan']['outputs']):
        unspent = rpc('gettxout', tx, i, False)
        assert round(unspent['value'] * 100_000_000) == out['value']
        assert unspent['scriptPubKey']['hex'] == sdk.lock_hex(out['address'])
    return dict(original=high, seller=agreed, buyer=net-agreed, fee=coin['value']-net,
                confirmedAt=rpc('getblockcount'), transactions=1, sellerApprovals=len(confirmations),
                buyerNewRecords=count(a.page)-before, duplicateBlocked=True, tamperedRejected=4,
                originalRetained=True, reopened=True, competitionWarning=True)


def exercise(a, rpc, service):
    password = secrets.token_hex(24)
    address = a.setup(password)
    script = bytes.fromhex(sdk.lock_hex(address))

    def advance(target):
        while rpc('getblockcount') < target:
            qa.mine(rpc, script)
        assert rpc('getblockcount') == target

    advance(529)
    locks, wires = [], []
    for height in range(qa.FIRST_REWARD, qa.FIRST_REWARD+3):
        src = dict(address=address, txid=qa.txid(qa.coinbase(height, script)), vout=0, value=qa.REWARD)
        fill(a, 'pair', src, service.owner, 10_000_000, 530)
        a.page.fill('#pause', '10')
        req = a.approve(dict(source=src), dashboard=True)
        assert req['pause'] == 10 and req['refundPlan']['locktime']+1 == 573
        response = service.prepare(req['lockPlan'], req['refundPlan'], req['buyerRefundShare'], pause=10)
        bundle = seal(a, response)
        coin = response['plan']['source']
        assert relay(rpc, bundle, 'lock') == coin['txid']
        locks.append(coin)
        wires.append(bytes.fromhex(bundle['transaction']['hex']))
    qa.mine(rpc, script, wires)
    assert rpc('getblockcount') == 530
    existing, first, split = locks

    def pay(coin, amount):
        fill(a, 'cumulative', coin, service.owner, amount)
        part = a.approve(dict(source=coin), dashboard=True)
        assert part['transaction'] is None and sdk.verify_share(part['plan'], part['share'])
        result = service.accept(part['plan'], part['share'])
        assert result['highest'] == amount and result['deadline'] == 561

    advance(535)
    agreement = negotiated(a, rpc, service, split, script, password)
    pay(existing, 20_000)
    advance(557)
    pay(existing, 30_000)
    prior = count(a.page)
    fill(a, 'cumulative', existing, service.owner, 50_000)
    with a.ctx.expect_page() as window:
        a.page.click('#review')
    popup = window.value
    popup.wait_for_selector('#approve:enabled')
    rows = popup.inner_text('#rows')
    assert all(text in rows for text in ('第 558 块', '停止追加', '卖家在线', '后台运行',
                                        '钱包已解锁', '不代签', '不会因截止自动失效'))
    advance(558)
    with popup.expect_event('close'):
        popup.click('#approve')
    a.page.wait_for_selector('#feedback:not(:empty)')
    text = a.page.inner_text('#feedback')
    assert '停止追加' in text and '558' in text and '573' in text
    assert a.page.is_hidden('#result') and count(a.page) == prior
    assert service.status(existing)['highest'] == 30_000 and not rpc('getrawmempool')
    pay(first, 20_000)
    assert count(a.page) == prior + 1
    for coin, amount in ((existing, 30_000), (first, 20_000)):
        result = service.tick(coin)
        assert result['state'] == 'SENT' and result['highest'] == amount
    pending = rpc('getrawmempool')
    assert len(pending) == 2
    qa.mine(rpc, script, [bytes.fromhex(rpc('getrawtransaction', txid, False)) for txid in pending])
    assert all(service.tick(coin)['state'] == 'PAID' for coin in locks)
    return dict(lockHeight=530, earliestRefund=573, pause=10, deadline=561,
                lastAddition=557, opened=557, clicked=558, blocked=True, noJournalGrowth=True,
                unlockNoticeVisible=True, firstAccepted=558, paidAt=rpc('getblockcount'),
                paidAmounts=[30_000, 20_000], negotiated=agreement)


def main():
    if not __debug__ or sdk.network != launch.FAST:
        raise SystemExit('仅允许本机快测环境并开启断言')
    launch.protect()
    os.umask(0o077)
    root = Path(tempfile.mkdtemp(prefix='window-', dir=accept.LAB.resolve(strict=True)))
    with accept.fixture(False, root) as (rpc, port), closing(sdk.create_wallet()) as seller:
        args = launch.parser().parse_args([
            'browser', '--chrome', os.environ['CHROME'], '--extension', str(accept.LAB/'m2'),
            '--network', sdk.network, '--data', str(root/'node'), '--port', str(port),
            '--profile', str(root/'profile'), '--check'])
        reader = loopback(args.data, port, sdk.network, sdk.genesis)
        with qa.sync_playwright() as play, launch.connected(play, args, reader) as pages:
            result = exercise(accept.profile(pages[0]), rpc, seller_at(root, seller, rpc))
    print(json.dumps(dict(result, passed=True, network=sdk.network, peers=0, stopped=True)))


if __name__ == '__main__':
    main()
