"""Local checkout receipt acceptance. Disposable fast node, ephemeral keys, public summaries only."""
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders import check_messages as msgs
from xchain.review1.orders import ledger
from xchain.review1.orders.check_node import H, RATE, VALUE, advance, isolated, lab, log
from xchain.review1.orders.seller import Seller


def refused(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError('expected a refusal')


def acceptance(path, binary, buyer, owner):
    root, external = path/'ledger', path/'independent'/'latest.json'
    external.parent.mkdir(mode=0o700)
    refused(lambda: Seller.initialize(root))
    assert not root.exists()
    Seller.initialize(root, receipt=external)
    initial = external.read_bytes()
    birth = json.loads(initial)
    assert set(birth) == {'network', 'genesis', 'ledgerId', 'format', 'lockId', 'closedCount', 'digest'}
    assert birth['closedCount'] == 0 and birth['lockId'] is None and external.stat().st_mode & 0o777 == 0o600
    assert (birth['network'], birth['genesis']) == (sdk.network, sdk.genesis)
    refused(lambda: Seller.initialize(path/'new', receipt=external))
    assert not (path/'new').exists() and external.read_bytes() == initial
    refused(lambda: ledger.Ledger(root, receipt=root/'guard'/'inside.json'))
    link = external.with_name('link')
    link.symlink_to(external)
    refused(lambda: ledger.Ledger(root, receipt=link))
    other = external.with_name('other.json')
    Seller.initialize(path/'other', receipt=other)
    assert json.loads(other.read_bytes())['ledgerId'] != birth['ledgerId']
    refused(lambda: ledger.Ledger(root, receipt=other))
    legacy = path/'other'/'identity'
    legacy.write_bytes(ledger.encoded([sdk.network, sdk.genesis]))
    refused(lambda: ledger.Ledger(path/'other', receipt=other))
    log('init', zero=True, private=True, identitiesDistinct=True, legacyRejected=True,
        overwriteRejected=True, internalPathRejected=True, symlinkRejected=True)

    with isolated(binary, path/'node') as (rpc, _):
        def restart():
            return Seller(root, owner, rpc, receipt=external)

        service = restart()
        lock = bytes.fromhex(sdk.lock_hex(buyer.address))
        joint = sdk.joint_address(buyer.address, owner.address)
        sources, funding = [], []
        advance(rpc, H-1, lock)
        for i in range(3):
            coin = lab.coinbase(lab.FIRST_REWARD+i, lock)
            source = dict(txid=lab.txid(coin), vout=0, address=buyer.address, value=lab.REWARD)
            plan = sdk.payment(source, joint, VALUE, RATE)
            tx = sdk.combine(plan, [sdk.sign_plan(buyer, plan)])
            child = dict(txid=tx['txid'], vout=0, value=VALUE, address=joint)
            refund = sdk.refund(child, buyer.address, RATE, H)
            reply = service.prepare(plan, refund, sdk.sign_plan(buyer, refund))
            assert sdk.verify_transaction(refund, reply['shares'], reply['transaction'])
            funding.append(bytes.fromhex(tx['hex']))
            sources.append(child)
        lab.mine(rpc, lock, funding)
        advance(rpc, H+5, lock)
        first, second, third = sources

        def accept(source, amount):
            payment = sdk.cumulative(source, owner.address, amount, RATE)
            share = sdk.sign_plan(buyer, payment)
            assert service.accept(payment, share, msgs.offer(buyer, payment, share))['highest'] == amount

        accept(first, 20_000)
        # All files of this tiny, disposable, pre-checkout ledger. No wallet or node data.
        snapshot_receipt = external.read_bytes()
        snapshot = {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        for source in sources:
            accept(source, 50_000)
            msgs.finish_freeze(service, source, buyer)
        order, head, seal = service.store._paths(first)
        original_sign = sdk.sign_plan

        def before_sign(*args):
            current = json.loads(external.read_bytes())
            assert seal.exists() and current['closedCount'] == 1 and current['lockId'] == first['txid']
            assert current['digest'] != birth['digest']
            return original_sign(*args)

        with patch.object(sdk, 'sign_plan', side_effect=before_sign) as signing:
            result = service.checkout(first)
            assert signing.call_count == 1 and result['highest'] == 50_000 and result['state'] == 'SENT'
        assert external.stat().st_mode & 0o777 == 0o600
        assert restart().tick(first)['state'] == 'QUEUED'
        latest = external.read_bytes()
        assert rpc('gettxout', first['txid'], 0, False)
        log('4.1', receiptBeforeSignature=True, signed=1, highest=50_000, restart='QUEUED',
            isolatedPeers=rpc('getconnectioncount'), binarySha256=sha256(binary.read_bytes()).hexdigest())

        with patch.object(sdk, 'sign_plan', wraps=original_sign) as signing:
            now = order.read_bytes(), head.read_bytes()
            order.write_bytes(snapshot[order.relative_to(root)])
            refused(lambda: restart().checkout(first))
            head.write_bytes(snapshot[head.relative_to(root)])
            refused(lambda: restart().freeze(first))
            order.write_bytes(now[0])
            head.write_bytes(now[1])
            assert not signing.called
            log('4.2', staleRowRejected=True, staleRowAndHeadRejected=True, signatures=0)

            # Simulate restoring the whole ledger including guard/ while the service is running.
            active = path/'current'
            root.rename(active)
            root.mkdir(mode=0o700)
            for name, data in snapshot.items():
                (root/name).parent.mkdir(exist_ok=True, mode=0o700)
                ledger._exclusive(root/name, data)
            refused(restart)
            refused(lambda: service.freeze(first))
            refused(lambda: service.checkout(first))
            refused(lambda: service.tick(first))
            refused(lambda: service.watch(lambda _: None, once=True))
            assert not signing.called and not seal.exists() and external.read_bytes() == latest
            log('4.3', restoredWholeLedger=True, newerReceiptRejected=True, restartRefused=True,
                runningWriterRefused=True, watcherStopped=True, automaticCheckoutBlocked=True, signatures=0)

            # Deliberately demonstrate the limit without signing again.
            external.write_bytes(initial)
            refused(restart)  # Even an unsealed 20k bid cannot use a blank ledger receipt.
            external.write_bytes(snapshot_receipt)
            old = restart().status(first)
            assert old['phase'] == 'OPEN' and old['highest'] == 20_000
            log('4.5', bothRolledBackDetected=False, oldAmountVisible=old['highest'],
                checkOnly=True, signatures=0)
            root.rename(path/'old')
            active.rename(root)
            refused(restart)  # Current ledger, old receipt.
            refused(lambda: service.checkout(second))
            refused(lambda: Seller(root, owner, rpc))
            external.rename(path/'withheld')
            refused(restart)
            refused(lambda: service.checkout(second))
            assert not external.exists()
            (path/'withheld').rename(external)
            external.write_bytes(ledger.encoded(dict(json.loads(latest), digest='0'*64)))
            refused(restart)
            external.write_bytes(latest)
            # A receipt is checked again after chain inspection, inside the checkout lock.
            observe = service._observe

            def changed(*args):
                unspent = observe(*args)
                external.write_bytes(initial)
                return unspent

            with patch.object(service, '_observe', side_effect=changed):
                refused(lambda: service.checkout(second))
            assert not signing.called and not service.store._paths(second)[2].exists()
            external.write_bytes(latest)
            log('4.4', absentRejected=True, omittedRejected=True, oldRejected=True,
                alteredRejected=True, changedDuringCheckoutRejected=True, signatures=0)

        assert restart().checkout(second)['state'] == 'SENT'
        current = external.read_bytes()
        receipt = json.loads(current)
        assert receipt['closedCount'] == 2 and receipt['lockId'] == second['txid']
        assert receipt['digest'] != json.loads(latest)['digest']
        first_blob = seal.read_bytes()
        seal.write_bytes(first_blob[:-1] + bytes([first_blob[-1] ^ 1]))
        refused(restart)
        seal.write_bytes(first_blob)
        assert restart().tick(second)['state'] == 'QUEUED'
        current = external.read_bytes()
        log('chain', reservations=2, earlierStampDamageRejected=True, restart='QUEUED')

        with patch.object(sdk, 'sign_plan', wraps=original_sign) as signing, \
                patch.object(ledger, '_replace', side_effect=OSError('receipt disk fault')) as replace:
            try:
                service.checkout(third)
            except OSError:
                pass
            else:
                raise AssertionError('receipt failure accepted')
            assert replace.call_args.args[0] == external and external.read_bytes() == current
            assert service.store._paths(third)[2].exists()
            refused(restart)
            refused(lambda: service.checkout(third))
            assert not signing.called and len(rpc('getrawmempool')) == 2
            log('interrupted', fault='receipt replace', sealRetained=True,
                restartRefused=True, retryRefused=True, signatures=0, newBroadcasts=0)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    directory = Path(tempfile.mkdtemp(prefix='receipt-', dir=Path(os.environ['S']).resolve(strict=True)))
    buyer, owner = sdk.create_wallet(), sdk.create_wallet()
    try:
        acceptance(directory, Path(os.environ['DAEMON']).resolve(strict=True), buyer, owner)
    finally:
        sdk.destroy_wallet(buyer)
        sdk.destroy_wallet(owner)
    log('complete', checksPassed=True, stopped=True, keysInMemoryOnly=True)
