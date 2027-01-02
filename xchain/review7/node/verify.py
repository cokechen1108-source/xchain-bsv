"""Read the round 7 node evidence offline. Do not start daemons or rerun tests."""
import json
from pathlib import Path
import sys


def verify(folder):
    if not __debug__:
        raise RuntimeError('enable assertions')

    def read(name):
        rows = [json.loads(line) for line in (folder / (name + '.jsonl')).read_text().splitlines()]
        assert rows and all(row.get('passed', True) is True for row in rows), name
        return rows

    # Preserve the first failure. Keep the actual retry under its own file name.
    labels = ('policy-0 policy-1 checks limits-0 limits-1 pressure-1 pressure-2 pressure-3 '
              'm1-isolation m1-accept m1-budget m1-policy m1-authorization joint_node '
              'check_peer joint_peer').split()
    assert read('exit') == [dict(test=k, exit=int(k == 'joint_peer')) for k in labels]
    retry, = read('retest')
    assert retry['test'] == 'joint_peer' and '[Errno 49]' in retry['first_error']
    assert not retry['arguments_changed'] and (retry['first_exit'], retry['retry_exit']) == (1, 0)
    assert read('joint_peer')[0]['connection_closed']
    labels[-1] = 'joint_peer-retest'
    assert read('final-exit') == [dict(test=k, exit=0) for k in labels]
    tests = {name: read(name) for name in labels}
    assert len(tests['checks']) == 3
    assert all(row['shared_admitted'] == 256 and row['failed_final_charged'] and
               row['first_ip'] == 'limited' and row['second_ip'] == 'accepted'
               for row in tests['checks'][:-1])
    denied, admitted, end = tests['joint_peer-retest']
    assert denied['connection_closed'] and denied['node_connections'] == 0
    assert admitted['accepted_to_mempool'] and admitted['bytes_unchanged'] and end['stopped']
    assert [r['accepted'] for r in tests['check_peer'] if r['event'] == 'native-admission'] == [
        True, False, False]
    daemon = end['daemon_sha256']
    before = '2cd254f8bf681171d3590d788db1535995220fcac6f0849b38552a833e97ffd2'
    for n in range(1, 4):
        old, default, configured = [r for r in tests[f'pressure-{n}'] if r['event'] == 'pressure']
        assert old['daemon_sha256'] == before and old['accepted'] == 64 and old['limited'] == 0
        for row in (default, configured):
            assert row['daemon_sha256'] == daemon and row['reason'] == 'pq-peer-rate'
            assert row['limited'] > 0 and row['limited'] + row['accepted'] == 64

    context, = read('contexts')
    assert context['daemon_sha256'] == daemon and not context['cache_store']
    assert (context['valid'], context['invalid'], context['queue_empty']) == (48, 48, 96)
    guard, = read('build-guard')
    assert read('build-guard-shared')[0] == dict(guard, common_header=True)
    assert guard['header'] == {'installed': True, '3.4.0-marker': False, '3.5.0-marker': True}
    assert guard['pkg_config'] == ['libssl >= 3.5.0', 'libcrypto >= 3.5.0']
    first, = read('initial-status')
    assert first['exit'] == 1 and '-32601' in first['last_line']
    assert read('fees-0')[0]['daemon_sha256'] == daemon
    comparisons = read('policy-comparison')
    assert len(comparisons) == 2
    for n, (network, budget) in enumerate((('fast', 1024), ('load', 8336))):
        fee, legacy, choices, complete = read(f'fees-verified-{n}')
        assert fee['chain'] == f'xchain-pq-{network}-v4' and fee['daemon_sha256'] == daemon
        assert fee['explicit'] == [False, True, True] and fee['rates'] == [1000, 1, 10000]
        assert legacy['validateaddress'] == -32601
        assert legacy['same_payload_different_prefix_changed'] == [True, True]
        assert choices['bytes_per_payment'] == 3839 and choices['fees'] == [3838, 3839, 38390]
        assert choices['nonstandard'] == 'pq-nonstandard-output' and not choices['in_any_template']
        assert choices['selected'] == [[False, True, True], [True]*3, [False, False, True]]
        assert choices['pool_size'] == 3 and choices['lower_fee_block_accepted'] and complete['stopped']
        assert comparisons[n]['chain'] == fee['chain'] and comparisons[n]['new_selected'] == 130
        policy = tests[f'policy-{n}']
        assert policy[-1]['daemon_sha256'] == daemon
        assert all(r['receive'] == r['mining'] == 10**9 and r['tx'] == 10**6 for r in policy[:2])
        assert any(not r['pool'] and r['reason'] == 'pq-nonstandard-output' and r['block_accepted']
                   for r in policy if r.get('case') == 'tiny-outputs')
        ceilings = [r for r in tests[f'limits-{n}'] if r.get('event') == 'ceilings']
        assert [r['daemon_sha256'] for r in ceilings] == [before, daemon]
        for r in ceilings:
            assert r['tx128'] == 'accepted-pool-and-block' and r['tx129'] == 'pq-tx-budget'
            assert r['accepted'] == budget and r['denied'] == budget + 1 and r['reason'] == 'pq-block-budget'
    return dict(node_regressions=len(tests), initial_failures=1, retries_passed=1,
                fee_chains=['fast', 'load'], daemon_sha256=daemon, passed=True)


if __name__ == '__main__':
    print(json.dumps(verify(Path(sys.argv[1])), sort_keys=True))
