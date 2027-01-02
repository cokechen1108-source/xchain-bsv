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
    return dict(identity, format='xchain-checkout-v1', closedCount=0, lockId=None,
                digest=sha256(encoded(identity)).hexdigest())


def _next(previous, txid, stamp):
    count = previous['closedCount'] + 1
    digest = sha256(encoded([previous['digest'], count, txid, stamp.hex()])).hexdigest()
    return dict(previous, closedCount=count, lockId=txid, digest=digest)


class Ledger:
    @staticmethod
    def initialize(root, *, receipt=None, journal=None):
        """Never implicitly initialize a missing ledger on restart or restore."""
        check_domain()
        path = Path(root).absolute()
        require(path.parent.resolve(strict=True) == path.parent, '卖家账本禁止软链接')
        receipt = _external(path, receipt)
        require(not os.path.lexists(receipt), '禁止覆盖既有独立结账回执')
        from .journal import location
        journal = location(path, receipt, journal, create=True)
        require(not os.path.lexists(journal), '禁止覆盖独立防回退记录')
        path.mkdir(mode=0o700)
        for folder in ('orders', 'guard'):
            (path / folder).mkdir(mode=0o700)
        identity = dict(network=sdk.network, genesis=sdk.genesis, ledgerId=secrets.token_hex(32))
        _exclusive(path / 'identity', encoded(identity))
        _sync(path.parent)
        _exclusive(receipt, encoded(_initial(identity)))
        store = Ledger._open(path, receipt, journal)
        with store._lock():
            store.journal.initialize('initialize')

    def __init__(self, root, *, receipt=None, journal=None):
        self._load(root, receipt)
        self._attach(journal)
        with self.writer():
            pass  # Validate all three stores at startup, including when there are no orders.

    @classmethod
    def _open(cls, root, receipt, journal):
        # For offline inspection / explicit provisioning. All mutations still require a journal.
        store = cls.__new__(cls)
        store._load(root, receipt)
        store._attach(journal)
        return store

    def _load(self, root, receipt):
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

    def _attach(self, journal):
        from .journal import Journal, location
        self.journal = Journal(self, location(self.root, self.receipt, journal))

    @contextmanager
    def writer(self):
        with self._lock():
            self.journal.verify()
            yield

    def confirm(self, *, reserved=False):
        self._verify()
        return self.journal.verify(reserved=reserved)

    @contextmanager
    def _lock(self):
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
        """Reconstruct only from immutable reservations, never from mutable order progress."""
        _external(self.root, self.receipt)
        require(not os.path.lexists(self.root/'.migration-pending'),
                '迁移未完成，只读核对，禁止补签')
        for folder in (self.root, self.guard, self.orders):
            _private(folder, True)
        _private(self.identity)
        require(self.identity.read_bytes() == encoded(self.domain), REVIEW)
        require(os.path.lexists(self.receipt), REVIEW)
        _private(self.receipt)
        reservations = []
        for seal in self.guard.iterdir():
            if not seal.name.endswith('.sealed'):
                continue
            _private(seal)
            txid = seal.name[:64]
            require(seal.name == key(dict(txid=txid, vout=0)) + '.sealed', REVIEW)
            # Fixed-width checkout sequence followed by the original 32-byte order stamp.
            blob = seal.read_bytes()
            require(len(blob) == 40, REVIEW)
            reservations.append((int.from_bytes(blob[:8], 'big'), txid, blob[8:]))
        latest = _initial(self.domain)
        for number, txid, stamp in sorted(reservations):
            require(number == latest['closedCount'] + 1, REVIEW)
            latest = _next(latest, txid, stamp)
        require(self.receipt.read_bytes() == encoded(latest), REVIEW)
        return latest

    def _paths(self, source):
        name = key(source)
        return (self.orders / (name + '.json'), self.guard / (name + '.head'),
                self.guard / (name + '.sealed'))

    def read(self, source, *, allow_new=False):
        data, head, seal = self._paths(source)
        if allow_new and not any(os.path.lexists(p) for p in (data, head, seal)):
            return None
        for p in (data, head):
            _private(p)
        body = data.read_bytes()
        require(sha256(body).digest() == head.read_bytes(), '账本回退或写盘未完成，只读核对')
        row = json.loads(body)
        require(encoded(row['refund']['plan']['source']) == encoded(source), '锁款来源不符')
        if os.path.lexists(seal):
            _private(seal)
            require(row['phase'] in ('SEALED', 'OFFERED') and
                    (row['phase'] != 'OFFERED' or row.get('negotiation') and row.get('sellerShare')) and
                    seal.read_bytes()[8:] == self._stamp(row),
                    '结账已占用，签字状态不明，只读核对')
        else:
            require(row['phase'] in ('OPEN', 'FROZEN') and 'negotiation' not in row,
                    '结账锁缺失，只读核对')
        return row

    @staticmethod
    def _stamp(row):
        fields = [row['owner'], row['anchor'], row['best']]
        if 'negotiation' in row:
            fields.append(row['negotiation'])
        return sha256(encoded(fields)).digest()

    def reserve(self, source, row):
        """Permanent even on crash. Never remove, replace, retry signing or reinitialize."""
        require(row['phase'] == 'FROZEN' and (row['best'] or row.get('negotiation')), '未冻结或无付款单')
        stamp = self._stamp(row)
        previous = self._verify()
        self.journal.verify()
        latest = _next(previous, source['txid'], stamp)
        _exclusive(self._paths(source)[2], latest['closedCount'].to_bytes(8, 'big') + stamp)
        # Count reservations, including interrupted checkouts. Never sign before both writes
        # have been flushed and read back. An interruption between writes blocks the ledger.
        require(os.path.lexists(self.receipt), REVIEW)
        _private(self.receipt)
        require(self.receipt.read_bytes() == encoded(previous), REVIEW)
        _replace(self.receipt, encoded(latest))
        require(self._verify() == latest, REVIEW)
        self.journal.append('reserve', source)

    def save(self, source, row):
        data, head, _ = self._paths(source)
        self.confirm(reserved=row['phase'] in ('SEALED', 'OFFERED'))
        body = encoded(row)
        # Any interruption between writes is a read-only incident, never an invitation to sign.
        _replace(data, body)
        _replace(head, sha256(body).digest())
        require(self.read(source) == row, '卖家记录不一致，只读核对')
        self._verify()
        self.journal.append(row['phase'], source)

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

    def save_observations(self, changes):
        """Under writer(). Only chain observations, never a new bid, seal, signature or relay."""
        if not changes:
            self.confirm()
            return
        writes = {}
        for source, row in changes:
            previous = self.read(source)
            for field in ('progress', 'anchor', 'disputed', 'scan'):
                if field in row:
                    previous[field] = row[field]
                else:
                    previous.pop(field, None)
            body = encoded(row)
            require(encoded(previous) == body, REVIEW)
            data, head, _ = self._paths(source)
            require(data not in writes, REVIEW)
            writes[data], writes[head] = body, sha256(body).digest()
        self._verify()
        expected = self.journal.verify(replacements={
            path.name: sha256(body).hexdigest() for path, body in writes.items()})
        for path, body in writes.items():
            _replace(path, body)
        for source, row in changes:
            require(self.read(source) == row, REVIEW)
        # A torn write or concurrent modification must stop the whole ledger.
        self._verify()
        self.journal.append('observe', expected=expected)

    def source_for(self, txid):
        path = self._paths(dict(txid=txid, vout=0))[0]
        _private(path)
        source = json.loads(path.read_bytes())['refund']['plan']['source']
        require(self._paths(source)[0] == path, '锁款记录标识异常')
        return source
