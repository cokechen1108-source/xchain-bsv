"""Recalculate published metrics and cross-check run identities, without starting a node."""
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics as stats

if not __debug__:
    raise SystemExit('Run with assertions enabled')

root = Path(__file__).resolve().parents[2] / 'doc/xchain/PR1-20261228/evidence'


def read(rel):
    return json.loads((root/rel).read_text())


def lines(rel):
    return [json.loads(line) for line in (root/rel).read_text().splitlines()]


files = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
         for p in root.rglob('*') if p.is_file() and p.name != 'SHA256SUMS'}
assert files == {line[66:]: line[:64] for line in (root/'SHA256SUMS').read_text().splitlines()}
headers = lines('chain/headers.jsonl')
cases = {row['case']: row for row in headers}
bits = {row['height']: row['bits'] for row in headers if row['case'] == 'header'}
assert len(bits) == 310 and bits[147] == bits[201] == '201fffff' and bits[148] == '200fffff'
assert cases['stale-target']['node'] == 'bad-diffbits'
assert cases['old-peer']['disconnected'] and cases['daa']['pool_mined'] and cases['complete']['passed']
for case in ('legacy', 'reversed', 'duplicate', 'truncated', 'nonzero-memo', 'zero-unknown'):
    assert 'pq-nonstandard-output' in cases[case]['pool']['message']
assert cases['outputs']['policy_only'] and len(cases['outputs']['signed_spends']) == 2
assert [r['checks'] for r in lines('chain/budget.jsonl')] == [1025, 1024, 1024, 1]
assert lines('chain/pool.jsonl')[-1]['status'] == 'passed'
supply = read('subsidy/issuance.json')
networks = supply['networks']
assert len(networks) == 3
for obj in networks.values():
    assert obj['nominal_total'] == 2099999997690000 == sum(r['total'] for r in obj['epochs'])
    assert obj['from_height_1_ceiling'] == 2099994997690000
    assert obj['blocks_per_period'] * obj['seconds_per_block'] == 126000000
wallet = read('wallet/wallet.json')
assert wallet['profiles'] == 5 and len(wallet['events']) == 17
assert read('wallet/worker.json')['exactRecovery'] and read('wallet/interop.json')['ok']
assert wallet['genesis'] == networks['xchain-pq-v2']['genesis'] == cases['complete']['genesis']
browser = read('r8/browser.json')
events = {r['event']: r for r in browser}
assert events['complete']['passed'] and events['download']['identical']
assert events['rollback']['both_halted'] and events['rollback']['repeated_payments'] == 0
assert events['final']['payment_requests'] == 2
assert {r['step'] for r in browser if r['event'] == 'record-restored'} == {'paid', 'deliver'}
assert read('r8/transfer-qa03.json')['passed']
reorg = read('credit/acceptance.json')
assert reorg['nodes_agree'] and reorg['replay_equal'] and reorg['restored_signatures'] == 2
assert reorg['current']['removed'] == 3 and reorg['current']['added'] == 4
assert reorg['multi']['inputs'] == 2 and reorg['joint']['signers'] == 2
bench = read('credit/ten-k.json')
assert bench['history'] == 10000
assert len({r['sha256'] for seq in bench['trials'].values() for r in seq}) == 1
for kind, trials in bench['trials'].items():
    assert len(trials) == 5
    assert all(r['apply_count'] == (10001 if kind == 'replay' else 1) for r in trials)
    assert stats.median(r['ns'] for r in trials)/1e6 == bench['median_ms'][kind]
data = read('measure/summary.json')
direct = read('direct/summary.json')
assert len({cases['complete']['binary_sha256'], supply['sha256']['daemon'], wallet['binaries']['bitcoind'],
            browser[0]['daemon'], reorg['daemon_sha256'], bench['daemon_sha256'],
            data['node_sha256'], direct['daemon']}) == 1
for label in ('single', 'dual', 'mixed'):
    with (root/'measure'/(label+'.csv')).open() as f:
        samples = [list(map(int, row)) for row in list(csv.reader(f))[1:]]
    values = sorted(v[2]+v[3] for v in samples)
    stage = data[label]
    assert all(v[0] == v[1] and v[2] > 0 and (v[3] > 0) == (v[0] == 2) for v in samples)
    assert len(samples) == stage['inputs'] and sum(v[1] for v in samples) == stage['calls']
    assert stats.median(values) == stage['pure']['median_ns']
    assert values[math.ceil(len(values)*0.95)-1] == stage['pure']['p95_ns']
    assert max(v[6] for v in samples) == stage['process_high_water_bytes']
    assert samples[-1][5] - samples[0][5] == stage['process_cpu_us']
    assert samples[-1][4] - samples[0][4] == stage['profile_span_ns']
    assert stage['process_cpu_us']*100000/stage['profile_span_ns'] == stage['mean_cpu_percent']
assert data['passed'] and len(data['blocks']) == 6 and data['rejected'] == 0
assert all(2*r['joint'] + r['credit'] == r['checks'] == 1024 for r in data['blocks'])
assert sum(r['credit'] for r in data['blocks']) == data['index_records'] == 3072
assert sum(r['joint'] + r['credit'] for r in data['blocks']) == data['attempts'] == 4608
assert data['tx_per_second'] == data['attempts']*1e9/data['elapsed_ns']
assert direct['confirmed_both'] == 3360 and direct['rejections'] == direct['errors'] == 0
print(json.dumps(dict(verified_files=len(files), node=data['node_sha256'], tps=data['tx_per_second'],
                      credit_ms=bench['median_ms'], passed=True)))
