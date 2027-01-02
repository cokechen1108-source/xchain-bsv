"""Strictly local RPC and secret-free event records for the operator's closed lab."""
from ...m1.local_http import Loopback
import pwd
import stat
from contextlib import contextmanager, ExitStack
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import signal
import threading
import time

from ...m2.mining import light


class MiningPaused(ValueError):
    """Temporary observation failure. Only an already verified run may keep syncing."""


def check(condition, message):
    if not condition:
        raise ValueError(message)


def guard():
    check(light.CHAIN == 'xchain-pq-v4' and re.fullmatch('[0-9a-f]{64}', light.GENESIS)
          and light.GENESIS == os.environ.get('XCHAIN_FIELD_GENESIS'),
          '请先按创世准备手册绑定本次封闭网创世哈希，禁止连接快测网')


def local_args(parser):
    parser.add_argument('--data', type=Path, required=True, help='本机节点的独立数据根目录')
    parser.add_argument('--rpcport', type=int, default=39662)


def private_folder(path):
    check(path.is_absolute() and path.is_dir() and not path.is_symlink()
          and path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0,
          '请使用本人持有的独立绝对目录，权限 0700')


def exclusive(path):
    private_folder(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(fd, 'w', encoding='utf-8')


def save(path, data):
    with exclusive(path) as out:
        json.dump(data, out, separators=(',', ':'))
        out.write('\n')
        out.flush()
        os.fsync(out.fileno())


def pool_account():
    # A name pinned by the installer, never a UID supplied on the command line.
    uid = os.getuid()
    check(uid == os.geteuid() and uid > 0 and pwd.getpwuid(uid).pw_name == 'xchain-pool',
          '封闭网节点、矿池及本地查账工具仅限专用低权限账号 xchain-pool')


def read_cookie(data, chain):
    """Open each component without following links. Validate the actual descriptor."""
    if chain == 'xchain-pq-v4':
        pool_account()
    private_folder(data)
    check(data.resolve(strict=True) == data, '数据路径不得有软链接')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    uid = os.getuid()
    with ExitStack() as stack:
        parent = None
        for part in (data, chain):
            parent = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, parent)
            info = os.fstat(parent)
            check(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700,
                  '节点专用目录必须归本账号且权限为 0700')
        fd = os.open('.cookie', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
              and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 256,
              'RPC 凭据必须为本账号独占的普通文件，权限 0600')
        value = os.read(fd, 257).strip()
        check(re.fullmatch(rb'__cookie__:[0-9a-f]{64}', value), '凭据无效')
        return value


MINING_TIMEOUT = 120
BLOCK_METHODS = ('getblocktemplate', 'submitblock')


def local_node(args, *, mining=False):
    guard()
    pool_account()
    return loopback(args.data, args.rpcport, light.CHAIN, light.GENESIS, mining=mining)


def loopback(data, port, chain, genesis, *, mining=False):
    check(1024 <= port <= 65535, 'RPC 端口无效')

    transport = Loopback(HTTPConnection, port, lambda: read_cookie(data, chain), (chain, genesis))
    transport.exchange(None, 10)

    def call(method, *params):
        timeout = MINING_TIMEOUT if mining and method in BLOCK_METHODS else 10
        return transport.call(method, params, timeout)

    call.close = transport.close
    return call


@contextmanager
def journal(path, role, **meta):
    """An interrupted or failed session without an end marker cannot pass the report."""
    lock = threading.Lock()
    with exclusive(path) as out:
        def log(kind, **values):
            with lock:
                event = dict(kind=kind, unix_ns=time.time_ns(), mono_ns=time.monotonic_ns(), **values)
                out.write(json.dumps(event, separators=(',', ':')) + '\n')
                out.flush()

        log('start', role=role, genesis=light.GENESIS, network=light.CHAIN, **meta)
        yield log
        log('end')


def stopping():
    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    return done
