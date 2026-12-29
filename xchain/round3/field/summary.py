"""Offline reconciliation of two node recordings, pool shares and local confirmations."""
import argparse
from collections import Counter
import csv
import json
import math
import os
from pathlib import Path

from .common import check, exclusive, guard, light, save


def events(path):
    with path.open() as src:
        return [json.loads(s) for s in src]


def largest_gap(rows, kind):
    times = [e['mono_ns'] for e in rows if e['kind'] == kind]
    if not times:
        return None
    times = [rows[0]['mono_ns'], *times, rows[-1]['mono_ns']]
    return max(b-a for a, b in zip(times, times[1:])) / 1e9


def accepted_window(pool, first, last):
    """Align A's observation window to its local pool, then use elapsed time only."""
    if not first or not last or last[1] <= first[1]:
        return None, None, None
    start = pool[0]['mono_ns'] + first[0] - pool[0]['unix_ns']
    stop = start + last[1] - first[1]
    before = (start - pool[0]['mono_ns'])/1e9
    after = (pool[-1]['mono_ns'] - stop)/1e9
    if before < 0 or after < 0:
        return None, before, after  # recording does not cover the requested window
    times = [row['mono_ns'] for row in pool if row['kind'] == 'share' and
             row['status'] == 'accepted' and start <= row['mono_ns'] <= stop]
    times = [start, *times, stop]
    return max(y-x for x,y in zip(times, times[1:]))/1e9, before, after


def branch(headers, tip):
    blocks = []
    while tip != light.GENESIS:
        check(tip in headers and len(blocks) < len(headers), '主链记录有缺口或环路')
        item = headers[tip]
        blocks.append(item)
        tip = item['parent']
    blocks.reverse()
    check(all(block['height'] == n for n, block in enumerate(blocks, 1)), '主链高度不连续')
    return blocks


def same_payment(proofs, main):
    if len(proofs) != 2:
        return False
    a, b = proofs
    fields = ('genesis', 'txid', 'reward_height', 'reward', 'block', 'height', 'fee', 'amount',
              'payer', 'recipient')
    return (a['role'] == 'A' and b['role'] == 'B' and a['genesis'] == light.GENESIS and
            a.get('checked_address') == a.get('payer') and b.get('checked_address') == b.get('recipient')
            and a.get('payer') != a.get('recipient') and
            all(a[k] == b[k] for k in fields) and min(a['confirmations'], b['confirmations']) >= 1
            and a['reward_height'] >= 5 and a['height']-a['reward_height'] >= 100
            and a['height'] <= len(main) and main[a['height']-1]['hash'] == a['block']
            and main[a['reward_height']-1]['hash'] == a['reward'])


