"""Isolated buyer/seller fixture. No live field RPC, keys in memory only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
from unittest.mock import Mock, patch

from xchain.m2 import sdk
from xchain.review1.orders import checkpoint, journal, ledger
from xchain.review1.orders.seller import Seller
from xchain.review1.wallet.relay import relay
from xchain.review2.field.check import Fixture


def log(case, **data):
    print(json.dumps(dict(case=case, **data), ensure_ascii=False), flush=True)


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except (ValueError, OSError):
        return
    raise AssertionError('unexpected acceptance')


class Order:
    def __init__(self, a, b, *, delay=0):
        self.base = Path(tempfile.mkdtemp(dir=os.environ['S'])).resolve()
        self.root = self.base / 'ledger'
        self.receipt = self.base / 'checkout' / 'latest'
        self.path = self.base / 'append' / 'events'
        self.receipt.parent.mkdir(mode=0o700)
        self.path.parent.mkdir(mode=0o700)
        self.paths = self.root, self.receipt, self.path
        self.owner = b
        self.rpc = rpc = Fixture()
        Seller.initialize(self.root, receipt=self.receipt, journal=self.path)
        self.live = self.start()
        joint = sdk.joint_address(a.address, b.address)
        parent = dict(txid='ab'*32, vout=0, value=20_000_000, address=a.address)
        rpc.coins[parent['txid'], 0] = parent, 550
        lock = sdk.payment(parent, joint, 10_000_000, 1000)
        share = sdk.sign_plan(a, lock)
        tx = sdk.combine(lock, [share])
        self.coin = coin = dict(lock['outputs'][0], txid=tx['txid'], vout=0)
        self.height = rpc.height + 1 + delay
        plan = sdk.refund(coin, a.address, 1000, rpc.height + 1)
        self.request = lock, plan, sdk.sign_plan(a, plan)
        self.refund = self.live.prepare(*self.request, pause=1)
        assert not rpc.sent and sdk.verify_transaction(plan, self.refund['shares'], self.refund['transaction'])
        pair = dict(lockPlan=lock, lockShare=share, transaction=tx, refund=self.refund, pause=1)
        assert relay(rpc, pair, 'lock') == tx['txid'] and rpc.sent == [tx['hex']]
        rpc.coins.pop((parent['txid'], 0))
        rpc.coins[coin['txid'], 0] = coin, self.height
        rpc.height = self.height + 5
        self.deadline = min(self.height + 31, plan['locktime'] - 5)
        self.bids = {}
        for amount in (20_000, 30_000, 50_000, 60_000):
            pay = sdk.cumulative(coin, b.address, amount, 1000)
            self.bids[amount] = pay, sdk.sign_plan(a, pay)

    def start(self, watch=False, root=None):
        return Seller(root or self.root, self.owner.address if watch else self.owner,
                      self.rpc, receipt=self.receipt, journal=self.path)

    def receive(self, amount):
        assert self.live.accept(*self.bids[amount])['highest'] == amount

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def observe_refund(self):
        packet = self.refund
        rpc = self.rpc
        rpc.height = packet['plan']['locktime']
        txid = packet['transaction']['txid']
        assert relay(rpc, packet, 'refund') == txid
        rpc.height += 1
        rpc.coins.pop((self.coin['txid'], 0))
        rpc.coins[txid, 0] = packet['plan']['outputs'][0], rpc.height
        n = len(rpc.sent)
        assert self.start(True).tick(self.coin)['state'] == 'REFUNDED'
        assert self.start().tick(self.coin)['state'] == 'REFUNDED' and len(rpc.sent) == n


def timing(a, b):
    o = Order(a, b)
    o.rpc.height -= 1
    reject(o.receive, 20_000)
    o.rpc.height += 1
    o.receive(20_000)
    o.receive(50_000)
    assert o.live.status(o.coin)['confirmations'] == 6
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        for left in range(5, -1, -1):
            o.rpc.height = o.deadline - left
            service = o.start(watch=left < 3)
            row = service.tick(o.coin)
            assert row['autoCloseHeight'] == o.deadline - 3 and row['blocksToDeadline'] == left
            assert service.status(o.coin) == row and '自动结账高度' in row['notice']
            assert row['blocksToClose'] == max(0, left - 3)
            assert row['phase'] == ('OPEN' if left > 3 else 'SEALED')
            assert row['highest'] == 50_000 and sign.call_count == int(left <= 3)
            assert row['missed'] == (left == 0)
            if left <= 3:
                assert row['state'] == 'SENT' and o.rpc.sent[-1] == o.rpc.sent[1]
                reject(o.receive, 60_000)
            log('F09-height', left=left, height=row['tip'], automatic=row['autoCloseHeight'],
                state=row['state'], highest=row['highest'], signs=sign.call_count, phase=row['phase'])
        assert sign.call_args.args[1] == o.bids[50_000][0]
        o.observe_refund()
        assert sign.call_count == 1
    log('F22-order', domain=sdk.network, refundBeforeLock=True, fiveRejected=True,
        sixConfirmed=True, cumulative=[20000, 50000], automatic=True,
        keylessRestartExactReplay=True, refundWon=True, stoppedAfterRefund=True)
    empty = Order(a, b)
    empty.rpc.height = empty.deadline
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        assert empty.live.tick(empty.coin)['phase'] == 'OPEN'
        reject(empty.receive, 20_000)
        empty.observe_refund()
        assert not sign.called
    short = Order(a, b, delay=30)
    assert short.rpc.height == short.deadline - 2
    short.receive(20_000)
    reject(short.receive, 50_000)
    assert short.live.tick(short.coin)['state'] == 'SENT'
    late = Order(a, b)
    late.receive(50_000)
    late.rpc.height = late.deadline - 1
    locked = late.start(True).tick(late.coin)
    assert locked['state'] == 'UNLOCK_REQUIRED' and '请解锁' in locked['notice']
    assert late.start().tick(late.coin)['state'] == 'SENT'
    log('F09-other', noOfferNoSign=True, fullRefund=True, lateResume=True, unlockRequired=True,
        shortWindowFirstBidClosedNextPoll=True, rejectedFurtherBids=True)


def cutoff(a, b):
    for delay in (0, 30):
        for frozen in (False, True):
            for offset in (0, 1):
                o = Order(a, b, delay=delay)
                o.receive(50_000)
                if frozen:
                    o.live.freeze(o.coin)
                o.rpc.height = o.deadline + offset
                with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
                    reject(o.live.freeze, o.coin)
                    reject(o.live.checkout, o.coin)
                    for watch in (True, False):
                        row = o.start(watch).tick(o.coin)
                        assert row['missed'] and row['state'] == 'PAUSED' and row['claimId'] is None
                        assert '禁止首次补签' in row['notice'] and '解锁' not in row['notice']
                        assert row['phase'] == ('FROZEN' if frozen else 'OPEN')
                        assert not o.live.store._paths(o.coin)[2].exists()
                    assert not sign.called and len(o.rpc.sent) == 1
                log('S-02-cutoff', delay=delay, deadline=o.deadline, tip=o.rpc.height,
                    frozen=frozen, manualDenied=True, automaticDenied=True, newSigns=0, newSends=0)

    # Simulate a new tip while validating the bid and during the durable reservation.
    for stage in ('verification', 'reservation', 'still-open'):
        o = Order(a, b)
        o.receive(50_000)
        o.live.freeze(o.coin)
        o.rpc.height = o.deadline - 2
        before = stage == 'verification'
        target, method = (sdk, 'verify_share') if before else (o.live.store, 'reserve')
        original = getattr(target, method)

        def advance(*args, **kwargs):
            result = original(*args, **kwargs)
            o.rpc.height = o.deadline - int(stage == 'still-open')
            return result

        with patch.object(target, method, side_effect=advance), \
                patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
            if stage == 'still-open':
                assert o.live.checkout(o.coin)['state'] == 'SENT' and sign.call_count == 1
            else:
                reject(o.live.checkout, o.coin)
                assert not sign.called and len(o.rpc.sent) == 1
                assert o.live.store._paths(o.coin)[2].exists() == (not before)
                if not before:
                    reject(o.start)  # No reopening an interrupted checkout reservation.
        log('S-02-moving', stage=stage, signs=sign.call_count, deadline=o.deadline, tip=o.rpc.height)

    for left in (4, 3, 2, 1):
        o = Order(a, b)
        o.receive(20_000)
        o.rpc.height = o.deadline - left
        if left > 3:
            o.receive(50_000)
        else:
            reject(o.receive, 50_000)
        log('S-04-add', left=left, highest=o.live.status(o.coin)['highest'])
    o = Order(a, b)
    o.rpc.height = o.deadline - 1
    o.receive(20_000)
    reject(o.receive, 50_000)
    assert o.live.tick(o.coin)['state'] == 'SENT'
    log('S-04-first', left=1, accepted=True, furtherDenied=True)


def reminders(a):
    from xchain.review1.orders import seller
    for text in ('卖家在线', '后台运行', '钱包已解锁', '不保管', '不代签', '不会自动失效'):
        assert text in seller.TERMS
    with closing(sdk.create_wallet()) as owner:
        o = Order(a, owner)
        o.receive(50_000)
        now = [100]
        states = []
        with patch.object(seller.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
            o.live.watch(states.append, once=True, idle_lock=True)
            o.rpc.height = o.deadline - 5
            now[0] += 599
            assert '当前已解锁' in o.live.tick(o.coin)['notice']
            assert o.start(True).status(o.coin)['state'] == 'UNLOCK_REQUIRED'
            now[0] += 1
            for left in (5, 4, 3):
                o.rpc.height = o.deadline - left
                state = o.live.tick(o.coin)
                assert state['state'] == 'UNLOCK_REQUIRED' and '本人重新解锁' in state['notice']
                assert state['phase'] == ('FROZEN' if left == 3 else 'OPEN')
                assert o.live.status(o.coin) == state and not owner.unlocked
            assert not sign.called and len(o.rpc.sent) == 1
            log('S-03-remind', lockedAt=600, warnedAt=[5,4,3], newSigns=0, newSends=0)
    with closing(sdk.create_wallet()) as owner:
        o = Order(a, owner)
        o.receive(20_000)
        o.rpc.height = o.deadline - 5
        owner.close()
        assert o.live.tick(o.coin)['state'] == 'UNLOCK_REQUIRED'
        log('S-03-closed', retainedPublicAddress=True, prompted=True)


def restore_files(snapshot):
    for p, data in snapshot.items():
        p.write_bytes(data)


def rollback(a, b):
    o = Order(a, b)
    o.receive(20_000)
    previous = o.snapshot()
    old_receipt, old_events = o.receipt.read_bytes(), o.path.read_bytes()
    o.receive(50_000)
    current, latest = o.snapshot(), o.live.store.confirm()
    assert old_receipt == o.receipt.read_bytes() and o.path.read_bytes().startswith(old_events)
    restore_files(previous)
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        reject(o.start)
        reject(o.receive, 30_000)
        reject(o.live.freeze, o.coin)
        reject(o.live.checkout, o.coin)
        reject(o.live.tick, o.coin)
        assert not sign.called and len(o.rpc.sent) == 1
    restore_files(current)
    assert o.start().status(o.coin)['highest'] == 50_000
    assert checkpoint.inspect(*o.paths)['consistent']
    backup = o.base / 'backup'
    for target in (o.root / 'backup', o.path.parent / 'backup', o.receipt.parent / 'backup', o.base):
        reject(checkpoint.backup, o.live.store, target)
    alias = o.base / 'alias'
    alias.symlink_to(o.root)
    reject(checkpoint.backup, o.live.store, alias / 'backup')
    reject(Seller.initialize, o.base / 'unsafe', receipt=o.base/'new', journal=alias/'alias')
    reject(o.start, root=alias)
    checkpoint.backup(o.live.store, backup)
    assert (backup / journal.RESTORED).is_file()
    assert {p.relative_to(backup) for p in backup.rglob('*') if p.is_file()
            and p.name != journal.RESTORED} == {
        p.relative_to(o.root) for p in current}
    reject(o.start, root=backup)
    reject(Seller.initialize, o.base/'alternative', receipt=o.base/'new',
           journal=backup/'orders'/'alias')
    for proof in (None, '', 'f'*64, latest[:32], latest.upper()):
        reject(checkpoint.restore, backup, o.receipt, o.path, proof)
    assert checkpoint.restore(backup, o.receipt, o.path, latest) != latest
    assert o.start(root=backup).status(o.coin)['highest'] == 50_000
    reject(o.start)
    service = o.start(root=backup)
    service.freeze(o.coin)

    def compete(_):
        try:
            return o.start(root=backup).checkout(o.coin)['state']
        except ValueError:
            return 'refused'

    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        with ThreadPoolExecutor(2) as threads:
            assert sorted(threads.map(compete, range(2))) == ['SENT', 'refused']
        assert sign.call_count == 1 and len(o.rpc.sent) == 2
        latest = service.store.confirm()
        restore_files(previous)
        o.receipt.write_bytes(old_receipt)
        reject(o.start)
        reject(o.live.tick, o.coin)
        o.path.write_bytes(old_events)
        # Same directory and same file identities. A cold open must still detect an
        # ordinary in-place overwrite, before the offline checkpoint is consulted.
        reject(o.start)
        reject(checkpoint.restore, *o.paths, latest)
        reject(o.live.tick, o.coin)
        assert sign.call_count == 1 and len(o.rpc.sent) == 2
    log('F10-F25-rollback', old=20000, highest=50000, rejected=30000, restartDenied=True,
        checkoutDenied=True, twoStoresDenied=True, coldInPlaceOverwriteDenied=True,
        threeStoresDeniedWithOfflineProof=True,
        missingMalformedWrongProofsRejected=5, validOfflineProof=True, inactiveBackup=True,
        backupAliasesRejected=True, concurrentCheckoutWinners=1, signatures=1, staleSends=0)


def faults(a, b):
    for failure in ('order', 'head', 'append', 'ack', 'seal', 'receipt', 'reservation', 'reservedAck'):
        o = Order(a, b)
        o.receive(20_000)
        reserved = failure in ('seal', 'receipt', 'reservation', 'reservedAck')
        if reserved:
            o.live.freeze(o.coin)
        data, head, seal = o.live.store._paths(o.coin)
        original = ledger._replace

        def fault(path, body):
            if path == {'order': data, 'head': head, 'receipt': o.receipt}.get(failure):
                raise OSError('test interruption')
            original(path, body)

        def stop(*args, **kwargs):
            raise OSError('test interruption')

        if failure == 'seal':
            injection = patch.object(ledger, '_exclusive', side_effect=stop)
        elif failure in ('append', 'reservation'):
            injection = patch.object(o.live.store.journal, 'append', side_effect=stop)
        elif failure in ('ack', 'reservedAck'):
            injection = patch.object(journal, '_replace', side_effect=stop)
        else:
            injection = patch.object(ledger, '_replace', side_effect=fault)
        with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
            with injection:
                if reserved:
                    reject(o.live.checkout, o.coin)
                else:
                    reject(o.receive, 50_000)
            if failure in ('order', 'seal'):
                # Failure before the first write left the previous acknowledged state intact.
                assert o.start().status(o.coin)['highest'] == 20_000
            else:
                reject(o.start)
                reject(o.live.tick, o.coin)
            assert not sign.called and len(o.rpc.sent) == 1
        log('F10-write-fault', before=failure, signatures=0, newSends=0)
    o = Order(a, b)
    o.receive(20_000)
    o.live.freeze(o.coin)
    o.live.checkout(o.coin)
    watch = o.start(True)
    n = len(o.rpc.sent)
    raw = o.path.read_bytes()
    for corrupt in (raw[:-1], raw[:-100], raw.replace(b'OPEN', b'XKEN', 1)):
        o.path.write_bytes(corrupt)
        reject(o.start)
        reject(watch.tick, o.coin)
    o.path.rename(o.base / 'withheld')
    reject(o.start)
    reject(watch.tick, o.coin)
    reject(checkpoint.upgrade, *o.paths, b.address, o.rpc)
    assert not o.path.exists() and len(o.rpc.sent) == n
    log('F25-journal', tornRejected=True, alteredRejected=True, missingRejected=True,
        reinitializationRejected=True, staleSends=0)


def upgrade(a, b):
    o = Order(a, b)
    o.receive(50_000)
    # Construct a v1-only fixture from unchanged files. Never move a real ledger.
    root = o.base / 'legacy'
    for p in (root, root/'guard', root/'orders'):
        p.mkdir(mode=0o700)
    for p, data in o.snapshot().items():
        if not p.name.startswith('.journal'):
            ledger._exclusive(root / p.relative_to(o.root), data)
    paths = (root, o.receipt, o.path.with_name('v1'))
    before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign:
        reject(Seller, root, b, o.rpc, receipt=o.receipt, journal=paths[-1])
        coin = o.rpc.coins.pop((o.coin['txid'], 0))
        reject(checkpoint.upgrade, *paths, b.address, o.rpc)
        assert not paths[-1].exists() and all(p.read_bytes() == d for p, d in before.items())
        o.rpc.coins[o.coin['txid'], 0] = coin
        checkpoint.upgrade(*paths, b.address, o.rpc)
        assert Seller(root, b, o.rpc, receipt=o.receipt, journal=paths[-1]).status(o.coin)['highest'] == 50_000
        reject(checkpoint.upgrade, *paths, b.address, o.rpc)
        assert not sign.called and len(o.rpc.sent) == 1
    log('F25-v1', missingChainEvidenceRejected=True, explicitUpgrade=True,
        originalsIntact=True, secondUpgradeDenied=True, signatures=0, newSends=0)


def idle_watch(a):
    from xchain.review1.orders import seller
    from xchain.review1.wallet import seller_console
    import io
    from contextlib import redirect_stdout
    for sealed in (False, True):
        with closing(sdk.create_wallet()) as owner:
            o = Order(a, owner)
            o.receive(20_000)
            if sealed:
                o.live.freeze(o.coin)
                o.live.checkout(o.coin)
            now = [10]
            output = io.StringIO()
            def sleep(_):
                if now[0] == 10:
                    now[0] = 609
                elif now[0] == 609:
                    assert o.live.wallet is owner
                    now[0] = 610
                    o.rpc.height = o.deadline - 3
                else:
                    raise StopIteration
            with patch.object(seller.time, 'monotonic', side_effect=lambda: now[0]), \
                    patch.object(seller.time, 'sleep', side_effect=sleep), \
                    patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as sign, redirect_stdout(output):
                try:
                    seller_console.process(o.live, 'watch')
                except StopIteration:
                    pass
                else:
                    raise AssertionError('watch unexpectedly returned')
            states = [json.loads(msg)['state'] for msg in output.getvalue().splitlines()]
            assert 'LOCKED' in states and o.live.wallet is None and not sign.called
            assert not owner._seed and owner._key._key is None
            if sealed:
                assert states[-1] == 'SENT' and len(o.rpc.sent) == 5 and len(set(o.rpc.sent[1:])) == 1
            else:
                assert states[-1] == 'UNLOCK_REQUIRED' and len(o.rpc.sent) == 1
            log('F16-seller', alreadySigned=sealed, unlockedAt=599, lockedAt=600,
                finalState=states[-1], newSigns=0, keyHandleClosed=True)


def stage_old(a, b):
    # Fresh synthetic first-round layout, with no independent receipt or per-order pause.
    from xchain.review1.orders.migrate import migrate
    o = Order(a, b)
    o.receive(20_000)
    old, staged = o.base/'first', o.base/'staged'
    for folder in (old, old/'orders', old/'guard'):
        folder.mkdir(mode=0o700)
    ledger._exclusive(old/'identity', ledger.encoded([sdk.network, sdk.genesis]))
    row = o.live.store.read(o.coin)
    row.pop('pause')
    body = ledger.encoded(row)
    name = ledger.key(o.coin)
    ledger._exclusive(old/'orders'/(name+'.json'), body)
    ledger._exclusive(old/'guard'/(name+'.head'), sha256(body).digest())
    receipt = o.receipt.with_name('staged')
    path = o.path.with_name('staged')
    report = migrate(old, b.address)
    result = migrate(old, b.address, root=staged, receipt=receipt, confirm=report['digest'])
    assert result['journalUpgradeRequired']
    reject(Seller, staged, b, o.rpc, receipt=receipt, journal=path)
    checkpoint.upgrade(staged, receipt, path, b.address, o.rpc)
    service = Seller(staged, b, o.rpc, receipt=receipt, journal=path)
    assert service.status(o.coin)['highest'] == 20_000 and service.status(o.coin)['pause'] == 30
    o.rpc.height = o.deadline - 3
    assert service.tick(o.coin)['state'] == 'SENT'
    log('F25-first-round', syntheticLegacy=True, blockedBeforeUpgrade=True, upgraded=True,
        originalUntouched=(old/'orders'/(name+'.json')).read_bytes() == body, newAutoClose=True)


def tools(a, b):
    o = Order(a, b)
    o.receive(20_000)
    base = [sys.executable, '-B', '-m', 'xchain.review1.orders.checkpoint']
    def run(*args, root=o.root, expected=True, proof=''):
        cmd = base + ['--root', root, '--journal', o.path, '--receipt', o.receipt, *args]
        result = subprocess.run(cmd, input=proof + '\n', text=True, capture_output=True)
        assert (result.returncode == 0) == expected, args[0]
        return result.stdout.strip()
    old = run('export')
    run('verify', proof=old)
    o.receive(50_000)
    run('verify', proof=old, expected=False)
    current = run('export')
    report = json.loads(run('check'))
    assert report['separate'] and report['consistent'] and report['sameDevice']
    target = o.base / 'copy'
    run('backup', '--to', target)
    run('export', root=target, expected=False)
    run('restore', root=target, expected=False)
    run('restore', root=target, proof=old, expected=False)
    run('restore', root=target, proof=current)
    assert run('export', root=target) != current
    run('check', expected=False)
    help_result = subprocess.run([sys.executable, '-B', '-m', 'xchain.review8.wall.launch',
                                  'seller', '--help'], capture_output=True)
    assert not help_result.returncode and b'--journal' in help_result.stdout
    log('F25-cli', check=True, sameDevice=report['sameDevice'], separate=True,
        exportAndVerify=True, backup=True, restoredWithExternalFingerprint=True,
        olderProofDenied=True, oldCopyDisabled=True, launcherHelp=True)


def field_guards(a, b):
    from xchain.review1.orders.__main__ import LocalRPC
    from xchain.round3.field import common
    o = Order(a, b)
    o.receive(50_000)
    o.rpc.height = o.deadline - 3
    n = len(o.rpc.sent)
    with patch.object(sdk, 'sign_plan', wraps=sdk.sign_plan) as signing:
        for key, bad in [('network', 'other'), ('genesis', 'f'*64)]:
            good = getattr(o.rpc, key)
            setattr(o.rpc, key, bad)
            reject(o.start)
            reject(o.live.tick, o.coin)
            reject(o.live.prepare, *o.request, pause=1)
            setattr(o.rpc, key, good)
        with patch.dict(os.environ):
            os.environ.pop('XCHAIN_FIELD_GENESIS')
            reject(o.start)
            reject(o.live.tick, o.coin)
            reject(o.live.prepare, *o.request, pause=1)
        with patch.object(common, 'read_cookie', return_value=os.urandom(32)) as credentials, \
                patch.object(common, 'HTTPConnection') as connection:
            def reply(result):
                response = Mock(status=200)
                response.read.return_value = json.dumps(dict(id=1, result=result)).encode()
                return response
            connection.return_value.getresponse.side_effect = [
                reply(dict(chain=sdk.network)), reply(sdk.genesis)]
            o.live.rpc = LocalRPC(o.base, 39100)
            credentials.return_value = os.urandom(32)
            requests = connection.return_value.request.call_count
            reject(o.live.tick, o.coin)
            reject(o.live.prepare, *o.request, pause=1)
            assert connection.return_value.request.call_count == requests
        assert not signing.called and len(o.rpc.sent) == n
    log('F22-guards', wrongNetwork=True, wrongGenesis=True, missingPin=True, changedCookie=True,
        newSends=0, signatures=0, realField='没有数据')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    os.umask(0o077)
    with closing(sdk.create_wallet()) as buyer, closing(sdk.create_wallet()) as owner:
        timing(buyer, owner)
        cutoff(buyer, owner)
        reminders(buyer)
        if sdk.network == 'xchain-pq-v4':
            field_guards(buyer, owner)
        rollback(buyer, owner)
        faults(buyer, owner)
        upgrade(buyer, owner)
        if sdk.network != 'xchain-pq-v4':
            idle_watch(buyer)
            stage_old(buyer, owner)
            tools(buyer, owner)
