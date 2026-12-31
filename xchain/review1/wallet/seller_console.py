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
from xchain.review1.orders.ledger import Ledger, _exclusive, _external, _private, encoded, require
from xchain.review1.orders.seller import Seller, TEST_RATE
from xchain.review1.orders.window import DEFAULT_PAUSE, NoPaymentWindow
from xchain.review1.orders.network import FIELD_NAME, check_domain, network_option, node_identity


def load(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
            '请核对输入文件')
    return json.loads(path.read_bytes())


def confirm_split(preview):
    """The local terminal is the seller's UI. No file or CLI flag can supply approval."""
    require(sys.stdin.isatty(), '分账须由卖家在本机终端确认')
    buyer, seller = preview['buyer'], preview['seller']
    print(f"本机卖家分账确认 · {preview['network']} · 锁款 {preview['lockId']}\n"
          f"金额单位为最小单位。锁款 {preview['locked']}，此前累计单最高 {preview['highest']}。\n"
          f"先扣手续费 {preview['fee']}，每千字节 {preview['rate']}。卖家取净额的 "
          f"{preview['sellerBps']}/10000，向下取整，零头留给买家。\n"
          f"买家 {buyer['address']} 收 {buyer['value']}\n"
          f"卖家 {seller['address']} 收 {seller['value']}\n"
          f"当前链高须低于 {preview['deadline']}。确认后立即签字并广播一笔分账，不再补签付款。\n"
          f"分账不会删除原退款单。退款最早在第 {preview['refundHeight']} 块生效，"
          "同一笔锁款只有一笔结算能上链。", file=sys.stderr)
    print("确认请手动输入 分账 ，其他输入取消。", file=sys.stderr, flush=True)
    require(input().strip() == '分账', '卖家拒绝分账，未签字')
    return preview['confirmation']


def process(service, action, path=None, output=None):
    if action == 'watch':
        service.watch(lambda state: print(json.dumps(state, ensure_ascii=False), flush=True))
        return
    packet = load(path)
    if action == 'prepare':
        require(set(packet) - {'pause'} == {'lockPlan','refundPlan','buyerRefundShare'}
                and output.is_absolute(),
                '只接收退款请求，禁止载入锁款原文')
        receipt = service.prepare(packet['lockPlan'], packet['refundPlan'], packet['buyerRefundShare'],
                                  pause=packet.get('pause', DEFAULT_PAUSE))
        _exclusive(output, encoded(receipt))
        return dict(refundSaved=True, lockId=receipt['plan']['source']['txid'])
    if action in ('closure', 'checkout', 'split') and (output is not None or action == 'closure'):
        require(output is not None and not os.path.lexists(_external(service.store.root, output)),
                '结账通知须另存到账本外的私有目录，禁止覆盖')
    if action in ('closure', 'refund-only'):
        require(set(packet) == {'plan', 'shares', 'transaction'} and
                packet['plan'].get('kind') == 'refund' and
                sdk.verify_transaction(packet['plan'], packet['shares'], packet['transaction']),
                '请提供本机原始完整退款单')
        source = packet['plan']['source']
        if action == 'closure':
            notice = service.closure(source)
            _exclusive(output, encoded(notice))
            return dict(closureSaved=True, lockId=notice['lockId'], claimId=notice['claimId'])
        preview = service.preview_refund_only(source)
        require(sys.stdin.isatty(), '须由卖家在本机终端确认')
        print(f"本机卖家 {preview['seller']} · {preview['network']} · 锁款 {preview['lockId']}\n"
              f"放弃最高付款单 {preview['highest']}，永久停止本单收款、结账与分账。\n"
              f"不发新交易。保留原退款单，最早第 {preview['refundHeight']} 块可退给买家 "
              f"{preview['buyer']['address']} 共 {preview['buyer']['value']}，"
              f"手续费 {preview['fee']}，金额均为最小单位。\n"
              "确认请手动输入 仅退款 ，其他输入取消。", file=sys.stderr, flush=True)
        require(input().strip() == '仅退款', '已取消，原订单保持不变')
        return service.refund_only(source, confirmation=preview['confirmation'])
    require(set(packet) == {'plan','share','transaction'} and packet['transaction'] is None,
            '只接收买家单独签署的付款单或分账单')
    if action == 'split':
        preview = service.preview_split(packet['plan'], packet['share'])
        confirmation = confirm_split(preview)
        result = service.split(packet['plan'], packet['share'], confirmation=confirmation)
    else:
        require(packet['plan'].get('kind') == 'cumulative', '此操作仅接收累计付款单')
        if action == 'accept':
            return service.accept(packet['plan'], packet['share'])
        # The file chooses the outpoint only. Checkout always uses the highest
        # previously accepted amount. The console never passes a plan to checkout.
        require(action == 'checkout', '未知操作')
        source = packet['plan']['source']
        service.freeze(source)
        result = service.checkout(source)
    if output is not None:
        _exclusive(output, encoded(service.closure(packet['plan']['source'])))
        result['closureSaved'] = True
    return result


