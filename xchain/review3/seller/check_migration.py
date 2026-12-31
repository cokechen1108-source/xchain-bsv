"""Read six pinned v1 sources locally. Do not check out a branch or send any key material."""
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
from unittest.mock import patch

import xchain.m2 as m2
from xchain.m2 import sdk
from xchain.review1.orders import check_messages as msgs
from xchain.review1.orders.check_node import RATE, VALUE, H, advance, isolated, lab, log
from xchain.review1.orders.ledger import Ledger, _exclusive, encoded
from xchain.review1.orders.migrate import migrate
from xchain.review1.orders.seller import Seller
from xchain.review2.seller.check_receipt import refused

LEGACY = 'fbb1a415a004788fd7bb80fa9aef4b8decfd9376'


def first_round(folder):
    files = ('m2/pq_network.py', 'm2/sdk/__init__.py', 'm2/sdk/sdk.py', 'm2/sdk/_openssl.py',
             'review1/orders/ledger.py', 'review1/orders/seller.py')
    hashes = {}
    for name in files:
        part = folder/'first_round'/name
        part.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = subprocess.check_output(['git', 'show', LEGACY + ':xchain/' + name])
        _exclusive(part, data)
        hashes[name] = sha256(data).hexdigest()
    sys.path.insert(0, str(folder))
    try:
        from first_round.m2 import sdk as original
        with patch.object(m2, 'sdk', original):
            from first_round.review1.orders import ledger, seller
        assert ledger.sdk is seller.sdk is original and seller.Seller is not Seller
        log('original', commit=LEGACY, sha256=hashes)
        return original, seller.Seller
    finally:
        sys.path.pop(0)


