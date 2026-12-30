"""Offline integrity and result checks. No sockets, subprocesses or private test state."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EV = HERE / 'evidence'
BINARY = '6d01042f882538bcc97aa8a713d6037c2af1cf51cb8be8d7909651b27db9ca6e'
GB = 1_000_000_000


def check(ok, name):
    if not ok:
        raise ValueError(name)


def rows(name):
    return list(map(json.loads, (EV / (name + '.jsonl')).read_text().splitlines()))


def blocks():
    before = rows('blocks/before-pool')
    probe = next(r for r in before if r['case'] == 'prepared')
    check(probe['count'] == 24 and probe['pool']['usage'] == 25877776 and
          probe['pool']['maxmempool'] == GB and probe['wireBytes'] == 11599152, 'old pool')
    for name, count, txbytes in [('load', 500, 483298), ('joint', 900, 239245),
                                 ('manual', 500, 446750), ('single', 830, 163506)]:
        logs = rows('blocks/' + name)
        r = {entry['case']: entry for entry in logs}
        check(logs[0]['binary'] == BINARY and logs[-1]['stopped'] and logs[-1]['passed'], name)
        runtime = [t for t in logs if t['case'] == 'runtime']
        check([t['node'] for t in runtime] == ['A', 'B'] and
              all(t['receive'] == t['mine'] == GB and not t['pruned'] and not t['maxPoolDisk']
                  and t['maxPool'] == (2400000000 if name == 'load' else GB) for t in runtime), name)
        p, job, target = r['prepared'], r['pack'], r['candidate']
        check(p['count'] == p['checks'] == count and p['inputsPerTx'] == 1 and
              p['txBytes'] == txbytes and p['wireBytes'] == txbytes * count, name)
        normal = name != 'manual'
        check(p['ordinary'] == job['poolJob'] == normal and
              p['pool']['size'] == (count if normal else 0), name)
        if normal:
            check(job['transactions'] == count and job['checkedLimit'] == GB - 1000
                  and job['oldTemplateLimit'] == 128000000, name)
        relay = r['relay']
        check(r['baseline']['BPool']['size'] == 0 and r['baseline']['peers'] == [1, 1]
              and not relay['receiverSubmitted'] and relay['message'] == 'block'
              and relay['messageBytes'] == target['size'] + 24 and relay['propagationObserved'] > 0,
              name + ' propagation')
        check(target['size'] == p['wireBytes'] + 216 and target['height'] == r['baseline']['height'] + 1, name)
        reads = [l for l in logs if l['case'] == 'readback']
        check([t['node'] for t in reads] == ['A', 'B'] and all(t['sameBytes'] and
              (t['hash'], t['height'], t['bytes'], t['sha256']) ==
              (target['hash'], target['height'], target['size'], target['sha256']) for t in reads), name)
        bench = (EV / 'blocks' / (name + '-bench.txt')).read_text()
        check(bench.count('Accepted block hash=' + target['hash']) == 2 and
              bench.count('new best=' + target['hash']) == 2 and
              all(v > 0 and f'{v:.2f}ms' in bench.split('## B')[1]
                  for k, v in r['receiverBench'].items() if k.endswith('Ms')), name + ' bench')
        for node in ('A', 'B'):
            check(r['shutdown']['peakRssBytes'][node] > 0 and
                  r['shutdown'][node]['allocated'] > r['baseline'][node]['allocated'], name)
        if name in ('single', 'manual'):
            check(r['indexRead']['merkleVerified'] and r['indexRead']['count'] == count+1, name)
        print(name, target['height'], target['size'], 'bytes')


def regression():
    results = rows('regression/exit')
    check(len({r['test'] for r in results}) == len(results) == 16 and all(
        r['exit'] == 0 and rows('regression/' + r['test']) for r in results), 'exit')
    for n, cap in enumerate((1024, 8336)):
        policy = rows(f'regression/policy-{n}')
        check(policy[-1]['passed'] and policy[-1]['daemon_sha256'] == BINARY and
              policy[-2]['selected_count'] == 130 and policy[-2]['peer_agrees'], 'policy')
        check(all(r['tx'] == 1000000 and r['stack'] == 100000000 and not r['pruned']
                  for r in policy[:2]), 'unchanged')
        limits = rows(f'regression/limits-{n}')
        check(limits[0]['budget'] == cap and limits[-1]['passed'], 'limits')
        check(rows(f'pool/check-pool-{n}')[-1]['status'] == 'passed', 'pool')
    for row in rows('regression/policy-comparison'):
        check(row['passed'] and row['previous_selected'] == 116 and row['new_selected'] == 130, 'old')
    for mode in ('field', 'fast', 'load'):
        text = (EV / 'pool' / (mode + '-limits.txt')).read_text()
        check('Ran 5 tests' in text and 'OK' in text.splitlines(), mode)
    ops = (EV / 'pool/field-ops.txt').read_text()
    check('Ran 55 tests' in ops and 'OK' in ops.splitlines(), 'field')
    windows = rows('pool/pool-window')
    check(len(windows) == 7 and all(r['mock'] and r['passed'] for r in windows), 'windows')


def inventory():
    paths = set()
    for line in (HERE / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        p = ROOT / name
        check(ROOT in p.resolve().parents and p not in paths and not p.is_symlink(), name)
        check(sha256(p.read_bytes()).hexdigest() == digest, name)
        paths.add(p)
    check({p for p in paths if HERE in p.parents} | {HERE / 'SHA256SUMS'} ==
          {p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}, 'archive')
    for p in paths:
        if p.suffix == '.md':
            for link in re.findall(r'\]\(([^)]+)\)', p.read_text()):
                if not link.startswith('https://'):
                    check((p.parent / link).exists(), link)
    return len(paths)


if __name__ == '__main__':
    blocks()
    regression()
    print(f'离线校验通过，{inventory()} 份文件，四个目标块，两个节点分别读回。')
