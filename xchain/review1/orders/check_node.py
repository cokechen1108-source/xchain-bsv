"""Isolated application and node acceptance. All keys generated in memory, test coins only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders import check_messages as msgs
from .seller import Seller, WARNING, _WATCH_ERRORS
from .check_sdk import denied

XCHAIN = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(XCHAIN/'m1'), str(XCHAIN/'m2/tests')]
import accept as lab
from joint_node import Signers

H = 530
RATE = 1000
VALUE = 10_000_000
CASES = ('delayed', 'early', 'late', 'final', 'normal', 'restart', 'automatic', 'offline', 'race',
         'write', 'rollback', 'reserve')


def log(event, **values):
    print(json.dumps(dict(event=event, **values), sort_keys=True, ensure_ascii=False), flush=True)


def advance(rpc, height, lock):
    while rpc('getblockcount') < height:
        lab.mine(rpc, lock)
    assert rpc('getblockcount') == height


def reject_block(rpc, lock, raw, tag):
    tip = rpc('getbestblockhash')
    height = rpc('getblockcount') + 1
    _, block = lab.block(height, tip, lock, [raw], tag.encode())
    reason = rpc('submitblock', block.hex())
    assert reason == 'bad-txns-nonfinal' and rpc('getbestblockhash') == tip
    log('early_block_rejected', case=tag, target=height, reason=reason)


def check_receipt(rpc, txid, address, value):
    result = rpc('gettxout', txid, 0, False)
    assert result['confirmations'] >= 1 and result['scriptPubKey']['hex'] == sdk.lock_hex(address)
    assert round(result['value'] * 100_000_000) == value


def safe(status):
    data = json.dumps(status)
    assert all(token not in data for token in ('signature', 'publicKey', 'hex', 'shares', 'transaction'))
    assert len(data) < 1300
    return status


def watch_result(result, stage, expected, faults):
    """Check one --once invocation without echoing untrusted stdout or stderr."""
    diagnostics, records = [], {}
    invalid = False
    for line in result.stderr.splitlines():
        try:
            item = json.loads(line)
            if (isinstance(item, dict) and set(item) == {'event', 'lockId', 'error', 'file', 'line'}
                    and item['event'] == 'watch_error' and re.fullmatch('[0-9a-f]{64}', item['lockId'])
                    and item['error'] in {kind.__name__ for kind in _WATCH_ERRORS}
                    and re.fullmatch(r'xchain/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py', item['file'])
                    and type(item['line']) is int and item['line'] > 0):
                diagnostics.append(item)
                continue
        except (TypeError, ValueError):
            pass
        invalid = True
    for line in result.stdout.splitlines():
        try:
            row = safe(json.loads(line))
            key = row['lockId']
            if key in records or not re.fullmatch('[0-9a-f]{64}', key):
                invalid = True
            records[key] = row
        except (AssertionError, KeyError, TypeError, ValueError):
            invalid = True
    states = {key: records.get(key, {}).get('state') for key in expected}
    observed = dict(states)
    for item in diagnostics:
        key = item['lockId']
        observed[key] = records.get(key, {}).get('state')
    log('watch_sample', stage=stage, states={
        key: value if value in ('WAIT_LOCK', 'READY', 'PAUSED', 'SENT', 'QUEUED', 'RETRY',
                                'UNLOCK_REQUIRED', 'CHECK_REQUIRED', 'SPENT_UNKNOWN', 'PAID',
                                'REFUNDED', 'REFUND_ONLY', 'CLAIM_UNRESOLVED', 'SPLIT', 'WAIT_ACK', 'ACKED') else 'MISSING_OR_INVALID' for key, value in observed.items()
    }, diagnostics=diagnostics, unexpectedOutput=invalid, exitCode=result.returncode)
    assert not invalid and result.returncode == 0 and len(records) == len(CASES), stage
    assert states == expected, stage
    assert len(diagnostics) == len(faults) and {
        item['lockId']: item['error'] for item in diagnostics} == faults, stage
    return records


class ManualKey:
    """Independent test encoder only. The production SDK must reject this wire plan."""
    def __init__(self, wallet):
        self.wallet = wallet
        self.tagged = b'\x01' + bytes.fromhex(wallet.public_key)

    def sign(self, message):
        return self.wallet._key.sign(message) + b'\x41'


def manual_final(source, buyer, seller, lock):
    signers = sorted(map(ManualKey, (buyer, seller)), key=lab.keylock)
    return lab.signed_tx(Signers(*signers), [(bytes.fromhex(source['txid'])[::-1], 0, VALUE)],
                         [(VALUE-7579, lock)], version=1, sequence=0xffffffff, locktime=H+36,
                         source_lock=bytes.fromhex(sdk.lock_hex(source['address'])),
                         edit=lambda parts, _: b''.join(parts))


@contextmanager
def isolated(binary, datadir):
    port, = lab.ports(1)
    with patch.object(lab, 'ports', return_value=[port]), lab.node(binary, datadir) as rpc:
        assert rpc('getconnectioncount') == 0
        assert rpc('getblockhash', 0) == sdk.genesis and sdk.network == 'xchain-pq-fast-v4'
        yield rpc, port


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
        share = sdk.sign_plan(buyer, plan)
        return plan, share, msgs.offer(buyer, plan, share)

    def recovered(port, stage, expected, faults=None):
        result = subprocess.run([sys.executable, '-m', 'xchain.review1.orders', '--root', root,
                                 '--receipt', external,
                                 '--datadir', data, '--port', str(port), '--address', seller.address,
                                 '--once'], text=True, capture_output=True, timeout=30)
        # The deliberate failure between signing and saving left an occupied
        # seal on this specific order. It must remain isolated on every restart.
        write_id = sources['write']['txid']
        return watch_result(result, stage, {**expected, write_id: 'CHECK_REQUIRED'},
                            {**(faults or {}), write_id: 'ValueError'})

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
                safe(msgs.finish_freeze(backend, source, buyer))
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
        # Failure both before signing and after signing but before the private receipt is durable.
        for name, method, expected in [('reserve', 'reserve', 0), ('write', 'save', 1)]:
            source = sources[name]
            with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signer, \
                 patch.object(backend.store, method, side_effect=OSError('simulated write failure')):
                try:
                    backend.checkout(source)
                except OSError:
                    pass
                else:
                    raise AssertionError('disk fault unexpectedly accepted')
                assert signer.call_count == expected and not rpc('getrawmempool')
            if expected:
                denied(Seller(root, seller, rpc, receipt=external).checkout, source)
            log('disk_fault', stage=method, localSigns=expected, sent=False, returnedSignature=False)
        source = sources['rollback']
        assert safe(backend.checkout(source))['state'] == 'SENT'
        current = order_path.read_bytes()
        order_path.write_bytes(old)
        stale = Seller(root, seller, rpc, receipt=external)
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
        # A corrupt or missing unrelated order must not stall the keyless monitor.
        broken = backend.store._paths(sources['rollback'])[0]
        previous = broken.read_bytes()
        broken.write_bytes(b'{')
        corrupt_id = sources['rollback']['txid']
        restored = recovered(port, 'corrupt', {corrupt_id: 'CHECK_REQUIRED', restart_id: 'SENT'},
                             {corrupt_id: 'JSONDecodeError'})
        broken.write_bytes(previous)
        missing = backend.store._paths(sources['normal'])[0]
        held = missing.with_suffix('.held')
        missing.rename(held)
        missing_id = sources['normal']['txid']
        recovered(port, 'missing', {missing_id: 'CHECK_REQUIRED', restart_id: 'QUEUED'},
                  {missing_id: 'FileNotFoundError'})
        held.rename(missing)
        log('isolation', corrupt='CHECK_REQUIRED', missing='CHECK_REQUIRED',
            unrelatedOrderTracked=True)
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
        for name in ('automatic', 'race', 'offline'):
            source = sources[name]
            assert backend.tick(source)['state'] == 'WAIT_ACK'
            denied(backend.checkout, source)
            if name != 'offline':
                msgs.finish_freeze(backend, source, buyer)
        advance(rpc, H+30, lock)
        locked = safe(Seller(root, seller.address, rpc, receipt=external).tick(sources['automatic']))
        assert locked['state'] == 'UNLOCK_REQUIRED'
        auto = safe(backend.tick(sources['automatic']))
        assert auto['state'] == 'SENT' and auto['tip'] == H+30
        race = safe(backend.tick(sources['race']))
        assert race['state'] == 'SENT' and not race['missed']
        assert race['claimId'] in rpc('getrawmempool')
        lab.mine(rpc, lock, [bytes.fromhex(rpc('getrawtransaction', auto['claimId'], False))])
        assert safe(backend.tick(sources['automatic']))['state'] == 'PAID'
        log('auto', sent=auto['tip'], deadline=auto['deadline'], confirmed=rpc('getblockcount'),
            lockedState=locked['state'])
        # The old implementation signed after the deadline. Keep the competing
        # transaction genuinely live by signing it just before the deadline instead.
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
            offline = safe(Seller(root, seller, rpc, receipt=external).tick(sources['offline']))
            assert offline['state'] == 'REFUND_ONLY' and offline['missed'] and offline['notice'] == WARNING
            assert offline['tip'] == offline['deadline'] and offline['claimId'] is None
            denied(backend.freeze, sources['offline'])
            denied(backend.checkout, sources['offline'])
            advance(rpc, H+32, lock)
            assert backend.tick(sources['offline'])['state'] == 'REFUND_ONLY'
            assert not signing.called
        log('seller_offline', lastSeen=H+5, recovered=offline['tip'], signatures=0,
            deadlineMissed=True, warning=offline['notice'])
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
                assert conflict['state'] == 'CLAIM_UNRESOLVED' and conflict['missed'] and conflict['attempts'] == 1
            else:
                lab.mine(rpc, lock, [bytes.fromhex(refunds['early']['hex']), bytes.fromhex(refund['hex'])])
                after = safe(backend.tick(sources['race']))
                assert after['state'] == 'REFUNDED' and after['attempts'] == 1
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
