"""Real isolated fast chain. Late lock, payment window, historical outcomes and reorg."""
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders import check_messages as msgs
from xchain.review1.orders.check_node import RATE, VALUE, advance, isolated, lab, log, safe
from xchain.review1.orders.seller import Seller
from xchain.review1.orders.window import NoPaymentWindow
from xchain.review1.wallet.relay import relay
from xchain.review2.seller.check_receipt import refused

EXPECTED = 508
EARLIEST = 551


def exercise(path, binary, buyer, owner):
    root, external = path/'seller', path/'outside'/'latest'
    external.parent.mkdir(mode=0o700)
    Seller.initialize(root, receipt=external)
    script = bytes.fromhex(sdk.lock_hex(buyer.address))
    joint = sdk.joint_address(buyer.address, owner.address)

    def request(index):
        coin = lab.coinbase(lab.FIRST_REWARD + index, script)
        parent = dict(txid=lab.txid(coin), vout=0, value=lab.REWARD, address=buyer.address)
        lock = sdk.payment(parent, joint, VALUE, RATE)
        share = sdk.sign_plan(buyer, lock)
        tx = sdk.combine(lock, [share])
        source = dict(txid=tx['txid'], vout=0, value=VALUE, address=joint)
        refund = sdk.refund(source, buyer.address, RATE, EXPECTED)
        assert refund['locktime'] + 1 == EARLIEST
        return (lock, refund, sdk.sign_plan(buyer, refund)), dict(lockPlan=lock, lockShare=share,
                                                                transaction=tx, pause=30)

    def payment(source, amount):
        offer = sdk.cumulative(source, owner.address, amount, RATE)
        share = sdk.sign_plan(buyer, offer)
        return offer, share, msgs.offer(buyer, offer, share)

    def must_be_late(fn, *args):
        try:
            fn(*args)
        except NoPaymentWindow as error:
            assert '551' in str(error)
        else:
            raise AssertionError('no payment window, operation allowed')

    def fresh():
        return Seller(root, owner.address, rpc, pause=20, receipt=external)

    with isolated(binary, path/'node') as (rpc, _):
        service = Seller(root, owner, rpc, pause=20, receipt=external)
        log('environment', network=sdk.network, peers=rpc('getconnectioncount'),
            binarySha256=sha256(binary.read_bytes()).hexdigest())
        advance(rpc, EXPECTED - 1, script)
        cases = {}
        pending = []
        # Independent buyer sources. One timely signed packet is held, never
        # submitted, for all six negative relay probes. There is no duplicate send.
        for h in range(EXPECTED, 523):
            assert rpc('getblockcount') == h - 1
            eligible = max(0, 521 - (h + 5) + 1)
            if eligible:
                args, pair = request(h - EXPECTED)
                pair['refund'] = service.prepare(*args, pause=30)
                refused(lambda: service.prepare(*args, pause=20))
                tx = pair['transaction']
                assert relay(rpc, pair, 'lock') == tx['txid']
                cases[h] = pair['refund']['plan']['source']
                pending = [tx]
                if h == EXPECTED:
                    refused(lambda: service.prepare(*args, pause=True))
                    refused(lambda: service.prepare(*args, pause=30.0))
                if h == 516:
                    # Node accepts these on time but the miner delays two to H=517.
                    delayed = []
                    for index in (9, 10, 11):
                        args, packet = request(index)
                        packet['refund'] = service.prepare(*args)
                        if index == 9:
                            held = packet
                            continue
                        delayed.append(packet)
                        assert relay(rpc, packet, 'lock') == packet['transaction']['txid']
            else:
                if h == 517:
                    denied_request, _ = request(12)
                with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
                    must_be_late(service.prepare, *denied_request)
                    must_be_late(relay, rpc, held, 'lock')
                    assert not signing.called and held['transaction']['txid'] not in rpc('getrawmempool')
                pending = [p['transaction'] for p in delayed] if h == 517 else []
            lab.mine(rpc, script, [bytes.fromhex(tx['hex']) for tx in pending])
            log('window', candidate=h, firstPayment=h + 5, allowedHeights=eligible,
                sellerSigned=bool(eligible), relaySent=bool(eligible), pause=30, refund=EARLIEST)
            if h - 5 in cases:
                source = cases[h - 5]
                status = service.accept(*payment(source, 20_000))
                assert status['confirmations'] == 6 and status['highest'] == 20_000
                assert status['pause'] == 30 and status['state'] == 'READY'
                log('firstPayment', lockHeight=h - 5, acceptedAt=h, confirmations=6)
            if h == 521:
                assert service.accept(*payment(cases[508], 50_000))['remaining'] == 30
        paid = cases[508]
        refused(lambda: service.accept(*payment(paid, 60_000)))
        assert fresh().tick(paid)['state'] == 'PAUSED'
        late, offline = [p['refund']['plan']['source'] for p in delayed]
        state = service.tick(late)
        assert state['state'] == 'PAUSED' and state['height'] == 517 and state['confirmations'] == 6
        assert state['remaining'] == 29 and state['pause'] == 30
        refused(lambda: service.accept(*payment(late, 20_000)))
        log('fixedPause', startup=20, order=30, latestAccepted=521, refusedAt=522,
            changedRejected=True, latePaymentRejected=True)
        msgs.finish_freeze(service, paid, buyer)
        claim = service.checkout(paid)
        assert claim['highest'] == 50_000 and claim['state'] == 'SENT'
        raw = rpc('getrawtransaction', claim['claimId'], False)
        paid_block = lab.mine(rpc, script, [bytes.fromhex(raw)])
        expected = {523: (paid, 'PAID', dict(txid=claim['claimId'], height=523, block=paid_block))}
        assert service.tick(paid)['state'] == 'PAID'
        advance(rpc, EARLIEST - 2, script)
        refused(lambda: relay(rpc, delayed[0]['refund'], 'refund'))
        lab.mine(rpc, script)
        refunds = []
        for packet in delayed:
            refund = packet['refund']
            assert refund['plan']['source']['txid'] == packet['transaction']['txid']
            assert relay(rpc, refund, 'refund') == refund['transaction']['txid']
            refunds.append(bytes.fromhex(refund['transaction']['hex']))
        refunded_block = lab.mine(rpc, script, refunds)
        expected[551] = (late, 'REFUNDED', dict(txid=lab.txid(refunds[0]), height=551, block=refunded_block))
        log('lateRefund', submittedAtTip=515, lockHeight=517, originalLockId=late['txid'],
            unchanged=True, prematureRejected=True, refundHeight=551, noClaim=True)
        spends = []
        for height, (source, state, stamp) in expected.items():
            service = fresh()
            result = safe(service.tick(source))
            assert result['state'] == state and result['settlement'] == stamp and not result['spentAgain']
            assert safe(fresh().status(source)) == result
            log('confirmed', state=state, settlement=stamp, spentAgain=False)
            wallet, dest = (owner, buyer) if height == 523 else (buyer, owner)
            ids = [stamp['txid']] if height == 523 else [stamp['txid'], lab.txid(refunds[1])]
            for txid in ids:
                amount = round(rpc('gettxout', txid, 0, False)['value'] * 100_000_000)
                coin = dict(txid=txid, vout=0, address=wallet.address, value=amount)
                move = sdk.payment(coin, dest.address, 10_000, RATE)
                tx = sdk.combine(move, [sdk.sign_plan(wallet, move)])
                assert rpc('sendrawtransaction', tx['hex']) == tx['txid']
                spends.append(bytes.fromhex(tx['hex']))
        lab.mine(rpc, script, spends)
        for height, (source, state, stamp) in expected.items():
            for elapsed in (127, 128, 129):
                advance(rpc, height + elapsed, script)
                assert rpc('gettxout', stamp['txid'], 0, False) is None
                result = safe(fresh().tick(source))
                assert result['state'] == state and result['spentAgain'] and result['settlement'] == stamp
                assert '已再花出' in result['notice'] and fresh().status(source) == result
                log('history', state=state, elapsed=elapsed, spentAgain=True, persisted=True)
        # No monitor observed this lock or the unspent refund, no claim was ever issued.
        recovered = fresh().tick(offline)
        assert recovered['settlement']['txid'] == lab.txid(refunds[1]) and recovered['spentAgain']
        assert recovered['state'] == 'REFUNDED'
        log('missedRefund', noAnchor=True, noClaim=True, elapsed=129, recovered=True)
        # Isolated regtest fork only. The old payment must survive removal of the refund.
        for height in (551, 523):
            source, state, stamp = expected[height]
            rpc('invalidateblock', stamp['block'])
            assert rpc('getblockcount') == height - 1
            other = lab.mine(rpc, script, tag=b'alternate')
            assert other != stamp['block']
            with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
                service = Seller(root, owner, rpc, receipt=external)
                before = set(rpc('getrawmempool'))
                result = safe(service.tick(source))
                assert result['state'] == 'CHECK_REQUIRED' and '人工核对' in result['notice']
                assert 'settlement' not in result and 'spentAgain' not in result
                assert fresh().status(source) == result and fresh().tick(source) == result
                refused(lambda: service.checkout(source))
                assert not signing.called and before == set(rpc('getrawmempool'))
            if height == 551:
                assert fresh().tick(paid)['state'] == 'PAID'
            log('reorg', removed=state, height=height, replaced=True, withdrawn=True,
                persisted='CHECK_REQUIRED', signed=0, newBroadcasts=0)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    directory = Path(tempfile.mkdtemp(prefix='history-', dir=Path(os.environ['S']).resolve(strict=True)))
    buyer, seller = sdk.create_wallet(), sdk.create_wallet()
    try:
        exercise(directory, Path(os.environ['DAEMON']).resolve(strict=True), buyer, seller)
    finally:
        sdk.destroy_wallet(buyer)
        sdk.destroy_wallet(seller)
    log('complete', stopped=True, passed=True, keysInMemoryOnly=True)
