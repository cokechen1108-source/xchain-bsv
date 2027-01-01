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
from xchain.review1.orders.seller import Seller, TERMS
from xchain.review1.orders.window import DEFAULT_PAUSE, NoPaymentWindow
from xchain.review1.orders.network import FIELD_NAME, check_domain, network_option, node_identity


def load(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
            '请核对输入文件')
    return json.loads(path.read_bytes())


def confirm_split(terms):
    print('协商分账，仅限本机测试币。扣除手续费后按卖家、买家份数分配，尾数归买家。'
          '本次签字将永久占用结账机会，不能再按最高单结账。买家不签时只能等原退款。'
          '历史双签交易仍可竞争，先上链的有效交易为准。', file=sys.stderr)
    print('锁款', terms['lockId'], '截止高度', terms['deadline'], '原最高单', terms['highest'],
          '费率', terms['rate'], '手续费', terms['fee'], file=sys.stderr)
    for label, who, n in zip(('卖家', '买家'), ('seller', 'buyer'), terms['parts']):
        print(label, terms[who]['address'], n, '份，实收', terms[who]['value'], file=sys.stderr)
    return input('核对后输入“确认分账”签一次，其他输入取消 ').strip() == '确认分账'


def process(service, action, path=None, output=None):
    if action == 'watch':
        service.watch(lambda state: print(json.dumps(state, ensure_ascii=False), flush=True), idle_lock=True)
        return
    packet = load(path)
    if action in ('propose', 'export-offer'):
        require(set(packet) == {'source', 'sellerParts', 'buyerParts'} and
                output.is_absolute() and not os.path.lexists(output), '请提供锁款、双方份数和新输出路径')
        args = packet['source'], packet['sellerParts'], packet['buyerParts']
        offer = (service.propose(*args, confirm_split) if action == 'propose'
                 else service.export_offer(packet['source']))
        require(encoded(offer['parts']) == encoded(list(args[1:])), '份数与原单不符')
        _exclusive(output, encoded(offer))
        return dict(offerSaved=True, lockId=offer['source']['txid'])
    if action == 'settle':
        return service.settle(packet)
    if action == 'prepare':
        require(set(packet) - {'pause'} == {'lockPlan','refundPlan','buyerRefundShare'}
                and output.is_absolute(),
                '只接收退款请求，禁止载入锁款原文')
        receipt = service.prepare(packet['lockPlan'], packet['refundPlan'], packet['buyerRefundShare'],
                                  pause=packet.get('pause', DEFAULT_PAUSE))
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
    parser = argparse.ArgumentParser(description='仅限本机快测或封闭网测试币。提前发出不等于保证到账。')
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--journal',type=Path,help='另存的独立防回退记录绝对路径')
    parser.add_argument('--receipt',type=Path,required=True,help='账本外独立结账回执，首次创建，之后必须提供最新文件')
    modes = parser.add_subparsers(dest='action',required=True)
    network_option(parser)
    init=modes.add_parser('init')
    init.add_argument('--data',type=Path)
    init.add_argument('--port',type=int)
    for mode in ('prepare','accept','checkout','watch','propose','export-offer','settle'):
        cmd=modes.add_parser(mode)
        cmd.add_argument('--data',type=Path,required=True)
        cmd.add_argument('--port',type=int,required=True)
        cmd.add_argument('--pause',type=int,default=30,help='旧接口保留，实际使用每单暂停线，旧单按 30')
        if mode!='watch':
            cmd.add_argument('--input',type=Path,required=True)
        if mode in ('prepare','propose','export-offer'):
            cmd.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    check_domain(args.network)
    require(sys.stdin.isatty() and args.root.is_absolute(), '限本机终端和绝对路径')
    if sdk.network==FIELD_NAME or args.data is not None or args.port is not None:
        require(args.data is not None and args.port is not None, '请提供本机节点目录和端口')
        node_identity(LocalRPC(args.data,args.port))
    path=args.root/'guard'/'seller.vault'
    if args.action=='init':
        password=getpass('设置独立测试口令，至少 12 字符 ')
        owner=None
        try:
            require(password==getpass('重新输入 '),'口令不一致')
            owner=sdk.create_wallet()
            vault=sdk.backup_wallet(owner,password)
            password=None
            Seller.initialize(args.root,receipt=args.receipt,journal=args.journal)
            _exclusive(path,encoded(vault))
            print('卖家测试地址',owner.address)
        finally:
            password=None
            if owner is not None:
                sdk.destroy_wallet(owner)
        return
    Ledger(args.root,receipt=args.receipt,journal=args.journal)
    _private(path)
    if args.action == 'prepare':
        print('新订单确认。' + TERMS, file=sys.stderr)
    password=getpass('本机卖家测试口令 ')
    try:
        owner=sdk.restore_wallet(load(path), password)
    finally:
        password=None
    try:
        service=Seller(args.root,owner,LocalRPC(args.data,args.port),pause=args.pause,receipt=args.receipt,journal=args.journal)
        result=process(service,args.action,getattr(args,'input',None),getattr(args,'output',None))
        if result:
            print(json.dumps(result,ensure_ascii=False))
    finally:
        sdk.destroy_wallet(owner)


if __name__=='__main__':
    try:
        main()
    except NoPaymentWindow as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit('停止操作，只读并人工核对最新独立结账回执、账本、结账锁和链上状态，禁止另建副本重签。') from None