def exercise(path, node, binary, v1, backend, buyer, owner):
    old, root = path/'old', path/'new'
    receipt = path/'independent'/'latest'
    receipt.parent.mkdir(mode=0o700)
    password = secrets.token_urlsafe(32)
    backend.initialize(old)
    vault = old/'guard'/'seller.vault'
    _exclusive(vault, encoded(v1.backup_wallet(owner, password)))
    script = bytes.fromhex(v1.lock_hex(buyer.address))
    address = owner.address
    # A write failure immediately before receipt activation must leave no usable
    # new ledger and must not allow reopening the source under a different target.
    interrupted = path/'other-old'
    backend.initialize(interrupted)
    digest = migrate(interrupted, address)['digest']
    partial, missing = path/'partial', receipt.parent/'missing'

    def fail_receipt(target, data):
        _exclusive(target, data)
        if target == missing:
            raise OSError('simulated receipt sync failure after visibility')

    with patch('xchain.review1.orders.migrate._exclusive', side_effect=fail_receipt), \
            patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        try:
            migrate(interrupted, address, root=partial, receipt=missing, confirm=digest)
        except OSError as error:
            assert 'simulated' in str(error)
        else:
            raise AssertionError('incomplete activation permitted')
        assert missing.exists() and (partial/'.migration-pending').exists() and not signing.called
        refused(lambda: Ledger(partial, receipt=missing))
        refused(lambda: migrate(interrupted, address, root=path/'another', receipt=missing, confirm=digest))
        log('activationInterrupted', receiptVisible=True, ledgerBlocked=True,
            secondMigrationBlocked=True, signatures=0)
    with isolated(binary, node) as (rpc, _):
        log('environment', peers=rpc('getconnectioncount'), network=sdk.network,
            binarySha256=sha256(binary.read_bytes()).hexdigest())
        service = backend(old, owner, rpc)
        advance(rpc, H - 1, script)
        wires, sources = [], []
        for i in range(4):
            item = lab.coinbase(lab.FIRST_REWARD + i, script)
            source = dict(txid=lab.txid(item), vout=0, address=buyer.address, value=lab.REWARD)
            lock = v1.payment(source, v1.joint_address(buyer.address, address), VALUE, RATE)
            tx = v1.combine(lock, [v1.sign_plan(buyer, lock)])
            wires.append(bytes.fromhex(tx['hex']))
            child = dict(lock['outputs'][0], txid=tx['txid'], vout=0)
            sources.append(child)
            refund = v1.refund(child, buyer.address, RATE, H)
            service.prepare(lock, refund, v1.sign_plan(buyer, refund))
        lab.mine(rpc, script, wires)
        advance(rpc, H + 5, script)
        paid, queued, opened, frozen = sources
        for source in sources:
            first = v1.cumulative(source, address, 20_000, RATE)
            service.accept(first, v1.sign_plan(buyer, first))
            if source != opened:
                service.freeze(source)
        result = service.checkout(paid)
        assert result['state'] == 'SENT'
        lab.mine(rpc, script, [bytes.fromhex(rpc('getrawtransaction', result['claimId'], False))])
        assert service.tick(paid)['state'] == 'PAID'
        result = service.checkout(queued)
        original = rpc('getrawtransaction', result['claimId'], False)
        assert result['state'] == 'SENT'
        assert (old/'identity').read_bytes() == encoded([sdk.network, sdk.genesis])
        assert all(p.stat().st_size == 32 for p in (old/'guard').glob('*.sealed'))
        del service

    def inspect():
        return migrate(old, address, password=password)

    def activate(digest, target=root, proof=receipt):
        return migrate(old, address, password=password, root=target, receipt=proof, confirm=digest)

    def originals():
        return {p.relative_to(old): sha256(p.read_bytes()).digest() for p in old.rglob('*') if p.is_file()}

    original_hashes = originals()
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        refused(lambda: Ledger(old, receipt=receipt))
        report = inspect()
        assert report['closedCount'] == 2 and len(report['orders']) == 4 and report['hasVault']
        refused(lambda: migrate(old, buyer.address, password=password))
        refused(lambda: activate('0' * 64))
        refused(lambda: activate(report['digest'], proof=old/'bad'))
        data = old/'orders'/(queued['txid'] + '-0.json')
        head = old/'guard'/(queued['txid'] + '-0.head')
        seal = old/'guard'/(queued['txid'] + '-0.sealed')
        for file in (head, seal, data):
            before = file.read_bytes()
            file.write_bytes(before[:-1])
            refused(lambda: activate(report['digest']))
            file.write_bytes(before)
        # A recomputed head alone must not authorize a damaged transaction.
        body, witness = data.read_bytes(), head.read_bytes()
        row = json.loads(body)
        row['claim']['transaction']['txid'] = '0' * 64
        damaged = encoded(row)
        data.write_bytes(damaged)
        head.write_bytes(sha256(damaged).digest())
        refused(inspect)
        data.write_bytes(body)
        head.write_bytes(witness)
        saved = path/'held'
        seal.rename(saved)
        try:
            inspect()
        except FileNotFoundError:
            pass
        else:
            raise AssertionError('missing seal accepted')
        saved.rename(seal)
        assert not root.exists() and not receipt.exists() and not signing.called
        assert original_hashes == originals()
        log('damage', head=True, seal=True, data=True, missingSeal=True, forgedClaimWithHead=True,
            wrongAddress=True, badDigest=True, receiptInsideOriginal=True, created=False, signatures=0)
        result = activate(report['digest'])
        assert result['migrated'] and not signing.called
        refused(lambda: activate(report['digest'], path/'fork', receipt.with_name('fork')))
        assert not (path/'fork').exists() and original_hashes == originals()
        assert (root/'guard'/'seller.vault').read_bytes() == vault.read_bytes()
        latest = json.loads(receipt.read_bytes())
        assert latest['closedCount'] == 2 and latest['lockId'] == max(paid['txid'], queued['txid'])
        for n, p in enumerate(sorted((root/'guard').glob('*.sealed')), 1):
            assert p.read_bytes() == n.to_bytes(8, 'big') + (old/'guard'/p.name).read_bytes()
        log('migrated', orders=4, reservations=2, lockIdOrder=True, signatures=0,
            originalUnchanged=True, originalVaultMatched=True, repeatedMigrationBlocked=True)

    with isolated(binary, node) as (rpc, _):
        assert not rpc('getrawmempool')
        watch = Seller(root, address, rpc, pause=20, receipt=receipt)
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
            assert watch.tick(paid)['state'] == 'PAID'
            assert watch.status(opened)['pause'] == 30
            replay = watch.tick(queued)
            assert replay['state'] == 'SENT' and replay['attempts'] == 2
            assert rpc('getrawtransaction', replay['claimId'], False) == original
            refused(lambda: watch.checkout(queued))
            assert not signing.called
            log('recovery', oldPaid='PAID', replayWireIdentical=True, signatures=0,
                defaultPause=30, claim=replay['claimId'])
        restored = sdk.restore_wallet(json.loads((root/'guard'/'seller.vault').read_bytes()), password)
        try:
            seller = Seller(root, restored, rpc, receipt=receipt)
            refused(lambda: seller.checkout(queued))
            refused(lambda: seller.checkout(paid))
            lab.mine(rpc, script, [bytes.fromhex(original)])
            assert seller.tick(queued)['state'] == 'PAID'
            offer = v1.cumulative(opened, address, 50_000, RATE)
            share = v1.sign_plan(buyer, offer)
            assert seller.accept(offer, share, msgs.offer(buyer, offer, share))['highest'] == 50_000
            msgs.finish_freeze(seller, opened, buyer)
            refused(lambda: seller.checkout(frozen))
            msgs.finish_freeze(seller, frozen, buyer)
            snapshot = {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
                sent = seller.checkout(opened)
                assert sent['state'] == 'SENT' and sent['highest'] == 50_000
                refused(lambda: seller.checkout(opened))
                assert seller.tick(frozen)['state'] == 'SENT' and signing.call_count == 2
                refused(lambda: seller.checkout(frozen))
                assert signing.call_count == 2
                assert json.loads(receipt.read_bytes())['closedCount'] == 4
                lab.mine(rpc, script, [bytes.fromhex(rpc('getrawtransaction', tx, False))
                                       for tx in rpc('getrawmempool')])
                assert all(watch.tick(source)['state'] == 'PAID' for source in sources)
                log('continue', openHighest=50_000, frozenHighest=20_000, totalPaid=4,
                    repeatCheckoutBlocked=True, newSignatures=2, reservations=4)
            # Tiny, synthetic account files only. Never copy or roll back the node.
            rolled = path/'pre-checkout'
            for directory in (rolled, rolled/'orders', rolled/'guard'):
                directory.mkdir(mode=0o700)
            for relative, blob in snapshot.items():
                _exclusive(rolled/relative, blob)
            with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
                refused(lambda: Seller(rolled, restored, rpc, receipt=receipt))
                assert not signing.called and original_hashes == originals()
                log('rollback', restoredReservations=2, receiptReservations=4,
                    startDenied=True, signatures=0, originalUnchanged=True)
        finally:
            sdk.destroy_wallet(restored)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    base = Path(mkdtemp(prefix='migration-', dir=Path(os.environ['S']).resolve(strict=True)))
    with TemporaryDirectory(dir=base) as temp:
        folder = Path(temp)
        old_sdk, old_seller = first_round(folder)
        buyer, owner = old_sdk.create_wallet(), old_sdk.create_wallet()
        try:
            exercise(folder, base/'node', Path(os.environ['DAEMON']).resolve(strict=True),
                     old_sdk, old_seller, buyer, owner)
        finally:
            old_sdk.destroy_wallet(buyer)
            old_sdk.destroy_wallet(owner)
    log('complete', stopped=True, passed=True, temporaryEncryptedVaultRemoved=True)
