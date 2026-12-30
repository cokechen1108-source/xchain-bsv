"""Offline evidence checks. No RPC, browser, signing or git operations."""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
E = HERE / 'evidence'
SELLER = 'seller/verified/'
DAEMON = 'd4e67092f01f56296a6ee8f8ed47aede19aa367c9edfad4329ad4de6d276313d'


def check(condition, label):
    if not condition:
        raise ValueError(label)


def read(path):
    return (E / path).read_text(encoding='utf-8')


def data(path):
    return json.loads(read(path))


def lines(path):
    return [json.loads(line) for line in read(path).splitlines() if line.startswith('{')]


def event(rows, name):
    [row] = [item for item in rows if item.get('event', item.get('case')) == name]
    return row


def files():
    seen = set()
    for line in (HERE / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        p = ROOT / name
        check(ROOT in p.resolve().parents and p not in seen and not p.is_symlink(), name)
        check(hashlib.sha256(p.read_bytes()).hexdigest() == digest, name)
        seen.add(p)
    check({p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
          == {p for p in seen if HERE in p.parents} | {HERE / 'SHA256SUMS'}, 'report inventory')
    for p in E.rglob('*'):
        if p.suffix == '.json':
            json.loads(p.read_text())
        elif p.suffix == '.jsonl':
            for line in p.read_text().splitlines():
                json.loads(line)
    doc = (HERE / 'README.md').read_text()
    for link in re.findall(r'\]\(([^)]+)\)', doc):
        if not link.startswith('https://'):
            check((HERE / link).exists(), link)
    sizes = [5, 4, 4, 5, 5, 4, 3, 4, 4, 3, 4, 4, 4, 3, 7]
    rows = re.findall(r'^\| (\d+\.\d+) \| (通过|没有数据|失败) \| [^|]+ \| (.+) \|$', doc, re.M)
    check([r[0] for r in rows] == [f'{i}.{j}' for i, n in enumerate(sizes, 1)
                                   for j in range(1, n + 1)], '63 IDs')
    for name, result, ref in rows:
        check(result == ('没有数据' if name in ('2.2', '8.4') else '通过')
              and '](evidence/' in ref, name)
    return len(seen), len(rows)


def wallet():
    for v in ('m2', 'm4'):
        prefix = 'wallet/' + v
        restored = data(prefix + '-mixed-projection.json')
        check(all(restored[k] for k in ('passed', 'decodedAndAuthenticated', 'missingOrderResignBlocked',
              'noNewLockIdForMissingOrder', 'mixedSealedUnbroadcastPackageSubmitted',
              'mixedConfirmedLockRefundRecoveredExactly', 'independentPaymentVerified',
              'activeBytesEqualAfterReloadAndRestart', 'reexportedMissingLockStillWithheld')), v)
        fast = data(prefix + '-fast-check.json')
        check(fast['realNode'] and fast['passed'] and fast['peers'] == 0 and
              fast['originalRefundConfirmed'] == 551 and fast['changedPauseRefused'] and
              not fast['generatedOnGap'], v)
        check([c['candidate'] for c in fast['cases']] == list(range(508, 523)), 'heights')
        for c in fast['cases']:
            h = c['candidate']
            check(all(c[k] == (h <= 516) for k in ('signed', 'sealed', 'submitted')), h)
            if h <= 516:
                check(c['paymentAt'] == h + 5, h)
        field = data(prefix + '-field-check.json')
        check(field['passed'] and not field['realNode'] and field['realField'] == '没有数据'
              and len(field['crossImportBlocked']) == 4 and field['dueRefundToFixture'], 'fixture')
    quotes = data('wallet/quotes.json')
    check(quotes['pythonAndJS'] == dict(probes=418, signed=43, rejected=375)
          and quotes['exampleGapTested'] == 55 and len(quotes['cases']) == 9, 'quote')
    for f in ('orders-chrome', 'orders-m4'):
        old = data('root/' + f + '.json')
        check(old['passed'] and old['daemon'] == DAEMON and len(old['events']) == 12, f)


def seller():
    mig = lines(SELLER + 'migration-final.jsonl')
    row = event(mig, 'migrated')
    check(row['orders'] == 4 and row['reservations'] == 2 and row['originalUnchanged']
          and row['signatures'] == 0 and event(mig, 'rollback')['startDenied']
          and event(mig, 'continue')['repeatCheckoutBlocked'], 'legacy')
    history = lines(SELLER + 'history-latest.jsonl')
    check([(e['candidate'], e['sellerSigned'], e['relaySent']) for e in history if e['event'] == 'window']
          == [(h, h <= 516, h <= 516) for h in range(508, 523)], 'relay')
    check({(e['elapsed'], e['state']) for e in history if e['event'] == 'history'
           and e['persisted'] and e['spentAgain']} ==
          {(n, state) for state in ('REFUNDED', 'PAID') for n in (127, 128, 129)}, 'history')
    check(sum(e['event'] == 'reorg' and e['withdrawn'] for e in history) == 2, 'reorg')
    for f in ('migration-final', 'history-latest', 'node-latest', 'regression-node-final',
              'regression-node-confirm', 'recovery-monitored'):
        check(lines(SELLER + f + '.jsonl')[-1]['passed'], f)
    check(lines(SELLER + 'receipt-final.jsonl')[-1]['checksPassed'], 'receipt')
    recheck = event(lines(SELLER + 'recheck.jsonl'), 'recheck')
    check(recheck['originalCause'] == '没有数据' and recheck['settlement']['height'] == 538
          and not recheck['newBroadcasts'] and recheck['observed'] == 'PAID', 'first anomaly')


def index():
    kinds = [json.loads(line[line.index('{"kind"'):]) for line in read('index/projection.log').splitlines()
             if '{"kind"' in line]
    check([r['kind'] for r in kinds] == ['partial', 'full', 'split', 'refund']
          and all(r['fresh_replay_equal'] and r['duplicate_rejected'] for r in kinds), 'projection')
    direct = lines('index/direct.log')
    orders = [r for r in direct if r['case'] == 'settled']
    check([r['before']['change'] for r in orders[:5]] == [0, 1589, 1590, 1598, 1599]
          and len(orders) == 6 and all(r['payments_this_round'] == 1 and
          r['unrelated_rejected'] == 1 for r in orders), 'direct payment')
    check(event(direct, 'rejected-dependency-injection')['halted'], 'dependency')
    heads = lines('index/heads-real.log')[-1]
    check(heads['passed'] and heads['fresh_equal'] and heads['same_height_halted']
          and heads['shorter_halted'] and heads['committed_while_growing'] == 111
          and heads['next_sync'] == 112, 'two nodes')
    ui = data('index/r8-final.json')
    check(ui[-1]['passed'] and event(ui, 'final')['payment_requests'] == 2
          and event(ui, 'rollback')['repeated_payments'] == 0, 'R8')
    edge = data('index/r8-boundary.json')
    check(edge[-1]['passed'] and [(r['price'], r['payments']) for r in edge if
          r['event'] == 'boundary-complete'] == [(10, 1), (900001, 1)], 'R8 edge')


def joint():
    trace = lines('root/order.jsonl')
    main = event(trace, 'partial')
    check(main['bids'] == [20000, 50000] and main['indexes'] == 2 and main['onLockNoCredit']
          and main['repeatedCheckoutRejected'] and main['seller'] == 50000
          and main['buyer'] == 9942375 and main['fee'] == 7625, 'main order')
    for name in ('partial', 'split', 'refund'):
        r = event(trace, name)
        check(r['fee'] + r['buyer'] + r['seller'] == r['principal'] == 10000000, name)
    spent, fresh = event(trace, 'after-spend'), event(trace, 'recovery')
    check(spent['lock'] == main['lock'] == fresh['lock'] and spent['extraBlocks'] == 129
          and spent['restarted'] == 'PAID' and spent['historyCount'] == 1
          and fresh['receiptVerified'] and fresh['newProfile'] and fresh['matchingOrder']
          and fresh['emptyRebuildIdentical'] and fresh['independentProcess'], 'restored')
    check(event(trace, 'permissions')['cancelledWithoutSignature'] and not
          event(trace, 'permissions')['webCouldRecoverParent'], 'web')
    check(trace[-1]['passed'] and trace[-1]['nodeStopped'] and trace[-1]['daemon'] == DAEMON
          and trace[-1]['field'] == '没有数据', 'complete')


def regression():
    for f, n in [('root/field-final.txt', 5), ('root/field-regression.txt', 7),
                 ('root/ops-regression.txt', 43), ('root/channel.txt', 1), ('index/m3-unit-final.log', 27)]:
        check(f'Ran {n} test' in read(f) and 'OK' in read(f).splitlines() and 'FAILED (' not in read(f), f)
    windows = lines('root/windows.jsonl')
    check(len(windows) == 7 and all(v['passed'] and v['mock'] for v in windows), 'clock')
    check(lines('root/exercise.jsonl')[-1]['cookie_removed'], 'shutdown')
    check(data('root/sdk1.json')['ok'] and data('root/sdk2.json')['rejected'] == 21, 'SDK')
    checks = list((E / 'peer').glob('*.jsonl'))
    check(len(checks) == 9 and all(lines(p.relative_to(E))[-1]['passed'] for p in checks), 'peer')
    for i, cap in enumerate((1024, 8336)):
        check(lines(f'peer/limits-{i}.jsonl')[0]['budget'] == cap, cap)


if __name__ == '__main__':
    count, total = files()
    wallet()
    seller()
    index()
    joint()
    regression()
    print(f'离线复核通过，校验 {count} 份文件，{total} 条记录，本机通过 61 条，2.2 和 8.4 没有数据。')
