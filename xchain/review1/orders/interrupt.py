"""Read-only refund investigation, or close an interrupted request with confirmed spending evidence."""
from copy import deepcopy
from hashlib import sha256

from xchain.m2 import sdk
from .ledger import encoded, require
from .window import require_pause


def audit(seller, request, *, spent=None, height=None):
    request, spent = deepcopy((request, spent))
    require(set(request) - {'pause'} == {'lockPlan', 'refundPlan', 'buyerRefundShare'},
            '只接受原买家开单请求')
    lock, plan, share = (request[k] for k in ('lockPlan', 'refundPlan', 'buyerRefundShare'))
    source, parent = plan['source'], lock['source']
    pause = require_pause(request.get('pause', 30))
    sdk.quote(lock)
    sdk.quote(plan)
    require(plan['kind'] == 'refund' and 'kind' not in lock and lock['rate'] == plan['rate']
            and source['address'] == sdk.joint_address(plan['buyer'], seller.owner)
            and parent['address'] == plan['buyer']
            and lock['outputs'][0] == dict(value=source['value'], address=source['address'])
            and sdk.verify_share(plan, share) and sdk.public_address(share['publicKey']) == plan['buyer'],
            '原始请求、退款或买家签字不符')
    store = seller.store
    with store.writer():
        data, head, seal = store._paths(source)
        require(head.exists() and not seal.exists(), '未找到原中断记录或已经开始结账')
        if data.exists():
            row = store.read(source)
            require(row['owner'] == seller.owner and row['lock'] == lock and row['pause'] == pause
                    and row['refund']['plan'] == plan and row['refund']['shares'][0] == share,
                    '与已保存的原请求不符')
            if row['phase'] != 'PREPARING':
                return seller._view(row)
        else:
            marker = sha256(encoded(['pending-refund', lock, plan, share, pause])).digest()
            require(head.read_bytes() == marker, '旧中断标记不能核准此请求')
            row = dict(owner=seller.owner, lock=lock, pause=pause, best=None, anchor=None, claim=None,
                       workflow=2, legacyMarker=marker.hex(), refund=dict(plan=plan, shares=[share],
                                                                        transaction=None))
        tip, block = seller._tip()
        prior = seller.rpc('gettxout', parent['txid'], parent['vout'], False)
        available = seller.rpc('gettxout', parent['txid'], parent['vout'], True)
        appeared = seller.rpc('gettxout', source['txid'], source['vout'], True)
        if spent is None:
            require(seller.rpc('getbestblockhash') == block, '链头已变，请重新核账')
            can_resume = bool(available and prior and not appeared and not row.get('legacyMarker'))
            return dict(state='CHECK_REQUIRED', paused=True, originalSourceLive=bool(prior),
                        lockSeen=bool(appeared), notice=(
                            '可重新提交原请求，签字前仍须核对时间、资金和本机记录。' if can_resume
                            else '暂停并查找原设备的完整退款单。没有原单请提供其他已确认花费的证明，禁止重签。'))
        # The caller supplies a previously confirmed alternate transaction, not a
        # new signing request. Verify every byte and prove membership in the active block.
        require(prior is None and appeared is None and type(height) is int and 0 < height <= tip
                and spent['plan']['source'] == parent
                and sdk.verify_transaction(spent['plan'], spent['shares'], spent['transaction'])
                and spent['transaction']['txid'] != source['txid'], '缺少有效的另一笔确认花费')
        txid = spent['transaction']['txid']
        active = seller.rpc('getblockhash', height)
        record = seller.rpc('getblock', active, 1)
        require(record['hash'] == active and record['height'] == height and txid in record['tx']
                and seller.rpc('getbestblockhash') == block, '另一笔花费没有在当前有效链确认')
        row.update(phase='ABANDONED', progress=dict(state='SOURCE_SPENT', paused=True, tip=tip,
                   notice='已查到原始资金由另一笔交易确认花费。结束本次开单，禁止重签。',
                   conflict=dict(txid=txid, height=height, block=active)))
        store.prepare_write(source, row)
        return seller._view(row)
