"""Operator entry for --field. Never starts, mines or funds a node automatically."""
import argparse
import getpass
import json
import os
from pathlib import Path
import socket
import sys
import time

from ...round5.identity import prompt_pair
from ...review8.start.permit import MeasurementPending, reason
from ...review1.ops.start import clock_options, pool_gate
from ...round4.field import check_time, compare, live_identity, pair_args

from .common import BLOCK_METHODS, MINING_TIMEOUT, check, journal, local_args, local_node, stopping


def check_start(rpc, args, *, journal=None, gate=None):
    current = live_identity(rpc)
    compare(args.identity_a,args.identity_b,current,getattr(args,'expected_pair',None))
    check(rpc('getconnectioncount') >= 1, '等待另一台节点完成连接')
    try:
        guarded = guarded_mining_rpc(rpc, current['stamp'], journal=journal, gate=gate)
        ready = guarded('getblocktemplate')['height'] == rpc('getblockcount') + 1
    except (ValueError, KeyError, OSError) as exc:
        raise ValueError('模板未就绪，请检查创世时间与同步，等待时钟自然追上，不改系统时间或证明') from exc
    check(ready, '模板未就绪，请检查创世时间与同步，等待时钟自然追上，不改系统时间或证明')
    return current['stamp']


def guarded_mining_rpc(rpc, stamp, *, journal=None, gate=None):
    """Re-read height for every template, proposal and submission, even between pulses."""
    def field_gate():
        try:
            if gate is not None:
                gate()
            check_time(stamp, rpc('getblockcount'))
        except Exception as exc:
            if gate is not None and journal is not None:
                journal('safety_stop', reason=reason(exc))
            raise

    def call(method, *args, **kwargs):
        if method not in BLOCK_METHODS:
            return rpc(method, *args, **kwargs)
        before_gate = time.monotonic()
        try:
            field_gate()
        except Exception as exc:
            if method == 'submitblock':
                exc.pool_step = 'post_proposal_gate'
                exc.pool_started = before_gate
            raise
        sending = time.monotonic()
        try:
            return rpc(method, *args, **kwargs)
        except Exception as exc:
            exc.pool_started = sending
            if not isinstance(exc, (TimeoutError, socket.timeout)):
                raise
            # Never log RPC arguments or exception text, or retry an uncertain submission.
            if journal is not None:
                if method == 'submitblock':
                    stage, message = 'submit', '正式提交超时，结果未知，未重发'
                elif args and isinstance(args[0], dict) and args[0].get('mode') == 'proposal':
                    stage, message = 'proposal', '整块预检查超时'
                else:
                    stage, message = 'template', '获取挖矿任务超时'
                journal('rpc_timeout', stage=stage, timeout_seconds=MINING_TIMEOUT, message=message)
            raise
    if gate is not None:
        call.field_gate = field_gate
    return call


def launch(serve, interface, difficulty, argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--field', action='store_true', required=True)
    parser.add_argument('--address', required=True)
    parser.add_argument('--worker', required=True)
    parser.add_argument('--port', type=int, default=3333)
    clock_options(parser, register=True)
    parser.set_defaults(role='A')
    parser.add_argument('--log', type=Path, required=True)
    local_args(parser)
    pair_args(parser)
    args = parser.parse_args(argv)
    receipt = pool_gate(args)

    def gate():
        pool_gate(args, initial=False, expected=receipt)

    from ...m2 import sdk
    from ...m2.mining import light
    check(sdk.network == light.CHAIN and sdk.genesis == light.GENESIS, 'SDK 网络不符')
    payout = bytes.fromhex(sdk.lock_hex(args.address))
    check(len(payout) == 37, '奖励地址须为单签')
    rpc = local_node(args, mining=True)
    check(not interface(args.pqlan).ip.is_loopback and 1024 <= args.port <= 65535,
          '请使用封闭局域网本机地址和非特权端口')
    args.expected_pair = prompt_pair()
    gate()
    # Preflight runs before the live journal opens. Only create a log here on failure.
    def startup_timeout(kind, **event):
        with journal(args.log, 'pool', share_difficulty=difficulty) as log:
            log(kind, **event)

    check_start(rpc, args, journal=startup_timeout, gate=gate)
    check(sys.stdin.isatty(), '请在本机交互终端输入本次矿机专用口令')
    password = getpass.getpass('矿机一次性口令（16 至 32 个可打印 ASCII 字符） ')
    check(16 <= len(password) <= 32 and all(33 <= ord(c) <= 126 for c in password),
          '矿机测试口令长度或字符无效')
    gate()
    stamp = check_start(rpc, args, journal=startup_timeout, gate=gate)  # The prompt may take time.
    gate()
    check_time(stamp, rpc("getblockcount"))
    stop = stopping()
    with journal(args.log, 'pool', share_difficulty=difficulty) as log:
        guarded = guarded_mining_rpc(rpc, stamp, journal=log, gate=gate)
        with serve(guarded, payout, args.worker, password, args.port,
                   pqlan=args.pqlan, journal=log) as endpoint:
            print(json.dumps(dict(host=endpoint[0], port=endpoint[1], worker=args.worker,
                                  share_difficulty=difficulty)), flush=True)
            while not stop.wait(5):
                try:
                    guarded.field_gate()
                except MeasurementPending:
                    continue
                log('pulse', peers=rpc('getconnectioncount'))
