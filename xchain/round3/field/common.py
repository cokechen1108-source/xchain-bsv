"""Strictly local RPC and secret-free event records for the operator's closed lab."""
import base64
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import signal
import threading
import time

from ...m2.mining import light


def check(condition, message):
    if not condition:
        raise ValueError(message)


def guard():
    check(light.CHAIN == 'xchain-pq-v3' and re.fullmatch('[0-9a-f]{64}', light.GENESIS)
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


def local_node(args):
    guard()
    private_folder(args.data)
    net = args.data / light.CHAIN
    cookie = net / '.cookie'
    check(not net.is_symlink() and not cookie.is_symlink() and cookie.is_file()
          and cookie.stat().st_uid == os.getuid() and not cookie.stat().st_mode & 0o077,
          '请核对本机节点目录、RPC 凭据归属与权限')
    check(1024 <= args.rpcport <= 65535, 'RPC 端口无效')
    auth = 'Basic ' + base64.b64encode(cookie.read_bytes().strip()).decode('ascii')

    def call(method, *params):
        # HTTPConnection never follows proxies or redirects. No remote RPC option.
        client = HTTPConnection('127.0.0.1', args.rpcport, timeout=10)
        try:
            client.request('POST', '/', json.dumps(dict(id=1, method=method, params=params)),
                           {'Content-Type':'application/json', 'Authorization':auth})
            response = client.getresponse()
            check(response.status == 200, '本机 RPC 调用失败，核对节点及同步状态')
            reply = json.loads(response.read())
            check(reply.get('id') == 1 and not reply.get('error'), '本机 RPC 返回异常')
            return reply['result']
        finally:
            client.close()

    check(call('getblockchaininfo')['chain'] == light.CHAIN, '节点与指定封闭网不一致')
    actual = call('getblockhash', 0)
    check(actual == light.GENESIS, f'本机创世指纹 {actual} 与独立预期 {light.GENESIS} 不一致，停止')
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
