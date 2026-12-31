"""A receipt is a confirmed transaction, independent of any later spend of its output."""
from decimal import Decimal

from xchain.m2 import sdk
from .ledger import require

# Bound the work per poll, not the age of a transaction we can recover.
SCAN_LIMIT = 128


class Conflict(ValueError):
    """Contradictory evidence on a stable chain. A transient RPC failure is not evidence."""


def _check(condition):
    if not condition:
        raise Conflict()


def _ids(rpc, height, block):
    item = rpc('getblock', block, 1)
    _check(item['hash'] == block and item['height'] == height)
    return item['tx']


def _unspent(rpc, txid, packet, tip, block):
    index = 1 if packet['plan'].get('kind') == 'proportional' else 0
    coin = rpc('gettxout', txid, index, False)
    if coin is None:
        return None
    out = packet['plan']['outputs'][index]
    require(coin['bestblock'] == block, '链头变化，请重新核账')
    _check(0 < coin['confirmations'] <= tip and not coin['coinbase']
           and coin['scriptPubKey']['hex'] == sdk.lock_hex(out['address'])
           and Decimal(str(coin['value'])) * 100_000_000 == out['value'])
    return tip + 1 - coin['confirmations']


def _scan(rpc, row, first, tip, wanted):
    """Recover a missed first observation, including refunds without any seller claim."""
    cursor = row.get('scan')
    if cursor and first <= cursor['height'] <= tip and (
            rpc('getblockhash', cursor['height']) == cursor['block']):
        first = cursor['height'] + 1
    for height in range(first, min(tip + 1, first + SCAN_LIMIT)):
        block = rpc('getblockhash', height)
        found = wanted.intersection(_ids(rpc, height, block))
        _check(len(found) <= 1)
        if found:
            return dict(txid=found.pop(), height=height, block=block)
        row['scan'] = dict(height=height, block=block)
    return None


def observe(rpc, row, tip, block):
    """Called only after the source is absent from the confirmed UTXO set."""
    p = row['progress']
    known = p.get('settlement')
    claim_result = 'SPLIT' if row.get('split') else 'PAID'
    packets = {row[key]['transaction']['txid']: (state, row[key])
               for key, state in [('refund', 'REFUNDED'), ('claim', claim_result)] if row[key]}
    first = row['refund']['plan']['locktime'] + 1
    if row['claim']:
        first = row['anchor']['height']
    live = {}
    for txid, (_, packet) in packets.items():
        height = _unspent(rpc, txid, packet, tip, block)
        if height is not None:
            live[txid] = height
    _check(len(live) <= 1)
    if known:
        _check(known['txid'] in packets and first <= known['height'] <= tip
               and rpc('getblockhash', known['height']) == known['block']
               and (not live or live == {known['txid']: known['height']}))
        stamp = known
    elif live:
        txid, height = next(iter(live.items()))
        stamp = dict(txid=txid, height=height, block=rpc('getblockhash', height))
    else:
        stamp = _scan(rpc, row, first, tip, set(packets))
    if stamp is None:
        state = 'SPENT_UNKNOWN' if row['anchor'] else 'WAIT_LOCK'
        p.update(state=state, paused=True)
        return

    txid, height = stamp['txid'], stamp['height']
    outcome, packet = packets[txid]
    _check(height >= first and (outcome != 'REFUNDED' or height > packet['plan']['locktime']))
    if not known:
        if p['state'] in ('PAID', 'SPLIT', 'REFUNDED'):
            _check(p['state'] == outcome)
        # Bind the first observation to the signed bytes and to the actual active block.
        _check(packet['plan']['source'] == row['refund']['plan']['source']
               and sdk.verify_transaction(packet['plan'], packet['shares'], packet['transaction'])
               and txid in _ids(rpc, height, stamp['block']))
    row.pop('scan', None)
    p.update(state=outcome, settlement=stamp, spentAgain=not live, paused=True)
