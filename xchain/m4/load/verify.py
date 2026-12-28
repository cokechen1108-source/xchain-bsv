"""Recompute the public summary directly from the retained sample streams."""
from hashlib import sha256
import argparse
import json
from math import ceil
from pathlib import Path


def metrics(values):
    ordered = sorted(values)
    n = len(ordered)
    return dict(n=n, minimum=min(ordered), maximum=max(ordered),
                p50=ordered[ceil(n*0.5)-1], p95=ordered[ceil(n*0.95)-1],
                mean=round(sum(ordered)/n, 3))


def verify(folder):
    def read(name):
        return [json.loads(row) for row in (folder/name).read_text().splitlines()]
    txs = read('transactions.jsonl')
    blocks = read('blocks.jsonl')
    rss = read('rss.jsonl')
    summary = json.loads((folder/'summary.json').read_text())
    phases = summary['phases']
    assert [p['target'] for p in phases] == [10,25,45]
    assert summary['confirmation_nodes'] == 2 and summary['restart_checked_on_both']
    assert summary['errors'] == summary['rejections'] == 0
    assert summary['confirmed_both'] == len(txs) == sum(b['txs'] for b in blocks)
    assert len(txs) == sum(p['successful'] for p in phases)
    assert len(blocks) == len(set(b['hash'] for b in blocks))
    assert summary['final_height'] == summary['warmup_blocks'] + len(blocks)
    assert blocks[-1]['hash'] == summary['final_tip']
    assert [b['height'] for b in blocks] == list(range(summary['warmup_blocks']+1,summary['final_height']+1))
    assert all(t['bytes']==3885 and t['verify_ns']>0 and t['admission_ns']>0 for t in txs)
    assert all(b['block_bytes'] > b['tx_bytes']==b['txs']*3885 and
               b['free_before']>=20_000_000_000 and b['dual_confirm_ns']>=b['submit_block_ns']>0
               for b in blocks)
    assert all(a['end_ns'] < b['end_ns'] for a,b in zip(blocks,blocks[1:]))
    assert all(a['unix_ns'] < b['unix_ns'] for a,b in zip(rss,rss[1:]))
    assert len(rss)==summary['rss_samples']
    for stage in phases:
        rate = stage['target']
        transactions = [t for t in txs if t['target']==rate]
        batches = [b for b in blocks if b['target']==rate]
        memory = [r for r in rss if stage['unix_start_ns']<=r['unix_ns']<=stage['unix_end_ns']]
        assert stage['seconds'] == (stage['end_ns']-stage['start_ns'])/1e9
        assert stage['seconds'] >= 40
        assert abs((stage['unix_end_ns']-stage['unix_start_ns'])/1e9-stage['seconds'])<0.5
        assert len(transactions)==stage['successful']==stage['confirmed_both']
        assert [t['seq'] for t in transactions]==list(range(len(transactions)))
        assert len(batches)==stage['blocks'] and sum(b['txs'] for b in batches)==len(transactions)
        assert all(b['txs']==rate and stage['start_ns']<b['end_ns']<=stage['end_ns'] for b in batches)
        assert round(len(transactions)/stage['seconds'],4)==stage['actual_tps']
        assert len(memory)>=40
        for side in ['a','b']:
            assert metrics([r[side] for r in memory])==stage['rss_bytes'][side]
        for col in ['verify_ns','admission_ns']:
            assert metrics([t[col] for t in transactions])==stage[col]
        for col in ['block_bytes','submit_block_ns','dual_confirm_ns']:
            assert metrics([b[col] for b in batches])==stage[col]
    total = (phases[-1]['end_ns'] - phases[0]['start_ns'])/1e9
    assert total == summary['load_seconds'] and total >= 120
    assert summary['confirmed_tps'] == round(len(txs)/total,4)
    return dict(passed=True,seconds=total,tps=summary['confirmed_tps'],confirmed=len(txs),
                transfers_bytes=sum(t['bytes'] for t in txs),
                blocks_bytes=sum(b['block_bytes'] for b in blocks),
                sdk_verify_ns=metrics([t['verify_ns'] for t in txs]),
                submission_ns=metrics([t['admission_ns'] for t in txs]),
                block_bytes=metrics([b['block_bytes'] for b in blocks]),
                block_rpc_ns=metrics([b['submit_block_ns'] for b in blocks]),
                peer_readback_ns=metrics([b['dual_confirm_ns'] for b in blocks]),
                rss_bytes={k: metrics([r[k] for r in rss]) for k in ('a','b')},
                streams={f:sha256((folder/f).read_bytes()).hexdigest()
                         for f in ('summary.json','transactions.jsonl','blocks.jsonl','rss.jsonl')})


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Keep Python assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    print(json.dumps(verify(parser.parse_args().folder),sort_keys=True,indent=2))
