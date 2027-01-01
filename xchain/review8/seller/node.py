"""Round 8 adaptation of review1.orders.check_node, preserving all isolated node cases."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders.check_node import (
    CASES, H, RATE, VALUE, advance, check_receipt, denied, isolated, lab, log, manual_final,
    reject_block, safe, watch_result)
from xchain.review1.orders.seller import Seller, EXPIRED


def exercise(binary, path, buyer, seller):
    root, data = path/'store', path/'node'
    external = path/'independent'/'current.json'
    external.parent.mkdir(mode=0o700)
    Seller.initialize(root, receipt=external)
    lock = bytes.fromhex(sdk.lock_hex(buyer.address))
    joint = sdk.joint_address(buyer.address, seller.address)
    refunds, sources, funding = {}, {}, []

    def reward(index):
        raw = lab.coinbase(lab.FIRST_REWARD + index, lock)
        return dict(txid=lab.txid(raw), vout=0, address=buyer.address, value=lab.REWARD)

    def bid(name, amount, rate=RATE):
        plan = sdk.cumulative(sources[name], seller.address, amount, rate)
        return plan, sdk.sign_plan(buyer, plan)

    def recovered(port, stage, expected, faults=None):
        result = subprocess.run([sys.executable, '-m', 'xchain.review1.orders', '--root', root,
                                 '--receipt', external,
                                 '--datadir', data, '--port', str(port), '--address', seller.address,
                                 '--once'], text=True, capture_output=True, timeout=30)
        if stage in ('corrupt', 'missing'):
            assert result.returncode != 0 and not result.stdout and '停止核账' in result.stderr
            return
        return watch_result(result, stage, expected, faults or {})

    with isolated(binary, data) as (rpc, port):
        backend = Seller(root, seller, rpc, receipt=external)
        log('identity', network=sdk.network, genesis=sdk.genesis, peers=rpc('getconnectioncount'),
            binarySha256=sha256(binary.read_bytes()).hexdigest(), H=H)
        advance(rpc, H-15, lock)
        for i, name in enumerate(CASES):
            if i == 1:
                advance(rpc, H-1, lock)
            parent = sdk.payment(reward(i), joint, VALUE, RATE)
            tx = sdk.combine(parent, [sdk.sign_plan(buyer, parent)])
            source = dict(txid=tx['txid'], vout=0, value=VALUE, address=joint)
            sources[name] = source
            height = {'delayed': H-14, 'reserve': H-2}.get(name, H)
            plan = sdk.refund(source, buyer.address, RATE, height, 1 if name == 'late' else 0)
            share = sdk.sign_plan(buyer, plan)
            for invalid in (dict(plan, version=2), dict(plan, locktime=0), dict(plan, sequence=0xffffffff)):
                denied(backend.prepare, parent, invalid, share)
            if name == 'early':
                invalid = sdk.payment(dict(reward(i), value=lab.REWARD-1), joint, VALUE, RATE)
                denied(backend.prepare, invalid, plan, share)
                for target, address in [(H+100, source), (H-50, source), (H, dict(source, txid=reward(2)['txid']))]:
                    invalid = sdk.refund(address, buyer.address, RATE, target)
                    denied(backend.prepare, parent, invalid, sdk.sign_plan(buyer, invalid))
            receipt = backend.prepare(parent, plan, share)
            assert receipt == backend.prepare(parent, plan, share)
            assert sdk.verify_transaction(plan, receipt['shares'], receipt['transaction'])
            refunds[name] = receipt['transaction']
            funding.append(tx)
        log('preflight', oneBlockLateAccepted=True, expiredOrFarFutureDenied=True,
            existingUtxoDenied=True, wrongFundingAmountDenied=True)
        advance(rpc, H-1, lock)
        # Ten smallest units of change, tested against the node, not just the fee estimator.
        pay = sdk.payment(reward(len(CASES)), seller.address, lab.REWARD - 3885 - 10, RATE)
        tiny = sdk.combine(pay, [sdk.sign_plan(buyer, pay)])
        for tx in funding + [tiny]:
            assert rpc('sendrawtransaction', tx['hex']) == tx['txid']
            assert tx['txid'] in rpc('getrawmempool')
        lab.mine(rpc, lock, [bytes.fromhex(tx['hex']) for tx in funding + [tiny]])
        change = rpc('gettxout', tiny['txid'], 1, False)
        assert round(change['value'] * 100_000_000) == 10 and change['confirmations'] == 1
        log('locks_confirmed', count=len(funding), height=rpc('getblockcount'),
            tenChangeInPoolAndBlock=True, refundSavedBeforeSending=True)
        delayed = safe(backend.tick(sources['delayed']))
        assert delayed['remaining'] == 23 and delayed['paused']
        denied(backend.accept, *bid('delayed', 1000))
        denied(backend.accept, *bid('normal', 1000))
        log('late_confirmation', remaining=delayed['remaining'], paused=delayed['paused'])
        # Final sequence bypasses an otherwise correct height on an independently constructed tx.
        final = manual_final(sources['final'], buyer, seller, lock)
        assert rpc('sendrawtransaction', final.hex()) == lab.txid(final)
        lab.mine(rpc, lock, [final])
        check_receipt(rpc, lab.txid(final), buyer.address, VALUE-7579)
        log('unsafe_control', sequence='0xffffffff', locktime=H+36, confirmed=rpc('getblockcount'))
        advance(rpc, H+5, lock)
        early = backend.tick(sources['normal'])
        assert early['confirmations'] == 6 and early['remaining'] == 32 and not early['paused']
        for name in ('normal', 'restart', 'automatic', 'offline', 'race', 'write', 'reserve', 'rollback'):
            source = sources[name]
            low = bid(name, 2_000_000)
            high = bid(name, 6_000_000)
            assert safe(backend.accept(*low))['highest'] == 2_000_000
            if name == 'rollback':
                order_path = backend.store._paths(source)[0]
                old = order_path.read_bytes()
            denied(backend.checkout, source)
            denied(backend.accept, *low)
            denied(backend.accept, *bid(name, 3_000_000, RATE+1))
            assert safe(backend.accept(*high))['highest'] == 6_000_000
            denied(backend.accept, *low)
            if name not in ('automatic', 'offline', 'race'):
                safe(backend.freeze(source))
                denied(backend.accept, *bid(name, 7_000_000))
        assert not rpc('getrawmempool')
        log('delivery', accepts=16, openCheckoutRefused=True, lowerOrEqualRejected=True,
            changedRateRejected=True, frozenRejectsNew=True, noBroadcast=True)

        barrier = threading.Barrier(2)
        def compete(_):
            service = Seller(root, seller, rpc, receipt=external)
            barrier.wait(timeout=10)
            try:
                return safe(service.checkout(sources['normal']))
            except ValueError:
                return None

        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signer:
            with ThreadPoolExecutor(max_workers=2) as pool:
                winners = [r for r in pool.map(compete, range(2)) if r]
            assert len(winners) == signer.call_count == 1
            normal, = winners
            assert normal['state'] == 'SENT' and normal['highest'] == 6_000_000
            denied(backend.checkout, sources['normal'])
            denied(backend.accept, *bid('normal', 8_000_000))
        raw = rpc('getrawtransaction', normal['claimId'], False)
        lab.mine(rpc, lock, [bytes.fromhex(raw)])
        check_receipt(rpc, normal['claimId'], seller.address, 6_000_000)
        assert safe(backend.tick(sources['normal']))['state'] == 'PAID'
        log('concurrent_checkout', heightSent=normal['tip'], confirmed=rpc('getblockcount'),
            requests=2, signatures=1, winnerAmount=normal['highest'], claimId=normal['claimId'],
            receiptChecked=True, repeatRefused=True)
        # A fault before the reservation leaves no new signature.
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signer, \
                patch.object(backend.store, 'reserve', side_effect=OSError('simulated write failure')):
            try:
                backend.checkout(sources['reserve'])
            except OSError:
                pass
            else:
                raise AssertionError('disk fault unexpectedly accepted')
            assert not signer.called and not rpc('getrawmempool')
            log('disk_fault', stage='reserve', localSigns=0, sent=False, returnedSignature=False)
        source = sources['rollback']
        assert safe(backend.checkout(source))['state'] == 'SENT'
        current = order_path.read_bytes()
        order_path.write_bytes(old)
        denied(lambda: Seller(root, seller, rpc, receipt=external))
        stale = backend
        denied(stale.checkout, source)
        denied(stale.freeze, source)
        denied(stale.accept, *bid('rollback', 3_000_000))
        order_path.write_bytes(current)
        denied(backend.checkout, source)
        rollback_id = backend.status(source)['claimId']
        lab.mine(rpc, lock, [bytes.fromhex(rpc('getrawtransaction', rollback_id, False))])
        log('rollback', staleOrderRestored=True, independentGuardRetained=True,
            staleSettlementRefused=True, unspentAtAttempt=True)
        pending = safe(backend.checkout(sources['restart']))
        claim = pending['claimId']
        original = rpc('getrawtransaction', claim, False)
        restart_id = sources['restart']['txid']
        recovered(port, 'queued', {restart_id: 'QUEUED'})
        assert claim in rpc('getrawmempool')
        log('watcher_only_restart', foundInPool=True, unsignedRecovery=True, safeStatus=True)
    with isolated(binary, data) as (rpc, port):
        assert not rpc('getrawmempool')
        # A mismatch with the independent journal must stop all sends until corrected.
        broken = backend.store._paths(sources['rollback'])[0]
        previous = broken.read_bytes()
        broken.write_bytes(b'{')
        recovered(port, 'corrupt', {})
        assert not rpc('getrawmempool')
        broken.write_bytes(previous)
        missing = backend.store._paths(sources['normal'])[0]
        held = missing.with_suffix('.held')
        missing.rename(held)
        recovered(port, 'missing', {})
        assert not rpc('getrawmempool')
        held.rename(missing)
        log('isolation', corrupt='STOP', missing='STOP', newSends=0)
        restored = recovered(port, 'repaired', {restart_id: 'SENT'})
        status = restored[sources['restart']['txid']]
        assert status['state'] == 'SENT' and status['attempts'] == 2 and status['claimId'] == claim
        replay = rpc('getrawtransaction', claim, False)
        assert replay == original
        lab.mine(rpc, lock, [bytes.fromhex(replay)])
        check_receipt(rpc, claim, seller.address, 6_000_000)
        recovered(port, 'confirmed', {restart_id: 'PAID'})
        log('node_and_watcher_restart', emptyPool=True, claimId=claim, sameWire=True,
            wireSha256=sha256(bytes.fromhex(replay)).hexdigest(), attempts=status['attempts'],
            keylessWatcher=True, confirmed=rpc('getblockcount'))
        backend = Seller(root, seller, rpc, receipt=external)
        advance(rpc, H+26, lock)
        watching = Seller(root, seller.address, rpc, receipt=external)
        warning = safe(watching.tick(sources['automatic']))
        assert warning['phase'] == 'OPEN' and warning['state'] == 'UNLOCK_REQUIRED'
        assert '本人重新解锁' in warning['notice'] and not rpc('getrawmempool')
        assert '当前已解锁' in backend.status(sources['automatic'])['notice']
        log('unlock_prompt', height=warning['tip'], left=warning['blocksToDeadline'],
            lockedState=warning['state'], localStatusOnly=True)
        advance(rpc, H+28, lock)
        locked = safe(Seller(root, seller.address, rpc, receipt=external).tick(sources['automatic']))
        assert locked['state'] == 'UNLOCK_REQUIRED'
        auto = safe(backend.tick(sources['automatic']))
        assert auto['state'] == 'SENT' and auto['tip'] == H+28
        lab.mine(rpc, lock, [bytes.fromhex(rpc('getrawtransaction', auto['claimId'], False))])
        assert safe(backend.tick(sources['automatic']))['state'] == 'PAID'
        log('auto', sent=auto['tip'], deadline=auto['deadline'], confirmed=rpc('getblockcount'),
            lockedState=locked['state'])
        # A previously signed transaction can still race the refund. Sign it on
        # the last valid tip and keep it out of the next two mined blocks.
        advance(rpc, H+30, lock)
        race = safe(backend.tick(sources['race']))
        assert race['state'] == 'SENT' and not race['missed'] and race['blocksToDeadline'] == 1
        assert race['claimId'] in rpc('getrawmempool')
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signer:
            for height in (H+31, H+32):
                advance(rpc, height, lock)
                service = Seller(root, seller, rpc, receipt=external)
                denied(service.freeze, sources['offline'])
                denied(service.checkout, sources['write'])
                for name, phase in [('offline', 'OPEN'), ('write', 'FROZEN')]:
                    result = safe(service.tick(sources[name]))
                    assert result['phase'] == phase and result['state'] == 'PAUSED'
                    assert result['missed'] and result['notice'] == EXPIRED and not result['claimId']
                    assert not service.store._paths(sources[name])[2].exists()
                assert not signer.called and rpc('getrawmempool') == [race['claimId']]
                log('seller_offline', lastSeen=H+5, recovered=height, deadline=H+31,
                    manualDenied=True, automaticDenied=True, newSigns=0, newSends=0,
                    earlierClaimStillQueued=True)
    with isolated(binary, data) as (rpc, port):
        assert not rpc('getrawmempool')
        backend = Seller(root, seller.address, rpc, receipt=external)
        advance(rpc, H+35, lock)
        for i, name in enumerate(('early', 'late')):
            tx = refunds[name]
            raw = bytes.fromhex(tx['hex'])
            decoded = rpc('decoderawtransaction', tx['hex'])
            assert decoded['version'] == 1 and decoded['vin'][0]['sequence'] == 0xfffffffe
            assert decoded['locktime'] == H+36+i
            assert rpc('sendrawtransaction', tx['hex']) == tx['txid']
            assert tx['txid'] in rpc('getrawnonfinalmempool') and tx['txid'] not in rpc('getrawmempool')
            reject_block(rpc, lock, raw, name)
            if i == 0:
                lab.mine(rpc, lock)
                refund = refunds['race']
                assert rpc('sendrawtransaction', refund['hex']) == refund['txid']
                assert refund['txid'] in rpc('getrawmempool')
                conflict = safe(backend.tick(sources['race']))
                assert conflict['state'] == 'RETRY' and conflict['missed'] and conflict['attempts'] == 2
            else:
                lab.mine(rpc, lock, [bytes.fromhex(refunds['early']['hex']), bytes.fromhex(refund['hex'])])
                after = safe(backend.tick(sources['race']))
                assert after['state'] == 'REFUNDED' and after['attempts'] == 2
                check_receipt(rpc, refund['txid'], buyer.address, VALUE-7579)
                assert not rpc('gettxout', race['claimId'], 0, False)
                log('race', sellerQueuedBeforeRestart=True, refundFirstAfterRestart=True,
                    retry=conflict['state'], attempts=after['attempts'], result=after['state'],
                    confirmed=rpc('getblockcount'), warning=conflict['notice'], outcome=after['notice'])
                check_receipt(rpc, refunds['early']['txid'], buyer.address, VALUE-7579)
                log('refund_confirmed', locktime=H+36, height=rpc('getblockcount'), verified=True)
                lab.mine(rpc, lock, [raw])
                check_receipt(rpc, tx['txid'], buyer.address, VALUE-7579)
                log('refund_confirmed', locktime=H+37, height=rpc('getblockcount'), verified=True)


        # Use a fresh lock so the final disk fault is exercised *before* its own
        # cutoff. A reservation without a saved signature still stops the ledger.
        backend = Seller(root, seller, rpc, receipt=external)
        parent = sdk.payment(reward(len(CASES)+1), joint, VALUE, RATE)
        tx = sdk.combine(parent, [sdk.sign_plan(buyer, parent)])
        source = dict(txid=tx['txid'], vout=0, value=VALUE, address=joint)
        height = rpc('getblockcount') + 1
        plan = sdk.refund(source, buyer.address, RATE, height)
        backend.prepare(parent, plan, sdk.sign_plan(buyer, plan))
        assert rpc('sendrawtransaction', tx['hex']) == tx['txid']
        lab.mine(rpc, lock, [bytes.fromhex(tx['hex'])])
        advance(rpc, height+5, lock)
        payment = sdk.cumulative(source, seller.address, 6_000_000, RATE)
        backend.accept(payment, sdk.sign_plan(buyer, payment))
        backend.freeze(source)
        before = set(rpc('getrawmempool'))
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signer, \
                patch.object(backend.store, 'save', side_effect=OSError('simulated write failure')):
            try:
                backend.checkout(source)
            except OSError:
                pass
            else:
                raise AssertionError('disk fault unexpectedly accepted')
            denied(lambda: Seller(root, seller, rpc, receipt=external))
            denied(backend.checkout, source)
            assert signer.call_count == 1 and set(rpc('getrawmempool')) == before
            log('disk_fault', stage='save', localSigns=1, sent=False, returnedSignature=False,
                restartRefused=True)


def main():
    binary = Path(os.environ['DAEMON']).resolve(strict=True)
    base = Path(os.environ['S']).resolve(strict=True)
    path = Path(tempfile.mkdtemp(dir=base, prefix='node-'))
    buyer, seller = sdk.create_wallet(), sdk.create_wallet()
    try:
        exercise(binary, path, buyer, seller)
    finally:
        sdk.destroy_wallet(buyer)
        sdk.destroy_wallet(seller)
    log('complete', stopped=True, passed=True, keysInMemoryOnly=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    main()