def summarize(a, b, pool, proofs=(), offset_ms=None, clock_bound_ms=None):
    check((offset_ms is None and clock_bound_ms is None) or
          (offset_ms is not None and math.isfinite(offset_ms) and clock_bound_ms is not None
           and math.isfinite(clock_bound_ms) and clock_bound_ms >= 0), '请同时提供时差和非负误差界')
    headers, arrivals, tips, resources, gaps = {}, {}, {}, [], {}
    for role, log in [('A', a), ('B', b), ('pool', pool)]:
        check(log and log[0]['kind'] == 'start' and log[0]['role'] == role and
              log[0]['genesis'] == light.GENESIS and log[0]['network'] == light.CHAIN,
              '日志角色、网络或创世块不符')
        check(log[-1]['kind'] == 'end' and all(x['mono_ns'] <= y['mono_ns']
              for x, y in zip(log, log[1:])) and
              all(e['kind'] not in ('start', 'end') for e in log[1:-1]), '采集未正常结束或日志拼接')
        gaps[role] = largest_gap(log, 'pulse' if role == 'pool' else 'sample')
        if role == 'pool':
            continue
        check(log[-2]['kind'] == 'finish', '缺少结束链尖')
        tips[role] = log[-2]['tip']
        seen = set()
        for row in log:
            if row['kind'] == 'sample':
                resources.append(dict(role=role, **{k:row[k] for k in
                                      ('unix_ns', 'cpu_pct', 'rss_kib', 'peers')}))
            if row['kind'] != 'block':
                continue
            h = row['hash']
            prior = headers.setdefault(h, row)
            check(all(prior[k] == row[k] for k in ('height','parent','stamp','bits','difficulty')),
                  '两机同哈希区块头信息不一致')
            if h not in seen and row['status'] == 'active' and row['observed_ns'] is not None:
                arrivals.setdefault((role, h), (row['observed_ns'], row['observed_mono_ns']))
            seen.add(h)

    agrees = tips['A'] == tips['B']
    main = branch(headers, tips['A'])
    branch(headers, tips['B'])
    canonical = {block['hash'] for block in main}
    orphaned = len(headers) - len(main) if agrees else None
    table, intervals, previous, corrected = [], [], None, []
    for block in sorted(headers.values(), key=lambda v:(v['height'], v['hash'])):
        h = block['hash']
        aw, am = arrivals.get(('A', h), (None, None))
        bw, _ = arrivals.get(('B', h), (None, None))
        difference = (bw-aw)/1e6 if h in canonical and aw is not None and bw is not None else None
        delta = difference-offset_ms if difference is not None and offset_ms is not None else None
        interval = change = None
        if h in canonical:
            if previous is not None:
                prev, prev_time = previous
                if am is not None and prev_time is not None:
                    interval = (am-prev_time)/1e9
                    intervals.append(interval)
                change = 100*(block['difficulty']/prev['difficulty']-1)
            previous = block, am
            if delta is not None:
                corrected.append(delta)
        table.append(dict(height=block['height'], hash=h, active_A=int(h in canonical),
                          header_unix_s=block['stamp'], bits=block['bits'],
                          difficulty=block['difficulty'], change_pct=change, interval_s=interval,
                          observed_A_ns=aw, observed_B_ns=bw, raw_B_minus_A_ms=difference,
                          corrected_B_minus_A_ms=delta))
    shares = [s for s in pool if s['kind'] == 'share']
    counts = Counter(s['status'] for s in shares)
    check(set(counts) <= {'accepted','stale','rejected'}, '未知份额状态')
    mined = {s['block'] for s in shares if s['status'] == 'accepted' and s.get('block')}
    mean = sum(intervals)/len(intervals) if intervals else None
    timed = len(main) >= 2 and len(intervals) == len(main)-1 and min(intervals) > 0
    covered = timed and all(('B', h) in arrivals for h in canonical)
    elapsed = sum(intervals) if timed else None
    confirmed = agrees and same_payment(proofs, main)
    first = arrivals.get(('A', main[0]['hash'])) if main else None
    last = arrivals.get(('A', main[-1]['hash'])) if main else None
    gap, startup, shutdown = accepted_window(pool, first, last)
    peers_ok = all(v['peers'] >= 1 for v in resources) and all(
        p['peers'] >= 1 for p in pool if p['kind'] == 'pulse')
    quality = (covered and peers_ok and all(g is not None and g <= 15 for g in gaps.values())
               and gap is not None and gap <= 180 and canonical <= mined)
    result = dict(genesis=light.GENESIS, tips=tips, tips_equal=agrees, blocks_A=len(main),
                  observed_valid=len(headers), orphan_count=orphaned,
                  orphan_rate=orphaned/len(headers) if agrees and headers else None,
                  first_to_last_block_s=elapsed, mean_interval_s=mean,
                  interval_count=len(intervals), interval_ok=mean is not None and 96 <= mean <= 144,
                  at_least_24h=elapsed is not None and elapsed >= 86400,
                  adjusted_gap_count=len(corrected), clock_offset_B_minus_A_ms=offset_ms,
                  clock_error_bound_ms=clock_bound_ms, max_heartbeat_gaps_s=gaps,
                  max_submit_gap_s=gap, pool_start_to_first_block_s=startup,
                  last_block_to_pool_stop_s=shutdown, peers_present=peers_ok, coverage_complete=quality,
                  missing_pool_blocks=len(canonical-mined),
                  share_difficulty=pool[0]['share_difficulty'],
                  shares={k:counts[k] for k in ('accepted','stale','rejected')},
                  confirmed_reward_spend=confirmed)
    result['ready_for_review'] = all(result[k] for k in
        ('tips_equal','at_least_24h','interval_ok','confirmed_reward_spend','coverage_complete'))
    return result, table, resources


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('a', 'b', 'pool', 'out'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--proof-a', type=Path)
    parser.add_argument('--proof-b', type=Path)
    parser.add_argument('--offset-ms', type=float)
    parser.add_argument('--clock-bound-ms', type=float)
    args = parser.parse_args()
    guard()
    proofs = [json.loads(p.read_text()) for p in (args.proof_a, args.proof_b) if p]
    result, blocks, resources = summarize(events(args.a), events(args.b), events(args.pool),
                                          proofs, args.offset_ms, args.clock_bound_ms)
    args.out.mkdir(mode=0o700)
    for filename, rows in [('blocks.csv', blocks), ('resources.csv', resources)]:
        with exclusive(args.out/filename) as dst:
            if rows:
                writer = csv.DictWriter(dst, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    save(args.out/'summary.json', result)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
