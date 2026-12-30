"""Operator entry for --field. Never starts, mines or funds a node automatically."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys

from ...round5.identity import prompt_pair
from ...review1.ops.start import clock_options, pool_gate
from ...round4.field import check_time, compare, live_identity, pair_args

from .common import check, journal, local_args, local_node, stopping


def check_start(rpc, args):
    current = live_identity(rpc)
    compare(args.identity_a,args.identity_b,current,getattr(args,'expected_pair',None))
    check(rpc('getconnectioncount') >= 1, '等待另一台节点完成连接')
    try:
        ready = guarded_mining_rpc(rpc, current['stamp'])('getblocktemplate')['height'] == rpc('getblockcount') + 1
    except (ValueError, KeyError, OSError) as exc:
        raise ValueError('模板未就绪，请检查创世时间与同步，等待时钟自然追上，不改系统时间或证明') from exc
    check(ready, '模板未就绪，请检查创世时间与同步，等待时钟自然追上，不改系统时间或证明')
    return current['stamp']


def guarded_mining_rpc(rpc, stamp):
    """Re-read height for every template, proposal and submission, even between pulses."""
    def call(method, *args, **kwargs):
        if method in ('getblocktemplate', 'submitblock'):
            check_time(stamp, rpc('getblockcount'))
        return rpc(method, *args, **kwargs)
    return call


def launch(serve, interface, difficulty, argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--field', action='store_true', required=True)
    parser.add_argument('--address', required=True)
    parser.add_argument('--worker', required=True)
    parser.add_argument('--port', type=int, default=3333)
    clock_options(parser)
    parser.set_defaults(role='A')
    parser.add_argument('--log', type=Path, required=True)
    local_args(parser)
    pair_args(parser)
    args = parser.parse_args(argv)
    pool_gate(args)
    from ...m2 import sdk
    from ...m2.mining import light
    check(sdk.network == light.CHAIN and sdk.genesis == light.GENESIS, 'SDK 网络不符')
    payout = bytes.fromhex(sdk.lock_hex(args.address))
    check(len(payout) == 37, '奖励地址须为单签')
    rpc = local_node(args)
    check(not interface(args.pqlan).ip.is_loopback and 1024 <= args.port <= 65535,
          '请使用封闭局域网本机地址和非特权端口')
    args.expected_pair = prompt_pair()
    pool_gate(args)
    check_start(rpc, args)
    check(sys.stdin.isatty(), '请在本机交互终端输入本次矿机专用口令')
    password = getpass.getpass('矿机一次性口令（16 至 32 个可打印 ASCII 字符） ')
    check(16 <= len(password) <= 32 and all(33 <= ord(c) <= 126 for c in password),
          '矿机测试口令长度或字符无效')
    pool_gate(args)
    stamp = check_start(rpc, args)  # Input at the password prompt may take time.
    pool_gate(args)
    check_time(stamp, rpc("getblockcount"))
    stop = stopping()
    with journal(args.log, 'pool', share_difficulty=difficulty) as log:
        with serve(guarded_mining_rpc(rpc, stamp), payout, args.worker, password, args.port,
                   pqlan=args.pqlan, journal=log) as endpoint:
            print(json.dumps(dict(host=endpoint[0], port=endpoint[1], worker=args.worker,
                                  share_difficulty=difficulty)), flush=True)
            while not stop.wait(5):
                check_time(stamp, rpc('getblockcount'))
                log('pulse', peers=rpc('getconnectioncount'))
