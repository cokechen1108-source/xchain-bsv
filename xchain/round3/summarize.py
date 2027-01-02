"""Recheck the native node measurements and retain only in-window ps samples."""
import argparse
import json
import math
from pathlib import Path
from statistics import median


def require(ok, description):
    if not ok:
        raise ValueError(description)


def distribution(values):
    seq = sorted(values)
    require(all(math.isfinite(v) and v >= 0 for v in seq), 'invalid sample')
    return dict(p50=median(seq), p95=seq[math.ceil(.95*len(seq))-1])


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def write(dest, rows):
    with dest.open('x') as f:
        for r in rows:
            print(json.dumps(r), file=f)


def summarize(lab, out, *, network_version='v4'):
    samples = read(lab/'samples.jsonl')
    data, kept, hashes = [], [], set()
    out.mkdir(exist_ok=True, parents=True)
    for name, cap in [('fast',1024), ('load',8336)]:
        chain = f'xchain-pq-{name}-{network_version}'
        path = lab/(chain+'.jsonl')
        log = read(path)
        head, limit, *blocks, last = log
        hashes.add(head['daemon'])
        n = head['blocks']
        require(head['network']==chain and head['limit']==cap and len(blocks)==3*n and n>0, chain)
        require(limit['checks']==cap+1 and limit['rejected']=='pq-block-budget','overflow')
        require(last['agree'] and last['tip']==blocks[-1]['tip'] and
                last['height']==blocks[-1]['height'], 'tip')
        require([b['height'] for b in blocks]==list(range(head['height']+1,last['height']+1))
                and len({b['tip'] for b in blocks})==3*n,'heights')
        for kind, counts in [('single',(cap,0,0)), ('dual',(0,cap//2,0)), ('mix',(cap//4,)*3)]:
            group = [b for b in blocks if b['kind']==kind]
            require(len(group)==n,kind)
            selected = []
            for b in group:
                require(tuple(b['counts'][k] for k in ('single','dual','credit'))==counts and
                        sum(counts)==b['txs']==b['admitted']+b['rejected'] and
                        counts[0]+2*counts[1]+counts[2]==b['checks']==cap, 'counts')
                require(all(b[k]['matched']==1 for k in ('origin','replica')), 'ambiguous timing')
                window = [s for s in samples if s['chain']==chain and
                          b['start_ns'] <= s['ns'] <= b['end_ns']]
                require(window, (chain,b['height'],'missing ps'))
                selected.extend(window)
            kept.extend(selected)
            size = [b['bytes'] for b in group]
            record = dict(network=chain,kind=kind,blocks=n,checks=cap,txs=sum(counts),
                          bytes_min=min(size), bytes_max=max(size), tps=sum(counts)/120,
                          rejected=sum(b['rejected'] for b in group), submitted=n*sum(counts),
                          samples=len(selected))
            record['rejected_pct'] = 100*record['rejected']/record['submitted']
            for field in ('sync_ms','submit_ms','end_to_end_ms','admission_ms'):
                record[field] = distribution(b[field] for b in group)
            for key, side in [('origin','a'),('replica','b')]:
                record[key] = dict(cpu_pct=max(s[side][1] for s in selected),
                                   rss_mib=max(s[side][0] for s in selected)/2**20)
                for field in ('connect_ms','validate_ms'):
                    record[key][field] = distribution(b[key][field] for b in group)
            data.append(record)
        write(out/path.name,log)
    require(len(hashes)==1 and len({r['ns'] for r in kept})==len(kept),'build or time overlap')
    write(out/'samples.jsonl',sorted(kept,key=lambda s:s['ns']))
    result = dict(daemon=hashes.pop(), rows=data, blocks=sum(g['blocks'] for g in data),
                  submitted=sum(g['submitted'] for g in data), samples=len(kept))
    with (out/'summary.json').open('x') as f:
        print(json.dumps(result,indent=2),file=f)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lab',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    print({k:v for k,v in summarize(args.lab,args.out).items() if k!='rows'})
