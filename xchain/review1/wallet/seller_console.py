"""Seller's local operator interface. No signing endpoint, arbitrary plan signing or key import."""
import argparse
from getpass import getpass, GetPassWarning
import json
import os
from pathlib import Path
import sys
import warnings

from xchain.m2 import sdk
from xchain.review1.orders.__main__ import LocalRPC
from xchain.review1.orders.ledger import Ledger, _exclusive, _private, encoded, require
from xchain.review1.orders.seller import Seller


def load(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
            '请核对输入文件')
    return json.loads(path.read_bytes())


def process(service, action, path=None, output=None):
    if action == 'watch':
        service.watch(lambda state: print(json.dumps(state, ensure_ascii=False), flush=True))
        return
    packet = load(path)
    if action == 'prepare':
        require(set(packet) == {'lockPlan','refundPlan','buyerRefundShare'} and output.is_absolute(),
                '只接收退款请求，禁止载入锁款原文')
        receipt = service.prepare(packet['lockPlan'],packet['refundPlan'],packet['buyerRefundShare'])
        _exclusive(output, encoded(receipt))
        return dict(refundSaved=True, lockId=receipt['plan']['source']['txid'])
    require(set(packet) == {'plan','share','transaction'} and packet['transaction'] is None,
            '只接收买家单独签署的累计付款单')
    if action == 'accept':
        return service.accept(packet['plan'], packet['share'])
    # The file chooses the outpoint only. Checkout always uses the highest
    # previously accepted amount. The console never passes a plan to checkout.
    require(action == 'checkout', '未知操作')
    source = packet['plan']['source']
    service.freeze(source)
    return service.checkout(source)


def main():
    os.umask(0o077)
    warnings.simplefilter('error', GetPassWarning)
    parser = argparse.ArgumentParser(description='仅限本机隔离快测币。提前发出不等于保证到账。')
    parser.add_argument('--root',type=Path,required=True)
    modes = parser.add_subparsers(dest='action',required=True)
    modes.add_parser('init')
    for mode in ('prepare','accept','checkout','watch'):
        cmd=modes.add_parser(mode)
        cmd.add_argument('--data',type=Path,required=True)
        cmd.add_argument('--port',type=int,required=True)
        cmd.add_argument('--pause',type=int,default=30)
        if mode!='watch':
            cmd.add_argument('--input',type=Path,required=True)
        if mode=='prepare':
            cmd.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    require(sys.stdin.isatty() and args.root.is_absolute() and sdk.network=='xchain-pq-fast-v4',
            '限本机快测终端和绝对路径')
    path=args.root/'guard'/'seller.vault'
    if args.action=='init':
        password=getpass('设置独立测试口令，至少 12 字符 ')
        require(password==getpass('重新输入 '),'口令不一致')
        owner=sdk.create_wallet()
        try:
            vault=sdk.backup_wallet(owner,password)
            Seller.initialize(args.root)
            _exclusive(path,encoded(vault))
            print('卖家测试地址',owner.address)
        finally:
            sdk.destroy_wallet(owner)
        return
    Ledger(args.root)
    _private(path)
    owner=sdk.restore_wallet(load(path), getpass('本机卖家测试口令 '))
    try:
        service=Seller(args.root,owner,LocalRPC(args.data,args.port),pause=args.pause)
        result=process(service,args.action,getattr(args,'input',None),getattr(args,'output',None))
        if result:
            print(json.dumps(result,ensure_ascii=False))
    finally:
        sdk.destroy_wallet(owner)


if __name__=='__main__':
    try:
        main()
    except Exception:
        raise SystemExit('核对未完成，停止操作。请保留账本，查验链上状态、结账锁和私有目录，禁止另建副本重签。') from None
