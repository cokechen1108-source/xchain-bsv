"""Offline checks for the archived results. Run from the repository root."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EV = HERE / 'evidence'
DAEMON = '6d01042f882538bcc97aa8a713d6037c2af1cf51cb8be8d7909651b27db9ca6e'


def check(condition, label):
    if not condition:
        raise ValueError(label)


def rows(name):
    return [json.loads(line) for line in (EV / (name+'.jsonl')).read_text().splitlines()]


def inventory(manifest):
    found = set()
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ', 1)
        p = ROOT/name
        check(ROOT in p.resolve().parents and p not in found and not p.is_symlink(), name)
        check(sha256(p.read_bytes()).hexdigest() == digest, name)
        if p.suffix == '.md':
            for link in re.findall(r'\]\(([^)]+)\)', p.read_text()):
                if not link.startswith('https://'):
                    check((p.parent/link).is_file(), link)
        found.add(p)
    return found


def routes():
    for name, counts in [('routes', [5, 1]), ('sessions', [3]), ('regression/field-ops', [55]),
                         ('regression/channel', [1])] + [('regression/'+mode+'-limits', [5])
                                                        for mode in ('field', 'fast', 'load')]:
        text = (EV/(name+'.txt')).read_text()
        check([int(n) for n in re.findall(r'Ran (\d+) tests? in ', text)] == counts
              and text.splitlines().count('OK') == len(counts), name)
    stages = ['template', 'proposal', 'submit']
    events = rows('sessions')
    check(sorted(r['stage'] for r in events) == sorted(stages), 'timeout cases')
    for r in events:
        stage = r['stage']
        check(r['mocked'] and r['passed'] and r['stage'] == r['journal_stage']
              and r['journal_safe'] and r['eof'] and r['next_session_template']
              and r['timeout_seconds'] == 120 and r['test_seconds'] == 0.25
              and r['first_session'] == stages[:stages.index(stage)+1]
              and r['submit_calls'] == int(stage == 'submit'), stage)
    repeats = rows('repeats')
    digest = sha256((EV/'sessions.jsonl').read_bytes()).hexdigest()
    check([r['attempt'] for r in repeats] == [1, 2, 3] and
          all(r['passed'] == 3 and r['sha256'] == digest for r in repeats), 'repeats')


def large():
    records = rows('load')
    data = {r['case']: r for r in records}
    check(data['start']['binary'] == DAEMON and data['start']['network'] == 'xchain-pq-load-v4'
          and data['complete']['stopped'] and data['complete']['passed'], 'load isolation')
    runtime = [r for r in records if r['case'] == 'runtime']
    check([r['node'] for r in runtime] == ['A', 'B'] and all(
        r['mine'] == r['receive'] == 10**9 and r['maxPool'] == 2400000000 and not r['pruned']
        for r in runtime), 'runtime')
    p, pool = data['prepared'], data['pool']
    check(p['ordinary'] and p['checks'] == p['count'] == data['template']['transactions'] == 500
          and pool['stages'] == ['template', 'proposal', 'submit', 'template']
          and pool['submissions'] == pool['accepted'] == 1 and pool['nextJob']
          and pool['ttl'] == 30 and pool['ordinaryTimeout'] == 10, 'selection and submit count')
    for stage in ('template', 'proposal', 'submit'):
        check(data[stage]['timeout'] == 120 and data[stage]['seconds'] > 0, stage)
        print(stage, round(data[stage]['seconds'], 4), 's')
    reads = [r for r in records if r['case'] == 'readback']
    check([r['node'] for r in reads] == ['A', 'B'] and data['proposal']['accepted']
          and data['submit']['accepted'] and not data['peer']['submittedToB']
          and data['peer']['blockMessageBytes'] == 241649216+24, 'full relay')
    block = reads[0]['block']
    check(all(r['height'] == 1006 and r['block'] == block for r in reads)
          and all(r['size'] == 241649216 and r['sha256'] == reads[0]['sha256']
                  for r in reads+[data['proposal'], data['submit']]), 'identical full block')
    logs = (EV/'node-events.txt').read_text()
    check(logs.count('Accepted block hash='+block) == logs.count('new best='+block)
          == logs.count('Shutdown: done') == 2, 'both nodes')


def regressions():
    summary = rows('regression/exit')
    check(len({r['run'] for r in summary}) == len(summary) == 9 and
          all(r['exit'] == 0 and (EV/'regression'/r['run']).is_file() for r in summary), 'exit')
    for mode in (0, 1):
        events = rows('regression/check-pool-'+str(mode))
        check(events[0]['sha256'] == DAEMON and events[1]['loopback_only']
              and events[-2]['height'] == 507 and events[-1]['status'] == 'passed', 'old pool')
    window = rows('regression/pool-window')
    check(len(window) == 7 and all(r['mock'] and r['passed'] for r in window), 'windows')
    gateway = {r['case']: r for r in rows('regression/gateway')}
    check(gateway['binary']['sha256'] == DAEMON and gateway['real_fast_v4']['confirmations'] == 1
          and gateway['shutdown']['exited'] == 0, 'gateway')


if __name__ == '__main__':
    routes()
    large()
    regressions()
    files = inventory(HERE/'SHA256SUMS')
    check(inventory(EV/'regression/sources.sha256') <= files, 'production sources')
    check({p for p in files if HERE in p.parents} | {HERE/'SHA256SUMS'} ==
          {p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}, 'archive')
    print('离线复核通过，文件数', len(files))
