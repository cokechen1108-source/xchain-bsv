"""Operator entry for --field. Never starts, mines or funds a node automatically."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys

from .common import check, journal, local_args, local_node, stopping


def launch(serve, interface, difficulty):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--field', action='store_true', required=True)
    parser.add_argument('--address', required=True)
    parser.add_argument('--worker', required=True)
    parser.add_argument('--port', type=int, default=3333)
    parser.add_argument('--pqlan', required=True)
    parser.add_argument('--log', type=Path, required=True)
    local_args(parser)
    args = parser.parse_args()
    rpc = local_node(args)
    from ...m2 import sdk
    from ...m2.mining import light
    check(sdk.network == light.CHAIN and sdk.genesis == light.GENESIS, 'SDK 网络不符')
    payout = bytes.fromhex(sdk.lock_hex(args.address))
    check(len(payout) == 37, '奖励地址须为单签')
    check(not interface(args.pqlan).ip.is_loopback and 1024 <= args.port <= 65535,
          '请使用封闭局域网本机地址和非特权端口')
    check(rpc('getconnectioncount') >= 1, '等待另一台节点完成连接')
    check(rpc('getblocktemplate')['height'] == rpc('getblockcount') + 1,
          '模板未就绪，请检查同步与创世时间')
    check(sys.stdin.isatty(), '请在本机交互终端输入本次矿机专用口令')
    password = getpass.getpass('矿机一次性口令（16 至 32 个可打印 ASCII 字符） ')
    check(16 <= len(password) <= 32 and all(33 <= ord(c) <= 126 for c in password),
          '矿机测试口令长度或字符无效')
    stop = stopping()
    with journal(args.log, 'pool', share_difficulty=difficulty) as log:
        with serve(rpc, payout, args.worker, password, args.port,
                   pqlan=args.pqlan, journal=log) as endpoint:
            print(json.dumps(dict(host=endpoint[0], port=endpoint[1], worker=args.worker,
                                  share_difficulty=difficulty)), flush=True)
            while not stop.wait(5):
                log('pulse', peers=rpc('getconnectioncount'))
