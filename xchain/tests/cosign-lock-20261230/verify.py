"""Read-only cross-check for the manual isolated observations, no node or keys required."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

NETWORK = 'xchain-pq-fast-v4'
GENESIS = '071a2aca7be97cc7ac37533d3640a72d4acd9362d34a45cf5ce9a362d04b0908'


def verify(root):
    def read(name):
        return [json.loads(line) for line in (root/name).read_text().splitlines()]

    wallet = read('wallet.jsonl')
    rows = read('nodes.jsonl')

    def events(k):
        return [r for r in rows if r['event'] == k]

    assert [r['event'] for r in wallet] == [
        'startup', 'funding', 'first', 'next', 'after-relock', 'complete']
    for r in [wallet[0], *events('identity')]:
        assert (r['network'], r['genesis'], r['peers']) == (NETWORK, GENESIS, 0)
        assert r.get('daemon', r.get('sha256')) == wallet[0]['daemon']
    assert {r['node'] for r in events('identity')} == {'A', 'B'}
    assert wallet[1]['tip'] == wallet[1]['H']+5 and wallet[1]['confirmations'] == 6
    assert wallet[2]['verified_half'] and not wallet[2]['complete'] and wallet[2]['approval_popup']
    for r in wallet[3:5]:
        assert not r['ok'] and r['error'] == 'ALREADY_SIGNED' and r['popup_count'] == 0
        assert r['still_confirmed'] == 6 and not r['normal'] and not r['nonfinal']
    assert wallet[-1]['stopped'] and rows[-1]['stopped']
    setup, = events('setup')
    funding, = events('funding')
    ready, = events('ready')
    h = setup['H']
    assert h == funding['H'] and ready['height'] == h+5 and ready['both_verified']
    assert setup['value'] == 10_000_000 and setup['domain_verified']
    sources = funding['sources']
    assert len(sources) == len({r['txid'] for r in sources.values()}) == 11
    assert len({r['reward'] for r in sources.values()}) == 11
    for r in sources.values():
        assert r['confirmations'] == h-r['coinbase_height'] >= 500
        assert r['value'] == setup['value'] and r['fee']+r['change']+r['value'] == 1_000_000_000
    signed = {r['name']: r for r in events('signed')}
    assert len(events('signed')) == len({s['txid'] for s in signed.values()}) == 22
    for key, r in signed.items():
        case, kind = key.split('/')
        assert r['source'] == sources[case]['txid'] and r['vout'] == 0
        assert (r['version'], r['signatures'], r['tip']) == (1, 2, h+5)
        refund = kind in ('refund', 'higher-fee')
        assert r['locktime'] == (h+36+(case == 'late') if refund else 0)
        wait = (refund and case != 'default') or kind == 'same-seq'
        assert r['sequence'] == ('0xfffffffe' if wait else '0xffffffff')
        assert r['seller'] == (0 if refund else 2_000_000 if kind == 'part' else 6_000_000)
        assert r['fee'] == (20_000 if kind == 'higher-fee' else 10_000)
        assert r['fee']+r['buyer']+r['seller'] == setup['value']

    sends = events('send')
    assert len(sends) == 24
    def observed(target, key, node='A', *, error=None, normal=None, waiting=None):
        r, = [s for s in sends if (s['target'], s['name'], s['node']) == (h+target, key, node)]
        assert r['before']['height'] == r['after']['height'] == h+target-1
        assert r['before']['tip'] == r['after']['tip']
        if error:
            assert r['rpc']['error']['code'] == error and r['rpc']['result'] is None
        else:
            assert r['rpc']['result'] == signed[key]['txid'] and r['rpc']['error'] is None
        related = {s['txid'] for s in signed.values() if s['source'] == signed[key]['source']}
        for pool, value in [('normal', normal), ('nonfinal', waiting)]:
            expected = {signed[value]['txid']} if value else set()
            assert set(r['after'][pool]) & related == expected, (target, key, pool)
        return r

    observed(36, 'gate/refund', waiting='gate/refund')
    observed(36, 'default/refund', normal='default/refund')
    observed(36, 'early/refund', waiting='early/refund')
    observed(36, 'early/higher-fee', error=-26, waiting='early/refund')
    observed(36, 'early/same-seq', error=-26, waiting='early/refund')
    observed(36, 'early/pay', normal='early/pay')
    observed(36, 'pending/refund', waiting='pending/refund')
    observed(37, 'gate/refund', error=-27, waiting='gate/refund')
    observed(37, 'fresh/refund', normal='fresh/refund')
    observed(37, 'pending/pay', normal='pending/pay')
    observed(37, 'late/refund', waiting='late/refund')
    observed(38, 'late/refund', error=-27, waiting='late/refund')
    for case, first, second in [('pay-first','pay','refund'), ('refund-first','refund','pay'),
                                ('stale','part','pay')]:
        winner, loser = case+'/'+first, case+'/'+second
        observed(37, winner, normal=winner)
        observed(37, loser, normal=winner, error=-26)
        observed(38, loser, error=-25)
    observed(37, 'two/pay', normal='two/pay')
    observed(37, 'two/refund', 'B', normal='two/refund')
    observed(38, 'two/pay', error=-25)
    assert [r['target']-h for r in events('candidate')] == [36, 37, 37, 38, 38]
    for i, row in enumerate(events('candidate')):
        assert not row['became_tip'] and row['before']['tip'] == row['after']['tip']
        expected = 'bad-txns-nonfinal' if i < 2 else 'bad-txns-inputs-missingorspent'
        assert row['rpc']['result'] == expected and row['rpc']['error'] is None
    winners = {36: {'default/refund', 'early/pay'},
               37: {'gate/refund','fresh/refund','pending/pay','pay-first/pay',
                    'refund-first/refund','both/pay','two/refund','stale/part'},
               38: {'late/refund'}}
    totals = []
    for node in ('A','B'):
        blocks = [b for b in events('block') if b['node'] == node]
        assert [b['target'] for b in blocks] == [h+36,h+37,h+38]
        for block in blocks:
            assert block['became_tip'] and block['block'] == block['after']['tip']
            assert block['rpc'] == {'result':None, 'error':None}
            assert set(block['names']) == winners[block['target']-h]
        got = [r for r in events('settled') if r['node'] == node]
        assert Counter(r['source'] for r in got) == Counter(s['txid'] for s in sources.values())
        for r in got:
            block, = [b for b in blocks if b['target'] == r['height']]
            assert r['block'] == block['block'] and r['name'] in block['names']
            assert r['source_spent'] and r['exact_bytes'] and r['verified_output_scripts']
            for k in ('txid', 'source', 'seller', 'buyer', 'fee'):
                assert r[k] == signed[r['name']][k]
        totals.append({k:sum(r[k] for r in got) for k in ('seller','buyer','fee')})
    assert totals[0] == totals[1] and sum(totals[0].values()) == len(sources)*setup['value']
    final = {r['node']: r for r in events('final')}
    assert final['A']['state']['tip'] == final['B']['state']['tip']
    for f in final.values():
        assert not f['unspent_locks'] and not f['peers'] and not f['state']['normal']
    residual = sorted(k for k,r in signed.items() if r['txid'] in final['A']['state']['nonfinal'])
    return dict(lock_height=h, cases=len(sources), distinct_signed_orders=len(signed),
                send_calls=len(sends), rejected_candidates=len(events('candidate')),
                receipts_checked=len(events('settled')), settlement_units_once=totals[0],
                same_tip=final['A']['state']['tip'], nonfinal_listed_on_A=residual,
                wallet_second_request=wallet[3]['error'], node_log_sha256=sha256(
                    (root/'nodes.jsonl').read_bytes()).hexdigest(), passed=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions are required')
    cli = argparse.ArgumentParser()
    cli.add_argument('evidence', type=Path)
    print(json.dumps(verify(cli.parse_args().evidence), indent=2))
