"""Offline file handoff to one loopback fast-v4 or field-v4 node. Never signs or edits transactions."""
import argparse
import json
from pathlib import Path

from xchain.m2 import sdk
from xchain.m3.local import LocalNode
from xchain.pr1.wallet.guard import lookup
from xchain.review1.orders.window import DEFAULT_PAUSE, NoPaymentWindow, require_window
from xchain.review1.orders.network import FIELD_NAME, check_domain, network_option, node_identity


def require(value):
    if not value:
        raise ValueError('订单、链上来源或退款窗口不匹配，暂停提交')


def relay(rpc, bundle, action, *, expected_buyer=None):
    require(action in ('lock', 'refund'))
    node_identity(rpc)
    if action == 'refund' and set(bundle) == {'plan','shares','transaction'}:
        # A restored wallet can recover the child after the parent input was spent.
        # Verify both signatures and the actual confirmed joint output below.
        receipt = bundle
    else:
        require(set(bundle) - {'pause'} == {'transaction', 'lockShare', 'refund', 'lockPlan'})
        lock, parent = bundle['lockPlan'], bundle['transaction']
        receipt = bundle['refund']
        plan = receipt['plan']
        require('kind' not in lock and sdk.verify_transaction(lock, [bundle['lockShare']], parent))
        require(plan['buyer'] == lock['source']['address'] and plan['rate'] == lock['rate']
                and plan['source'] == dict(lock['outputs'][0], txid=parent['txid'], vout=0))
    plan = receipt['plan']
    require(set(receipt) == {'plan', 'shares', 'transaction'})
    require(plan['kind'] == 'refund' and plan['source']['vout'] == 0 and
            (expected_buyer is None or plan['buyer'] == expected_buyer) and
            len(plan['outputs']) == 1 and plan['outputs'][0]['address'] == plan['buyer'] and
            sdk.quote(plan)['fee'] == receipt['transaction']['fee'] and
            sdk.verify_transaction(plan, receipt['shares'], receipt['transaction']))
    source = (lock if action == 'lock' else plan)['source']
    coin = lookup(rpc, source['txid'], source['vout'])
    require(coin and coin['script'] == sdk.lock_hex(source['address'])
            and coin['value'] == source['value']
            and coin['confirmations'] >= (500 if coin['coinbase'] else 1))
    if action == 'lock':
        require_window(plan, coin['tip'] + 1, bundle.get('pause', DEFAULT_PAUSE))
        tx = parent
    else:
        require(sdk.refund_window(plan, coin['tip'] + 1)['remaining'] <= 0)
        tx = receipt['transaction']
    # lookup(..., include_mempool=True) above blocks spending an occupied source.
    # Never schedule another send after a transport failure, even if no peer saw it.
    try:
        sent = rpc('sendrawtransaction', tx['hex'])
    except (TimeoutError, OSError, RuntimeError):
        raise ValueError('提交结果不明，请核对链和等待区，只能重交原单。原交易号 ' + tx['txid']) from None
    require(sent == tx['txid'])
    return tx['txid']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='只提交本人保存的完整订单。提交回执不等于确认。')
    parser.add_argument('action', choices=('lock', 'refund'))
    parser.add_argument('pair', type=Path, help='已封存订单包或只取回退款导出的双方完整原退款单')
    parser.add_argument('--buyer', help='从独立资料核对的本人退款地址，错配时拒绝提交')
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--port', required=True, type=int)
    network_option(parser)
    args = parser.parse_args()
    check_domain(args.network)
    require(args.pair.is_file() and not args.pair.is_symlink() and args.pair.stat().st_size < 65536)
    if sdk.network == FIELD_NAME:
        from xchain.round3.field.common import loopback
        rpc = loopback(args.data, args.port, sdk.network, sdk.genesis)
    else:
        rpc = LocalNode(args.data, args.port)
    try:
        print(relay(rpc, json.loads(args.pair.read_text()), args.action, expected_buyer=args.buyer))
    except NoPaymentWindow as error:
        raise SystemExit(str(error)) from None
