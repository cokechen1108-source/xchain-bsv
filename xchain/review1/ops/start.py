"""One operator entry for the disconnected field node and pool. Never a consensus check."""
import argparse
import fcntl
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
from ...round3.field.common import (MiningPaused, check, exclusive, guard, local_node, pool_account,
                                    save, stopping)
from ...round4 import field
from ...round5 import clock
from ...review8.start import devices, permit

RPC = 39662
P2P = 39663


def clock_options(parser, *, register=False):
    if register:
        parser.add_argument('--devices', type=Path, help='专用登记表，默认在对时目录下的 devices.json')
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


def issue(args, log, observed):
    process = permit.running(args, log)
    check(process['supervisor'] == os.getpid(), permit.RESTART)
    check(devices.verify(args) == observed, '设备登记变化，停止出块')
    receipt = dict(session=session(args), process=process,
                   clock=permit.current_clock(args), device=observed)
    save(log/'node.ready', receipt)
    return receipt


def recheck(args, device, measurement):
    """Never allow one unavailable observation to hide an identity change."""
    check(type(device) is dict and type(measurement) is dict, permit.RESTART)
    try:
        devices.verify(args, expected=device)
    except MiningPaused:
        permit.current_clock(args, measurement)
        raise
    permit.current_clock(args, measurement)


def audit(args, log, *, initial=True, expected=None):
    pool_account()
    guard()
    if initial:
        verify_clock(args)
    current = session(args)
    try:
        check(not (log/'node.stop').exists() and not (log/'node.stop').is_symlink(), permit.RESTART)
        receipt = json.loads(permit.private_read(log/'node.ready'))
        check(type(receipt) is dict and receipt.get('session') == current and
              (expected is None or expected == receipt), permit.RESTART)
        check(permit.running(args, log) == receipt['process'], permit.RESTART)
        recheck(args, receipt['device'], receipt['clock'])
    except (OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(permit.RESTART) from exc
    return receipt


def pool_gate(args, *, initial=True, expected=None):
    check(args.role == 'A', '仅允许 A 机开矿池')
    return audit(args, args.log.parent, initial=initial, expected=expected)


def inspect(args):
    audit(args, args.log, initial=False)
    permit.current_clock(args)
    field.live_identity(local_node(args))
    print('只读核对通过，节点程序、目录、凭据、本次统一启动记录、对时和登记设备一致。')


def recovery_age(args):
    # A runs the pool. B keeps its normal age check and connects to A.
    values = getattr(args, 'maxtipage', None)
    if values is None:
        return None
    check(args.role == 'A' and not getattr(args, 'join_existing', False),
          '--maxtipage 仅允许 A 机应急重启，不能用于 --join-existing 同步')
    check(len(values) == 1, '--maxtipage 只能指定一次')
    text = values[0]
    seconds = text.lstrip('0')
    # Bound conversion even with arbitrarily many leading zeros.
    check(text.isascii() and text.isdigit() and 1 <= len(seconds) <= 19 and
          int(seconds) <= 2**63 - 1, '--maxtipage 必须是 1 至 9223372036854775807 的正整数秒数')
    return seconds


def node_command(args):
    age = recovery_age(args)
    pool_account()
    guard()
    verify_clock(args)
    field.preflight(args.data, args.seal, sync_only=getattr(args, 'join_existing', False))
    permit.directory(args.log)
    daemon = permit.daemon(args)
    cookie = args.data/light.CHAIN/'.cookie'
    check(not cookie.exists() and not cookie.is_symlink(), '凭据已存在，请先核实本机节点是否停妥')
    cmd = [str(daemon), '-xchainpq=1', '-pqgenesis='+args.seal.read_text().strip(),
           '-pqexpected='+light.GENESIS, f'-datadir={args.data}', f'-port={P2P}',
           f'-rpcport={RPC}', '-pqlan='+args.pqlan, '-pqpeer='+args.peer]
    if args.role == 'B':
        cmd.append(f'-connect={args.peer}:{P2P}')
    if age is not None:
        cmd.append('-maxtipage=' + age)
    return cmd


def sync_existing(args, node, stop, rpc, observed):
    # Separate mode: local observation only. Never issue node.ready or start
    # a pool, even while the caller has no headers or sees a reorganization.
    current = session(args)
    initial = permit.current_clock(args)
    while not stop.is_set():
        check(node.poll() is None and session(args) == current, '同步进程或凭据已变更')
        seen = field.live_identity(rpc, sync_only=True)
        try:
            recheck(args, observed, initial)
        except MiningPaused as exc:
            print(permit.reason(exc) + '。继续同步，暂不确认同步完成。', file=sys.stderr, flush=True)
            stop.wait(5)
            continue
        info = rpc('getblockchaininfo')
        check(info['chain'] == light.CHAIN, '同步节点网络不符')
        if (seen['height'] > 0 and seen['height'] == info['blocks'] == info['headers']
                and rpc('getconnectioncount') > 0):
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
    observed = devices.verify(args)
    for name in ('node.ready', 'node.stop'):
        check(not (args.log/name).exists() and not (args.log/name).is_symlink(),
              '启动日志目录必须是新的一次，不允许沿用旧记录')
    env = {k: os.environ[k] for k in ('LANG', 'PATH', 'TMPDIR') if k in os.environ}
    env['HOME'] = str(args.data.parent)
    stop = stopping()
    with exclusive(args.log/'node.pid') as pid:
        fcntl.flock(pid, fcntl.LOCK_EX | fcntl.LOCK_NB)
        node = subprocess.Popen(cmd, cwd=args.data, env=env, stdin=subprocess.DEVNULL)
        try:
            pid.write(str(node.pid)+'\n')
            pid.flush()
            os.fsync(pid.fileno())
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
                return sync_existing(args, node, stop, rpc, observed)
            field.live_identity(rpc)  # A reopened directory is never evidence of a first block.
            receipt = issue(args, args.log, observed)
            print('本轮节点与时间检查通过，请核对双机连接并导出身份。', flush=True)
            while not stop.wait(5):
                if node.poll() is not None:
                    check(node.returncode == 0, '节点非正常退出')
                    break
                try:
                    field.live_identity(rpc)
                    audit(args, args.log, initial=False, expected=receipt)
                except MiningPaused as exc:
                    # Every mining step independently repeats the full gate.
                    print(permit.reason(exc) + '。暂停出块，保留查账和同步。', file=sys.stderr, flush=True)
                except Exception as exc:
                    # Never log RPC or process arguments, cookies or untrusted node errors.
                    save(args.log/'node.stop', dict(reason=permit.reason(exc), unix_ns=time.time_ns()))
                    raise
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
    for name, handler in [('node', supervise), ('check', inspect)]:
        command = sub.add_parser(name, allow_abbrev=False)
        command.add_argument('--role', choices=['A', 'B'], required=True)
        command.add_argument('--data', type=Path, required=True)
        command.add_argument('--log', type=Path, required=True)
        command.set_defaults(rpcport=RPC, handler=handler)
        clock_options(command, register=True)
        if name == 'node':
            command.add_argument('--seal', type=Path, required=True)
            command.add_argument('--maxtipage', metavar='秒', action='append',
                                 help='仅限全网停机后手动恢复 A 机。出块后立即去掉并重启，B 机保持默认。')
            command.add_argument('--join-existing', action='store_true',
                                 help='仅同步已有链，核对后退出，不允许启动矿池')
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, HTTPException, KeyError, TypeError) as exc:
        raise SystemExit(f'启动条件未满足或运行检查失败，已停止。{exc}') from None
