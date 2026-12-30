"""Local, private single-writer order store. Keep guard/ independent of order backups."""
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


class Ledger:
    @staticmethod
    def initialize(root):
        """Never implicitly initialize a missing ledger on restart or restore."""
        check_domain()
        path = Path(root).absolute()
        require(path.parent.resolve(strict=True) == path.parent, '卖家账本禁止软链接')
        path.mkdir(mode=0o700)
        for folder in ('orders', 'guard'):
            (path / folder).mkdir(mode=0o700)
        _exclusive(path / 'identity', encoded([sdk.network, sdk.genesis]))
        _sync(path.parent)

    def __init__(self, root):
        check_domain()
        self.root = Path(root).absolute()
        self.guard = self.root / 'guard'
        self.orders = self.root / 'orders'
        self.identity = self.root / 'identity'
        require(self.root.resolve(strict=True) == self.root, '卖家账本禁止软链接')
        for folder in (self.root, self.guard, self.orders):
            _private(folder, True)
        _private(self.identity)
        require(self.identity.read_bytes() == encoded([sdk.network, sdk.genesis]), '卖家账本网络不匹配')

    @contextmanager
    def writer(self):
        with self.identity.open('rb') as out:
            fcntl.flock(out, fcntl.LOCK_EX)
            yield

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
            require(row['phase'] == 'SEALED' and seal.read_bytes() == self._stamp(row),
                    '结账已占用，签字状态不明，只读核对')
        else:
            require(row['phase'] in ('OPEN', 'FROZEN'), '结账锁缺失，只读核对')
        return row

    @staticmethod
    def _stamp(row):
        return sha256(encoded([row['owner'], row['anchor'], row['best']])).digest()

    def reserve(self, source, row):
        """Permanent even on crash. Never remove, replace, retry signing or reinitialize."""
        require(row['phase'] == 'FROZEN' and row['best'], '未冻结或无付款单')
        _exclusive(self._paths(source)[2], self._stamp(row))

    def save(self, source, row):
        data, head, _ = self._paths(source)
        body = encoded(row)
        # Any interruption between writes is a read-only incident, never an invitation to sign.
        _replace(data, body)
        _replace(head, sha256(body).digest())
        require(self.read(source) == row, '卖家记录不一致，只读核对')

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