def main():
    os.umask(0o077)
    warnings.simplefilter('error', GetPassWarning)
    parser = argparse.ArgumentParser(description='仅限本机快测或封闭网测试币。提前发出不等于保证到账。')
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--receipt',type=Path,required=True,help='账本外独立结账回执，首次创建，之后必须提供最新文件')
    modes = parser.add_subparsers(dest='action',required=True)
    network_option(parser)
    init=modes.add_parser('init')
    init.add_argument('--data',type=Path)
    init.add_argument('--port',type=int)
    for mode in ('prepare','accept','checkout','split','refund-only','closure','watch'):
        cmd=modes.add_parser(mode)
        cmd.add_argument('--data',type=Path,required=True)
        cmd.add_argument('--port',type=int,required=True)
        cmd.add_argument('--rate',type=int,default=TEST_RATE,help='新单费率，最小单位/千字节，本机测试配置为 1000')
        cmd.add_argument('--pause',type=int,default=30,help='旧接口保留，实际使用每单暂停线，旧单按 30')
        if mode!='watch':
            cmd.add_argument('--input',type=Path,required=True)
        if mode in ('prepare','closure','checkout','split'):
            cmd.add_argument('--output',type=Path,required=mode in ('prepare','closure'))
        if mode == 'closure':
            cmd.add_argument('--address', required=True, help='卖家公开地址，只取原通知，无需解锁')
    args=parser.parse_args()
    check_domain(args.network)
    require(sys.stdin.isatty() and args.root.is_absolute(), '限本机终端和绝对路径')
    if sdk.network==FIELD_NAME or args.data is not None or args.port is not None:
        require(args.data is not None and args.port is not None, '请提供本机节点目录和端口')
        node_identity(LocalRPC(args.data,args.port))
    path=args.root/'guard'/'seller.vault'
    if args.action=='init':
        password=getpass('设置独立测试口令，至少 12 字符 ')
        require(password==getpass('重新输入 '),'口令不一致')
        owner=sdk.create_wallet()
        try:
            vault=sdk.backup_wallet(owner,password)
            Seller.initialize(args.root,receipt=args.receipt)
            _exclusive(path,encoded(vault))
            print('卖家测试地址',owner.address)
        finally:
            sdk.destroy_wallet(owner)
        return
    if args.action == 'closure':
        service = Seller(args.root, args.address, LocalRPC(args.data, args.port), receipt=args.receipt)
        print(json.dumps(process(service, args.action, args.input, args.output), ensure_ascii=False))
        return
    Ledger(args.root,receipt=args.receipt)
    _private(path)
    owner=sdk.restore_wallet(load(path), getpass('本机卖家测试口令 '))
    try:
        service=Seller(args.root,owner,LocalRPC(args.data,args.port),pause=args.pause,receipt=args.receipt,rate=args.rate)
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
