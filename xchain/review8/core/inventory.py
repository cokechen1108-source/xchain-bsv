"""只读清点。只读取指定的订单、公开交易和本机隔离节点。不会补签或发出交易。"""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from xchain.m2 import sdk
from xchain.m2.mining import light, standard
from xchain.review1.orders.network import check_domain, network_option, node_identity
from xchain.round3.field.common import loopback

UNKNOWN = '没有数据'


def read(path):
    if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 8_000_000:
        raise ValueError()
    return json.loads(path.read_bytes())


def documents(obj):
    if isinstance(obj, list):
        for item in obj:
            yield from documents(item)
    elif isinstance(obj, dict):
        if 'network' in obj and obj['network'] != sdk.network:
            raise ValueError()
        if 'genesis' in obj and obj['genesis'] != sdk.genesis:
            raise ValueError()
        if 'hex' in obj:
            yield obj, None, '公开文件声明'
        elif 'transaction' in obj:
            tx = obj['transaction']
            plan = obj.get('plan', obj.get('lockPlan'))
            kind = None
            source = '公开文件声明'
            if plan is not None:
                shares = obj.get('shares', [obj.get('lockShare')])
                if not sdk.verify_transaction(plan, shares, tx):
                    raise ValueError()
                source = '已核对方案和签字'
                kind = {'refund':'退款', 'cumulative':'付款',
                        'negotiated':'协商分账'}.get(plan.get('kind'), '锁款或直付')
            yield tx, kind, source
            if 'refund' in obj:
                yield from documents(obj['refund'])
        elif 'refund' in obj:
            yield from documents(obj['refund'])
            if obj.get('claim'):
                yield from documents(obj['claim'])
            elif obj.get('negotiation'):
                plan, proof = obj['negotiation']['plan'], obj['sellerShare']
                if (plan['kind'] != 'negotiated' or not sdk.verify_share(plan, proof) or
                        sdk.public_address(proof['publicKey']) != plan['seller']):
                    raise ValueError()
                yield sdk.quote(plan), '协商分账（仅卖家签字）', '未拼装，没有交易编号'
            elif obj.get('best'):
                best = obj['best']
                if not sdk.verify_share(best['plan'], best['buyer']):
                    raise ValueError()
                yield sdk.quote(best['plan']), '付款（仅买家签字）', '未拼装，没有交易编号'
        else:
            raise ValueError()
    else:
        raise ValueError()


def inventory(rpc, ledger=None, public=(), mempool=False):
    check_domain()
    rows, issues, seen = [], [], set()
    if rpc:
        node_identity(rpc)
    minimum = sdk.node_rate(rpc) if rpc else None
    pool = {}
    if rpc:
        try:
            pool = rpc('getrawmempool', True)
            if not isinstance(pool, dict):
                raise ValueError()
        except Exception:
            pool = {}
            issues.append('等待区无法读取')

    def add(tx, kind, evidence):
        size, fee = tx['bytes'], tx['fee']
        tid = tx.get('txid')
        state = UNKNOWN
        note = None
        if tid is not None:
            if not re.fullmatch('[0-9a-f]{64}', tid):
                raise ValueError()
            if 'hex' in tx:
                raw = bytes.fromhex(tx['hex'])
                if len(raw) != size or light.txid(raw) != tid:
                    raise ValueError()
                light.outputs(raw)
                note = standard.warning(raw)
                if not kind:
                    kind = '疑似退款（有时间锁）' if any(raw[-4:]) else '付款或其他'
            if tid in pool:
                state = '等待中'
                entry = pool[tid]
                amount = Decimal(str(entry['fee'])) * 100000000
                if amount != int(amount) or size != entry['size'] or fee != int(amount):
                    raise ValueError()
                evidence = '等待区实值'
            elif rpc:
                try:
                    unspent = rpc('gettxout', tid, 0, False)
                    if unspent and unspent['confirmations'] > 0:
                        state = '已上链'
                    elif rpc('getrawtransaction', tid, 1).get('confirmations', 0) > 0:
                        state = '已上链'
                except Exception:
                    pass
        elif kind not in ('付款（仅买家签字）', '协商分账（仅卖家签字）'):
            raise ValueError()
        check = sdk.fee_check(size, fee, minimum)
        rows.append(dict(txid=tid or UNKNOWN, type=kind or UNKNOWN, network=sdk.network,
                         status=state, evidence=evidence, outputWarning=note, **check))
        seen.add(tid)

    paths = list(public)
    if ledger:
        try:
            ident = read(ledger/'identity')
            if ident['network'] != sdk.network or ident['genesis'] != sdk.genesis:
                raise ValueError()
            for path in sorted((ledger/'orders').iterdir()):
                if not re.fullmatch(r'[a-f0-9]{64}-0\.json', path.name):
                    issues.append('异常账本目录项')
                    continue
                paths.append(path)
        except Exception:
            issues.append('账本身份或目录错误')
    for index, path in enumerate(paths, 1):
        try:
            content = read(path)
            if ledger and path.parent == ledger/'orders':
                stamp = ledger/'guard'/(path.stem+'.head')
                if stamp.is_symlink() or stamp.read_bytes() != sha256(path.read_bytes()).digest():
                    raise ValueError()
            entries = list(documents(content))
            if not entries:
                raise ValueError()
            for packet in entries:
                add(*packet)
        except Exception:
            issues.append('输入 %d 损坏、资料不完整或网络不符' % index)
    if mempool:
        for tid, entry in pool.items():
            if tid in seen:
                continue
            try:
                amount = Decimal(str(entry['fee'])) * 100000000
                tx = dict(bytes=entry['size'], fee=int(amount), txid=tid)
                try:
                    tx['hex'] = rpc('getrawtransaction', tid, 0)
                except Exception:
                    pass
                add(tx, None, '等待区实值')
            except Exception:
                issues.append('等待区条目异常')
    return dict(transactions=rows, incomplete=issues, minimum=minimum if minimum is not None else UNKNOWN)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    network_option(cli)
    cli.add_argument('--ledger', type=Path)
    cli.add_argument('--public', type=Path, action='append', default=[])
    cli.add_argument('--data', type=Path)
    cli.add_argument('--port', type=int)
    cli.add_argument('--mempool', action='store_true')
    args = cli.parse_args()
    check_domain(args.network)
    if (bool(args.data) != bool(args.port) or (args.mempool and not args.data)
            or not (args.ledger or args.public or args.mempool)):
        cli.error('指定账本或公开交易的绝对路径。清点等待区须同时指定本机目录和端口。')
    rpc = loopback(args.data, args.port, sdk.network, sdk.genesis) if args.data else None
    try:
        result = inventory(rpc, args.ledger, args.public, args.mempool)
        print(json.dumps(result, ensure_ascii=False))
        if result['incomplete']:
            raise SystemExit(1)
    finally:
        if rpc:
            rpc.close()


if __name__ == '__main__':
    main()
