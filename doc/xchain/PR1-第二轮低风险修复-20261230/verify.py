"""Recheck the recorded evidence and file hashes offline. Does not rerun a node."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
E = HERE / 'evidence'


def load(name):
    return json.loads((E/name).read_text())


def lines(name):
    return [json.loads(row) for row in (E/name).read_text().splitlines()]


def keyed(name, key='event'):
    return {row[key]: row for row in lines(name)}


def main():
    checked = set()
    for row in (HERE/'SHA256SUMS').read_text().splitlines():
        digest, name = row.split('  ', 1)
        item = (ROOT/name).resolve(strict=True)
        assert ROOT in item.parents and item not in checked
        assert sha256(item.read_bytes()).hexdigest() == digest, name
        checked.add(item)
    evidence = {p for p in E.rglob('*') if p.is_file()}
    assert evidence == {p for p in checked if E in p.parents}
    for path in evidence:
        if path.suffix == '.json':
            json.loads(path.read_text())
        if path.suffix == '.jsonl':
            assert lines(path)
    report = (HERE/'README.md').read_text()
    items = re.findall(r'^\| (\d\.\d) \| (通过|失败|没有数据) \|', report, re.M)
    expected = [f'{g}.{n}' for g, size in enumerate([5, 6, 7, 6, 3], 1)
                for n in range(1, size+1)]
    assert [key for key, _ in items] == expected
    missing = {'1.2', '3.6'}
    assert all(state == ('没有数据' if key in missing else '通过') for key, state in items)
    for ref in re.findall(r'\]\(([^)]+)\)', report):
        if not ref.startswith('https://'):
            assert (HERE/ref.split('#')[0]).exists(), ref

    binary = load('peer/build.json')['sha256']['after']
    net = keyed('field/networks.jsonl', 'case')
    assert net['real-field-preflight']['endToEnd'] == '没有数据'
    assert net['real-fast-watcher']['bind'] == net['real-fast-watcher']['listen'] == 0
    assert net['fixture-claim']['retryIdentical'] and net['fixture-refund']['prematureRejected']
    assert net['fixture-field-client']['refusedChangedCookie']
    for event, key in [('fixture-mismatch', 'field'), ('rejected-ledger', 'mismatch')]:
        assert {r[key] for r in lines('field/networks.jsonl') if r['case'] == event} == {'network', 'genesis'}
    assert sum(r['case']=='rejected-domain' for r in lines('field/networks.jsonl')) == 7

    for variant, name in [('m2','chrome'), ('m4','m4')]:
        result = load(f'buyer/{variant}-mixed-projection.json')
        assert result['passed'] and result['peers'] == result['newLocksFromIncomplete'] == 0
        assert result['binaries']['daemon'] == binary
        assert result['omittedParentsPerExport'] == [1, 2, 2, 1, 0]
        assert all(result[k] for k in ('legacyRestoredAndFiltered', 'everyReceiptMatchesDownloadedBytes',
                   'mixedArchiveReadOnly', 'mixedSealedUnbroadcastPackageBlocked',
                   'mixedConfirmedLockRefundRecoveredExactly', 'receiptCannotOverrideMissingLock',
                   'activeBytesEqualAfterReloadAndRestart', 'sealedSignaturesAndWireEqual',
                   'confirmedJointOutput', 'readonlyAfterRestart'))
        orders = load(f'wallet/orders-{name}.json')
        assert orders['passed'] and orders['daemon'] == binary
        assert len(orders['events']) == 12 and orders['events'][0]['worker'] == result['binaries']['worker']
        assert orders['events'][7]['paidToBuyer']
    assert load('buyer/interruption.json')['originalWireAndShareRecovered']
    assert load('buyer/m4-worker.json')['passed'] and load('buyer/legacy-workers.json')['passed']
    browser = load('buyer/m2-browser.json')
    assert len(browser['events']) == 20 and browser['binaries']['bitcoind'] == binary
    assert browser['binaries']['sdk.py'] == sha256((ROOT/'xchain/m2/sdk/sdk.py').read_bytes()).hexdigest()
    assert load('wallet/faults.json')['pass']
    assert (E/'wallet/round6.txt').read_text().strip().endswith('OK')

    joint = keyed('peer/joint.jsonl')
    assert joint['complete']['daemon_sha256'] == binary and not joint['complete']['field_daemon']
    assert joint['named']['accepted_to_mempool'] and joint['named']['banscore'] == 0
    refused = joint['unlisted-same-subnet']
    assert refused['connection_closed'] and not refused['node_connections'] and not refused['version_reply']
    assert sum(r['event']=='startup' for r in lines('peer/peer.jsonl')) == 20
    for check in lines('peer/checks.jsonl')[:2]:
        assert check['first_ip'] == 'limited' and check['second_ip'] == 'accepted'
    for i, limit in enumerate([1024, 8336]):
        a, b = (r for r in lines(f'peer/limits-{i}.jsonl') if r.get('event') == 'ceilings')
        assert b['daemon_sha256'] == binary and b['accepted'] == limit and b['denied'] == limit+1
        assert b['tx128'] == 'accepted-pool-and-block' and b['tx129'] == 'pq-tx-budget'
        assert all(a[k] == v for k,v in b.items() if k not in ('daemon_sha256','side'))
    for i in (1, 2, 3):
        rows = lines(f'peer/pressure-{i}.jsonl')
        assert rows[-1]['passed'] and rows[-2]['block_includes_refused']
        assert rows[-2]['banscores'] == [0, 0] and rows[-2]['listbanned'] == []
        assert sum(r['event']=='pressure' and r['accepted']+r['limited']==64 for r in rows) == 3

    seller = keyed('seller/check_receipt.jsonl')
    assert seller['4.1']['receiptBeforeSignature'] and seller['4.1']['signed'] == 1
    assert seller['4.3']['watcherStopped'] and seller['4.4']['oldRejected']
    assert not seller['4.5']['bothRolledBackDetected'] and seller['4.5']['oldAmountVisible'] == 20000
    assert all(seller[k]['signatures'] == 0 for k in ('4.2','4.3','4.4','4.5','interrupted'))
    assert seller['complete']['checksPassed'] and seller['4.1']['binarySha256'] == binary
    assert load('seller/test_console.json')['credited'] == 50000
    assert keyed('seller/check_node.jsonl')['complete']['passed']
    sdk = load('sdk/comparison.json')
    assert (sdk['accepted'], sdk['rejected'], len(sdk['checks'])) == (3, 21, 24)
    for case in sdk['checks']:
        assert (case['python']=='OK') == (case['browser']=='OK') == (case['before']=='OK')
    assert load('sdk/round1.json')['ok'] and load('sdk/interop.json')['ok']
    assert all(r['passed'] for r in lines('ops/windows.jsonl')) and len(lines('ops/windows.jsonl'))==7
    assert lines('ops/exercise.jsonl')[-1]['cookie_removed']
    for name, count in [('ops/regression.txt', 34), ('peer/start.txt', 9), ('ops/channel.txt', 1)]:
        output = (E/name).read_text().strip()
        assert output.endswith('OK') and f'Ran {count} test' in output
    print(json.dumps(dict(hashes=len(checked), evidence=len(evidence), rows=len(items),
                          local_pass=len(items)-len(missing), no_data=sorted(missing),
                          joint_rollback_detected=False, offline_only=True)))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    main()
