"""Offline file handoff to one loopback fast-v4 node. Never signs or edits transactions."""
import argparse
import json
from pathlib import Path

from xchain.m2 import sdk
from xchain.m3.local import LocalNode
from xchain.pr1.wallet.guard import lookup


def require(value):
    if not value:
        raise ValueError('订单、链上来源或退款窗口不匹配，暂停提交')


def relay(rpc, bundle, action):
    require(action in ('lock', 'refund') and sdk.network == 'xchain-pq-fast-v4')
    if action == 'refund' and set(bundle) == {'plan','shares','transaction'}:
        # A restored wallet can recover the child after the parent input was spent.
        # Verify both signatures and the actual confirmed joint output below.
        receipt = bundle
    else:
        require(set(bundle) == {'transaction', 'lockShare', 'refund', 'lockPlan', 'pause'})
        lock, parent = bundle['lockPlan'], bundle['transaction']
        receipt = bundle['refund']
        plan = receipt['plan']
        require('kind' not in lock and sdk.verify_transaction(lock, [bundle['lockShare']], parent))
        require(plan['buyer'] == lock['source']['address'] and plan['rate'] == lock['rate']
                and plan['source'] == dict(lock['outputs'][0], txid=parent['txid'], vout=0))
    plan = receipt['plan']
    require(plan['kind'] == 'refund' and plan['source']['vout'] == 0 and
            sdk.verify_transaction(plan, receipt['shares'], receipt['transaction']))
    source = (lock if action == 'lock' else plan)['source']
    coin = lookup(rpc, source['txid'], source['vout'])
    require(coin and coin['script'] == sdk.lock_hex(source['address'])
            and coin['value'] == source['value']
            and coin['confirmations'] >= (500 if coin['coinbase'] else 1))
    window = sdk.refund_window(plan, coin['tip'] + 1, bundle.get('pause',30))
    if action == 'lock':
        require(not window['paused'] and window['remaining'] > 6)
        tx = parent
    else:
        require(window['remaining'] <= 0)
        tx = receipt['transaction']
    require(rpc('sendrawtransaction', tx['hex']) == tx['txid'])
    return tx['txid']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='只提交本人保存的完整订单。提交回执不等于确认。')
    parser.add_argument('action', choices=('lock', 'refund'))
    parser.add_argument('pair', type=Path)
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    require(args.pair.is_file() and not args.pair.is_symlink() and args.pair.stat().st_size < 65536)
    print(relay(LocalNode(args.data, args.port), json.loads(args.pair.read_text()), args.action))
