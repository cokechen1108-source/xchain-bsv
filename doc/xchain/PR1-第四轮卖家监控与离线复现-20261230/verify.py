"""Check recorded evidence and file digests only. Does not start a node or sign."""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SELLER = HERE / 'evidence/seller'
DAEMON = 'd4e67092f01f56296a6ee8f8ed47aede19aa367c9edfad4329ad4de6d276313d'


def check(value, target):
    if not value:
        raise ValueError(str(target))


def rows(name):
    return [json.loads(line) for line in (SELLER / name).read_text().splitlines()]


def event(log, kind):
    [item] = [row for row in log if row.get('event') == kind]
    return item


def check_run(n):
    log = rows('series/' + n + '.jsonl')
    identity = event(log, 'identity')
    check(identity['binarySha256'] == DAEMON and identity['network'] == 'xchain-pq-fast-v4'
          and identity['peers'] == 0 and log[-1]['stopped'] and log[-1]['passed'], n)
    samples = [r for r in log if r['event'] == 'watch_sample']
    check([r['stage'] for r in samples] == ['queued', 'corrupt', 'missing', 'confirmed'], n)
    [tid] = [k for k, v in samples[0]['states'].items() if v == 'QUEUED']
    check([r['states'][tid] for r in samples] == ['QUEUED', 'SENT', 'QUEUED', 'PAID'], n)
    persistent = samples[0]['diagnostics'][0]['lockId']
    injected = set()
    for r, extra in zip(samples, [None, 'JSONDecodeError', 'FileNotFoundError', None]):
        check(r['exitCode'] == 0 and not r['unexpectedOutput'], n)
        diag = r['diagnostics']
        check(sorted(d['error'] for d in diag) == sorted(['ValueError'] + ([extra] if extra else [])), n)
        for d in diag:
            check(set(d) == {'event', 'lockId', 'error', 'file', 'line'} and d['event'] == 'watch_error', n)
            key = d['lockId']
            check(re.fullmatch('[0-9a-f]{64}', key) and key != tid and r['states'][key] == 'CHECK_REQUIRED', n)
            check((key == persistent) == (d['error'] == 'ValueError'), n)
            check(d['file'] == 'xchain/review1/orders/ledger.py'
                  and 0 < d['line'] <= len((ROOT / d['file']).read_text().splitlines()), n)
            injected.add(key)
    restart = event(log, 'node_and_watcher_restart')
    check(len(injected) == 3 and restart['confirmed'] == 538 and restart['sameWire']
          and restart['keylessWatcher'] and event(log, 'concurrent_checkout')['signatures'] == 1, n)
    return tid


def seller():
    trials = json.loads((SELLER / 'trials.json').read_text())
    check([r['exitCode'] for r in trials] == [1, 0] and rows('second.jsonl')[-1]['passed'], 'pilot')
    first = rows('pilot.jsonl')[-1]
    check(list(first['states'].values()) == ['QUEUED'] and
          first['diagnostics'][0]['lockId'] not in first['states'], 'pilot diagnostic')
    watch = (SELLER / 'watch.txt').read_text()
    check('Ran 4 tests' in watch and watch.strip().endswith('OK'), 'watch')
    runs = rows('series/results.jsonl')
    check(runs == [dict(run=f'{i:02}', exit=0) for i in range(1, 11)], 'series')
    check(len({check_run(row['run']) for row in runs}) == 10, 'distinct orders')
    modules = ['review3.seller.check_history', 'review3.seller.check_migration',
               'review2.seller.check_receipt', 'review1.wallet.test_console', 'review2.field.check']
    check(rows('regressions.jsonl') == [dict(module=name, exit=0) for name in modules], 'regressions')
    history, migration, receipt, console, field = [rows(name + '.jsonl') for name in modules]
    check(history[-1]['passed'] and {(r['elapsed'], r['state']) for r in history
          if r['event'] == 'history' and r['persisted'] and r['spentAgain']} ==
          {(h, state) for h in (127, 128, 129) for state in ('PAID', 'REFUNDED')}, 'history')
    check(sum(r['event'] == 'reorg' and r['withdrawn'] and not r['newBroadcasts'] for r in history) == 2,
          'reorg')
    old = event(migration, 'migrated')
    check(migration[-1]['passed'] and old['orders'] == 4 and old['originalUnchanged'] and
          old['signatures'] == 0 and event(migration, 'rollback')['startDenied'], 'migration')
    check(receipt[-1]['checksPassed'] and console[-1]['passAll']
          and field[0]['endToEnd'] == '没有数据', 'receipt/console/field')


def offline():
    entries = rows('../offline/review-v4.jsonl')
    check(len(entries) == 10 and all(line['passed'] for line in entries), 'sections')
    results = {line['section']: line['result'] for line in entries}
    check(not results['offline']['real_node'] and results['not_quotable'] == [9992366, 9992420, 55], 'gap')
    check([(r['H'], r['prepare_and_simulated_relay']) for r in results['windows']] ==
          [(h, h < 517) for h in range(508, 523)], 'windows')
    check([(r['kind'], r['seller'], r['paid_accepted']) for r in results['M3_index']] ==
          [('partial', 6000000, True), ('full', 9992421, True)], 'index')
    for name, state in [('claim', 'PAID'), ('refund', 'REFUNDED')]:
        check(set(results['receipt_history'][name].values()) == {state}, name)
    check(results['direct']['exact_R8']['payments'] == 1 and results['direct']['price9_R8_rejected'], 'direct')
    moving = results['natural_extension']
    check(not moving['R8_halted'] and moving['committed_while_growing'] == 111 and
          moving['next_sync'] == 112 and moving['fresh_equal'], 'growth')
    check(results['operator']['restored_read_only'] and results['r8_earlier_sample']['estimate_only']
          and results['complete'] == dict(round3=list(range(4, 14)), field_daemon='没有数据'), 'round 3')


def inventory():
    seen = set()
    for line in (HERE / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        p = ROOT / name
        check(ROOT in p.resolve().parents and p not in seen and not p.is_symlink(), name)
        check(hashlib.sha256(p.read_bytes()).hexdigest() == digest, name)
        seen.add(p)
    check({p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
          == {p for p in seen if HERE in p.parents} | {HERE / 'SHA256SUMS'}, 'inventory')
    report = (HERE / 'README.md').read_text()
    check(re.findall(r'^\| (\d\.\d) \| 通过 \|', report, re.M) == ['1.1', '1.2', '1.3', '2.1', '2.2'], 'IDs')
    for link in re.findall(r'\]\(([^)]+)\)', report):
        if not link.startswith('https://'):
            check((HERE / link).exists(), link)
    return len(seen)


if __name__ == '__main__':
    seller()
    offline()
    print(f'离线复核通过。已核验 {inventory()} 份文件、5 条验收、连续 10 次订单记录和 10 段离线输出。')
