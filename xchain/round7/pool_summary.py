"""Read-only verification of already recorded paired block timings."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from .pool_bench import ROOT, FIFTH, require


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def calculate(folder):
    old = ROOT / 'doc/xchain/PR1-第六轮-20261229/evidence/verify6'
    totals = []
    daemons = {}
    for mode, name, n in [(0,'fast',1024), (1,'load',8336)]:
        direct = [r for r in read(old/(name+'.jsonl')) if r['event']=='full-block-time'
                  and r['kind']=='independent' and r['inputs']==n]
        require([r['side'] for r in direct] == ['before','after'], 'round six reference')
        pair = {}
        for side, version in [('fifth','v3'), ('v4','v4')]:
            rows = read(folder/f'{mode}-{side}.jsonl')
            first, *samples, summary = rows
            require(first['event']=='start' and first['repetitions']==len(samples)==5
                    and first['request_batch_size']==1 and first['funding_height']==511
                    and first['value_units']==100000 and first['fee_units']==10000, 'fixture')
            require(all(r['side']==side and r['network']==f'xchain-pq-{name}-{version}'
                        and r['checks']==n and r['daemon']==daemons.setdefault(side,r['daemon'])
                        for r in rows), 'mixed measurements')
            require(len({s['block'] for s in samples})==len({s['txid_set_sha256'] for s in samples})==5,
                    'reused sample')
            for i,s in enumerate(samples):
                require(s['event']=='sample' and s['repetition']==i+1 and s['height']==512+i
                        and s['single_inputs']==s['selected']==s['pooled']==n
                        and s['bytes']==direct[0]['bytes']==direct[1]['bytes']
                        and s['pool_and_template_identical'] and s['confirmed_peer']
                        and s['tx_version']==1 and s['validated_including_coinbase']==n+1,
                        'incomplete or incomparable block')
                connect = re.fullmatch(r'- Connect total: ([0-9.]+)ms', s['native_connect'])
                require(s['connect_samples']==1 and connect
                        and float(connect[1])==s['connect_total_ms']>0, 'native timing')
            values = [s['connect_total_ms'] for s in samples]
            require(summary['event']=='summary' and summary['passed']
                    and summary['connect_total_ms']==values and summary['median_ms']==median(values)
                    and summary['p95_nearest_rank_ms']==max(values), 'inconsistent statistics')
            pair[side] = dict(genesis=first['genesis'], samples_ms=values, median_ms=median(values),
                              p95_nearest_rank_ms=max(values))
        require(pair['fifth']['genesis']!=pair['v4']['genesis'], 'same genesis')
        totals.append(dict(mode=name, checks=n, bytes=direct[0]['bytes'], pooled=pair,
                           direct_one_block_reference_ms={'fifth':direct[0]['connect_total_ms'],
                                                          'sixth':direct[1]['connect_total_ms']}))
    require(len(set(daemons.values()))==2, 'same binary')
    return dict(passed=True, fifth_code=FIFTH, daemons=daemons, metric='Connect total',
                blocks=20, pooled_transactions=10*sum(row['checks'] for row in totals), groups=totals)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    print(json.dumps(calculate(parser.parse_args().folder), indent=2))
