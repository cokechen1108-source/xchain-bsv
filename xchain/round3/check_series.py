"""Offline arithmetic cross-check. Synthetic header fields, no PoW, no node connection."""
import argparse
import json
import os
from pathlib import Path
from struct import pack
import statistics

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('folder', type=Path)
    args = p.parse_args()
    if 'XCHAIN_FIELD_GENESIS' in os.environ or os.environ.get('XCHAIN_BENCH8336','0') != '0':
        raise SystemExit('use a clean offline test environment')
    # This isolated process needs only the light client's closed-network difficulty code.
    os.environ['XCHAIN_FIELD_GENESIS'] = '1'.zfill(64)
    from ..m2.mining.light import BITS, expected_bits
    meta = json.loads((args.folder/'summary.json').read_text())
    lines = (args.folder/'series.txt').read_text().splitlines()
    if not meta['unsealed_template_matches'] or int(meta['bits'],16) != BITS:
        raise ValueError('template or network')
    samples = {}
    for line in lines[2:]:
        _, multiple, h, bits, spacing, seconds, clock, drift, stamp = line.split()
        h, bits, stamp = int(h), int(bits,16), int(stamp)
        history, intervals = samples.setdefault(multiple,([bytes(68)+pack('<III',1798502400,BITS,0)],[]))
        if (len(history)!=h or expected_bits(history)!=bits or
                int(spacing)!=stamp-int.from_bytes(history[-1][68:72],'little') or
                not 0 < float(seconds) or not 0 <= int(drift) <= 7200):
            raise ValueError((multiple,h))
        history.append(bytes(68)+pack('<III',stamp,bits,0))
        intervals.append(int(spacing))
    if set(samples) != {'0.5','1','2','10'}:
        raise ValueError('missing hashrate')
    for k,(_,values) in samples.items():
        result = meta['scenarios'][k]
        stable = max([147]+[i for i,t in enumerate(values,1) if i>147 and not 96<=t<=144])+1
        if (len(values)!=result['blocks'] or len(values)!=1200 or
                statistics.mean(values[:147])!=result['initial_mean_s'] or
                statistics.mean(values[-144:])!=result['final_144_mean_s'] or
                stable!=result['stable_from_height'] or stable>len(values)-143):
            raise ValueError('bad simulation summary')
    print(json.dumps(dict(cases=len(samples),matched_bits=sum(len(v[1]) for v in samples.values()),
                          proof_of_work=False, source='synthetic node timestamp series')))
