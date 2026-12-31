"""Local single-writer order store. Keep the latest checkout receipt outside all ledger backups."""
from contextlib import contextmanager
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat

from xchain.m2 import sdk
from .network import check_domain

REVIEW = '最新独立结账回执缺失或与账本不符，只读并人工核对，禁止重签'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(record):
    return json.dumps(record, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _private(path, directory=False):
    mode = path.lstat()
    require(mode.st_uid == os.geteuid() and not mode.st_mode & 0o077 and
            (stat.S_ISDIR(mode.st_mode) if directory else
             stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1), '卖家记录权限或路径异常，只读核对')


def _sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _exclusive(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write(data)
        out.flush()
        os.fsync(fd)
    _sync(path.parent)
    require(path.read_bytes() == data, '卖家写盘回读失败，只读核对')


def _replace(path, data):
    tmp = path.with_name('.pending-' + secrets.token_hex(16))
    _exclusive(tmp, data)
    os.replace(tmp, path)
    _sync(path.parent)


def key(source):
    txid, index = source['txid'], source['vout']
    require(type(txid) is str and len(txid) == 64 and all(c in '0123456789abcdef' for c in txid)
            and type(index) is int and index == 0, '锁款来源错误')
    return txid + '-0'


def _external(root, receipt):
    require(receipt, REVIEW)
    path = Path(receipt)
    require(path.is_absolute() and path.parent.resolve(strict=True) == path.parent
            and path.name not in ('', '..') and root not in path.parents and path != root,
            '独立结账回执须用账本外的绝对路径，禁止软链接')
    _private(path.parent, True)
    if root.exists():
        # On case-insensitive volumes the same directory can have different spellings.
        require(not any(root.samefile(parent) for parent in path.parents), REVIEW)
    return path


def _initial(identity):
    return dict(identity, format='xchain-checkout-v2', closedCount=0, lockId=None,
                digest=sha256(encoded(identity)).hexdigest())


def _next(previous, txid, stamp):
    count = previous['closedCount'] + 1
    digest = sha256(encoded([previous['digest'], count, txid, stamp.hex()])).hexdigest()
    return dict(previous, closedCount=count, lockId=txid, digest=digest)


def _checkpoint(domain, guard, pending=None):
    """Bind the independent receipt to *all* order heads, even before checkout.

    Heads already commit to the entire canonical order including the best accepted
    bid, both signatures and (when sealed) exact wire bytes. An unreadable order
    file can still be isolated by read(); a lost or rolled-back head stops writes.
    """
    reservations = []
    for seal in guard.iterdir():
        if not seal.name.endswith('.sealed'):
            continue
        _private(seal)
        txid = seal.name[:64]
        require(seal.name == key(dict(txid=txid, vout=0)) + '.sealed', REVIEW)
        # Fixed-width checkout sequence followed by the original 32-byte order stamp.
        blob = seal.read_bytes()
        require(len(blob) == 40, REVIEW)
        reservations.append((int.from_bytes(blob[:8], 'big'), txid, blob[8:]))
    latest = _initial(domain)
    for number, txid, stamp in sorted(reservations):
        require(number == latest['closedCount'] + 1, REVIEW)
        latest = _next(latest, txid, stamp)
    heads = []
    for path in sorted(guard.glob('*.head')):
        _private(path)
        txid = path.name[:64]
        require(path.name == key(dict(txid=txid, vout=0)) + '.head', REVIEW)
        stamp = path.read_bytes()
        require(len(stamp) == 32, REVIEW)
        heads.append((txid, stamp.hex()))
    if pending:
        heads = sorted([(name, value) for name, value in heads if name != pending[0]] + [pending])
    for path in sorted(guard.glob('*.device')):
        _private(path)
        heads.append((path.name, sha256(path.read_bytes()).hexdigest()))
    if heads:
        latest['digest'] = sha256(encoded([latest['format'], latest['digest'], heads])).hexdigest()
    return latest


class Ledger:
    @staticmethod
    def initialize(root, *, receipt=None):
        """Never implicitly initialize a missing ledger on restart or restore."""
        check_domain()
        path = Path(root).absolute()
        require(path.parent.resolve(strict=True) == path.parent, '卖家账本禁止软链接')
        receipt = _external(path, receipt)
        require(not os.path.lexists(receipt), '禁止覆盖既有独立结账回执')
        path.mkdir(mode=0o700)
        for folder in ('orders', 'guard'):
            (path / folder).mkdir(mode=0o700)
        identity = dict(network=sdk.network, genesis=sdk.genesis, ledgerId=secrets.token_hex(32))
        _exclusive(path / 'identity', encoded(identity))
        _sync(path.parent)
        _exclusive(receipt, encoded(_initial(identity)))

    def __init__(self, root, *, receipt=None):
        check_domain()
        self.root = Path(root).absolute()
        self.guard = self.root / 'guard'
        self.orders = self.root / 'orders'
        self.identity = self.root / 'identity'
        require(self.root.resolve(strict=True) == self.root, '卖家账本禁止软链接')
        for folder in (self.root, self.guard, self.orders):
            _private(folder, True)
        _private(self.identity)
        self.domain = json.loads(self.identity.read_bytes())
        require(type(self.domain) is dict and set(self.domain) == {'network', 'genesis', 'ledgerId'}
                and type(self.domain['ledgerId']) is str and len(self.domain['ledgerId']) == 64
                and all(c in '0123456789abcdef' for c in self.domain['ledgerId']),
                '账本身份缺失或旧版账本，只读并人工核对，禁止重新初始化')
        require(self.domain['network'] == sdk.network and self.domain['genesis'] == sdk.genesis,
                '卖家账本网络不匹配')
        self.receipt = _external(self.root, receipt)
        with self.writer():
            pass  # Validate at startup, including when there are no orders.

    @contextmanager
    def writer(self):
        # Lock the stable parent, not a receipt inode replaced at each checkout.
        parent = os.open(self.receipt.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(parent, fcntl.LOCK_EX)
            with self.identity.open('rb') as out:
                fcntl.flock(out, fcntl.LOCK_EX)
                self._verify()
                yield
        finally:
            os.close(parent)

    def _verify(self):
        """Reconstruct from all reservations and order heads under the same exclusive lock."""
        _external(self.root, self.receipt)
        require(not os.path.lexists(self.root/'.migration-pending'),
                '迁移未完成，只读核对，禁止补签')
        for folder in (self.root, self.guard, self.orders):
            _private(folder, True)
        _private(self.identity)
        require(self.identity.read_bytes() == encoded(self.domain), REVIEW)
        require(os.path.lexists(self.receipt), REVIEW)
        _private(self.receipt)
        latest = _checkpoint(self.domain, self.guard)
        # Publish a first-refund write only if the independently persisted receipt
        # already matches the exact next image. Never rebuild or rewind the receipt.
        for pending in self.orders.glob('*.refund-write'):
            _private(pending)
            txid = pending.name[:64]
            source = dict(txid=txid, vout=0)
            require(pending.name == key(source) + '.refund-write', REVIEW)
            data, head, seal = self._paths(source)
            require(not seal.exists(), REVIEW)
            digest = sha256(pending.read_bytes()).digest()
            checkpoint = _checkpoint(self.domain, self.guard, (txid, digest.hex()))
            if self.receipt.read_bytes() == encoded(checkpoint):
                # A stale copy of an older independent receipt must never roll
                # an active order back. Only a fresh order or the exact private
                # intent named by this first write can be its predecessor.
                value = json.loads(pending.read_bytes())
                require(value['workflow'] == 2 and value['phase'] in ('PREPARING', 'OPEN', 'ABANDONED')
                        and value['refund']['plan']['source']['txid'] == txid, REVIEW)
                predecessor = value.get('intentHead')
                if data.exists():
                    _private(data)
                    before = data.read_bytes()
                    require(json.loads(before)['phase'] == 'PREPARING' and
                            sha256(before).hexdigest() == predecessor, REVIEW)
                else:
                    require((not predecessor and value['phase'] == 'PREPARING') or
                            (predecessor and predecessor == value.get('legacyMarker')), REVIEW)
                if head.exists():
                    require(head.read_bytes().hex() in (predecessor, digest.hex()), REVIEW)
                else:
                    require(not predecessor, REVIEW)
                _replace(head, digest)
                os.replace(pending, data)
                _sync(self.orders)
                latest = _checkpoint(self.domain, self.guard)
        require(self.receipt.read_bytes() == encoded(latest), REVIEW)
        return latest

    def _paths(self, source):
        name = key(source)
        return (self.orders / (name + '.json'), self.guard / (name + '.head'),
                self.guard / (name + '.sealed'))

    def refund_record(self, source):
        # A reserved checkout with unknown outcome still has a complete refund.
        # Read this packet only. This method never clears a reservation.
        data, head, _ = self._paths(source)
        _private(data)
        _private(head)
        body = data.read_bytes()
        require(sha256(body).digest() == head.read_bytes(), REVIEW)
        row = json.loads(body)
        require(encoded(row['refund']['plan']['source']) == encoded(source), '锁款来源不符')
        return row

    def read(self, source, *, allow_new=False):
        data, head, seal = self._paths(source)
        if allow_new and not any(os.path.lexists(p) for p in (data, head, seal)):
            return None
        if allow_new:
            require(os.path.lexists(data) and os.path.lexists(head),
                    '锁款退款签字已占用或记录损坏，禁止重新补签')
        row = self.refund_record(source)
        if os.path.lexists(seal):
            _private(seal)
            require(row['phase'] == 'SEALED' and seal.read_bytes()[8:] == self._stamp(row),
                    '结账已占用，签字状态不明，只读核对')
        else:
            require(row['phase'] in ('OPEN', 'FROZEN', 'PREPARING', 'ABANDONED'), '结账锁缺失，只读核对')
        return row

    @staticmethod
    def _stamp(row):
        # Keep the historical cumulative stamp compatible with v1 migration.
        fields = [row['owner'], row['anchor'], row['best']]
        if 'split' in row:
            fields.append(row['split'])
        return sha256(encoded(fields)).digest()

    def prepare_write(self, source, row):
        """Crash-safe first refund. The external receipt alone selects the committed image."""
        previous = self._verify()
        data, head, seal = self._paths(source)
        require(not seal.exists(), REVIEW)
        pending = self.orders / (key(source) + '.refund-write')
        row['intentHead'] = head.read_bytes().hex() if head.exists() else None
        body = encoded(row)
        _replace(pending, body)
        require(pending.read_bytes() == body, REVIEW)
        latest = _checkpoint(self.domain, self.guard, (source['txid'], sha256(body).hexdigest()))
        require(self.receipt.read_bytes() == encoded(previous), REVIEW)
        _replace(self.receipt, encoded(latest))
        require(self._verify() == latest and self.read(source) == row, REVIEW)

    def staged(self, source):
        path = self.orders / (key(source) + '.refund-write')
        if not os.path.lexists(path):
            return None
        _private(path)
        return json.loads(path.read_bytes())

    def _device(self, buyer, seller):
        return self.guard / (sha256(encoded([buyer, seller])).hexdigest() + '.device')

    def device(self, buyer, seller):
        path = self._device(buyer, seller)
        if not os.path.lexists(path):
            return 0
        _private(path)
        return json.loads(path.read_bytes())['device']

    def register(self, buyer, seller, message):
        previous = self._verify()
        _replace(self._device(buyer, seller), encoded(message))
        self._refresh(previous)

    def reserve(self, source, row):
        """Permanent even on crash. Never remove, replace, retry signing or reinitialize."""
        require(row['phase'] == 'FROZEN' and (row['best'] or row.get('split')), '未冻结或无结账单')
        stamp = self._stamp(row)
        previous = self._verify()
        count = previous['closedCount'] + 1
        _exclusive(self._paths(source)[2], count.to_bytes(8, 'big') + stamp)
        # Count reservations, including interrupted checkouts. Never sign before both writes
        # have been flushed and read back. An interruption between writes blocks the ledger.
        self._refresh(previous)

    def _refresh(self, previous):
        require(os.path.lexists(self.receipt), REVIEW)
        _private(self.receipt)
        require(self.receipt.read_bytes() == encoded(previous), REVIEW)
        latest = _checkpoint(self.domain, self.guard)
        _replace(self.receipt, encoded(latest))
        require(self._verify() == latest, REVIEW)

    def save(self, source, row):
        previous = self._verify()
        data, head, _ = self._paths(source)
        if row.get('workflow') != 2:
            # A v2 receipt already covers this old record. Preserve its exact
            # pre-upgrade bytes and record the transition before any mutation.
            before = data.read_bytes()
            old = data.with_suffix('.before-handshake')
            require(sha256(before).digest() == head.read_bytes(), REVIEW)
            if not old.exists():
                _exclusive(old, before)
            _private(old)
            require(old.read_bytes() == before, REVIEW)
            row.update(workflow=2, upgrade=dict(original=sha256(before).hexdigest(),
                       phase=json.loads(before)['phase'], requiresAck=row['phase'] != 'SEALED'))
        body = encoded(row)
        # Any interruption between writes is a read-only incident, never an invitation to sign.
        _replace(data, body)
        _replace(head, sha256(body).digest())
        require(self.read(source) == row, '卖家记录不一致，只读核对')
        self._refresh(previous)

    def lock_ids(self):
        # Include orphan witnesses when an order is missing after recovery. Never print arbitrary
        # filenames or parse order contents here. Each read belongs to its own error boundary.
        ids = set()
        for folder, suffix in ((self.orders, '.json'), (self.guard, '.head'), (self.guard, '.sealed')):
            for path in folder.glob('*-0' + suffix):
                txid = path.stem[:-2]
                if len(txid) == 64 and all(c in '0123456789abcdef' for c in txid):
                    ids.add(txid)
        return sorted(ids)

    def source_for(self, txid):
        path = self._paths(dict(txid=txid, vout=0))[0]
        _private(path)
        source = json.loads(path.read_bytes())['refund']['plan']['source']
        require(self._paths(source)[0] == path, '锁款记录标识异常')
        return source
