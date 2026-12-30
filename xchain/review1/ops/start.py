"""One operator entry for the disconnected field node and pool. Never a consensus check."""
import argparse
from http.client import HTTPException
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from types import SimpleNamespace

from ...m2.mining import light, stratum
from ...round3.field.common import (check, exclusive, guard, local_node, pool_account,
                                    private_folder, save, stopping)
from ...round4 import field
from ...round5 import clock

RPC = 39662
P2P = 39663


def clock_options(parser):
    parser.add_argument('--pqlan', required=True)
    parser.add_argument('--peer', required=True)
    parser.add_argument('--record', type=Path, required=True)


def verify_clock(args):
    clock.run(SimpleNamespace(action='check', role=args.role, pqlan=args.pqlan,
                              peer=args.peer, record=args.record))


def session(args):
    # No cookie content or derived secret in the handoff. This marker only
    # prevents accidental use of a different process, not a hostile local owner.
    info = (args.data/light.CHAIN/'.cookie').lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
          and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
          '节点凭据权限异常')
    return dict(genesis=light.GENESIS, pqlan=args.pqlan, peer=args.peer, role=args.role,
                rpcport=args.rpcport, data=str(args.data), device=info.st_dev,
                inode=info.st_ino, created_ns=info.st_ctime_ns)


def pool_gate(args):
    pool_account()
    guard()
    verify_clock(args)
    private_folder(args.log.parent)
    path = args.log.parent/'node.ready'
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
          and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 and info.st_size < 4096
          and json.loads(path.read_bytes()) == session(args), '请使用本次统一启动的 A 节点和日志目录')


def node_command(args):
    pool_account()
    guard()
    verify_clock(args)
    field.preflight(args.data, args.seal, sync_only=getattr(args, 'join_existing', False))
    private_folder(args.log)
    daemon = args.data.parent/'bin'/'bitcoind'
    check(args.data.resolve(strict=True) == args.data and daemon.resolve(strict=True) == daemon
          and daemon.is_file() and daemon.stat().st_uid in (0, os.getuid())
          and not daemon.stat().st_mode & 0o022 and os.access(daemon, os.X_OK),
          '请核实专用目录及已审核的节点程序')
    cookie = args.data/light.CHAIN/'.cookie'
    check(not cookie.exists() and not cookie.is_symlink(), '凭据已存在，请先核实本机节点是否停妥')
    cmd = [str(daemon), '-xchainpq=1', '-pqgenesis='+args.seal.read_text().strip(),
           '-pqexpected='+light.GENESIS, f'-datadir={args.data}', f'-port={P2P}',
           f'-rpcport={RPC}', '-pqlan='+args.pqlan, '-pqpeer='+args.peer]
    if args.role == 'B':
        cmd.append(f'-connect={args.peer}:{P2P}')
    return cmd


def sync_existing(args, node, stop, rpc):
    # Separate mode: local observation only. Never issue node.ready or start
    # a pool, even while the caller has no headers or sees a reorganization.
    current = session(args)
    while not stop.is_set():
        check(node.poll() is None and session(args) == current, '同步进程或凭据已变更')
        seen = field.live_identity(rpc, sync_only=True)
        info = rpc('getblockchaininfo')
        check(info['chain'] == light.CHAIN, '同步节点网络不符')
        if (seen['height'] > 0 and seen['height'] == info['blocks'] == info['headers']
                and rpc('getconnectioncount') > 0):
            verify_clock(args)
            confirmed = field.live_identity(rpc)
            if (confirmed['height'] == seen['height']
                    and rpc('getbestblockhash') == info['bestblockhash']):
                print('本机已验证至当前已知区块头，高度', confirmed['height'],
                      '。同步专用进程将停止。核对双方链头后按正常流程重新启动。', flush=True)
                return
        stop.wait(5)
    raise ValueError('同步已中止，未签发就绪凭据')


def supervise(args):
    cmd = node_command(args)
    env = {k: os.environ[k] for k in ('LANG', 'PATH', 'TMPDIR') if k in os.environ}
    env['HOME'] = str(args.data.parent)
    stop = stopping()
    with exclusive(args.log/'node.pid') as pid:
        node = subprocess.Popen(cmd, cwd=args.data, env=env, stdin=subprocess.DEVNULL)
        try:
            pid.write(str(node.pid)+'\n')
            pid.flush()
            deadline = time.monotonic()+90
            while True:
                check(not stop.is_set() and node.poll() is None, '启动中止')
                try:
                    rpc = local_node(args)
                    break
                except (OSError, ValueError, HTTPException):
                    if time.monotonic() >= deadline:
                        raise
                    stop.wait(.2)
            verify_clock(args)
            if args.join_existing:
                return sync_existing(args, node, stop, rpc)
            field.live_identity(rpc)  # A reopened directory is never evidence of a first block.
            current = session(args)
            save(args.log/'node.ready', current)
            print('本轮节点与时间检查通过，请核对双机连接并导出身份。', flush=True)
            while not stop.wait(5):
                if node.poll() is not None:
                    check(node.returncode == 0, '节点非正常退出')
                    break
                check(session(args) == current, '节点凭据已变更，停止联调')
                field.live_identity(rpc)
        finally:
            if node.poll() is None:
                node.terminate()
                node.wait()


def main(argv=None):
    os.umask(0o077)
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['pool']:
        from ...round3.field import pool
        return pool.launch(stratum.serve, stratum.interface, stratum.SHARE_DIFFICULTY,
                           ['--field', *argv[1:]])
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(required=True)
    sub.add_parser('pool', help='启动 A 机矿池，使用 pool --help 查看参数')
    node = sub.add_parser('node', allow_abbrev=False)
    node.add_argument('--role', choices=['A', 'B'], required=True)
    node.add_argument('--data', type=Path, required=True)
    node.add_argument('--seal', type=Path, required=True)
    node.add_argument('--log', type=Path, required=True)
    node.add_argument('--join-existing', action='store_true',
                      help='仅同步已有链，核对后退出，不允许启动矿池')
    node.set_defaults(rpcport=RPC)
    clock_options(node)
    supervise(parser.parse_args(argv))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, HTTPException, KeyError, TypeError) as exc:
        raise SystemExit(f'启动条件未满足或运行检查失败，已停止。{exc}') from None
