"""Offline only. Validate the new evidence, including unsuccessful runs."""
import json
from hashlib import sha256
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
E = HERE/'evidence'
DAEMON = 'c155d4bfed7951c7aecbff7a992635a58e754d3143f15be7f4ea38cf01d629f0'


def rows(name):
    return [json.loads(s) for s in (E/'core'/(name+'.jsonl')).read_text().splitlines()]


def obj(name):
    return json.loads((E/(name+'.json')).read_text())


def check_blocks():
    for name, size in [('single', 135710196), ('joint', 215320716), ('manual2', 223375216),
                       ('load', 241649216), ('pool6', 241649216), ('route2', 241649216),
                       ('spill', 507463116)]:
        events = rows(name)
        by = {r['case']: r for r in events}
        assert events[0]['binary'] == DAEMON and events[-1]['stopped']
        settings = [r for r in events if r['case'] == 'runtime']
        assert len(settings) == 2 and all(r['receive'] == r['mine'] == 10**9
                                          and not r['pruned'] for r in settings)
        reads = [r for r in events if r['case'] == 'readback']
        assert [r['node'] for r in reads] == ['A','B']
        assert len({(r['height'], r['sha256'], r.get('hash',r.get('block'))) for r in reads}) == 1
        assert all(r.get('size', r.get('bytes')) == size for r in reads)
        if 'candidate' in by:
            assert by['complete']['passed'] and by['candidate']['size'] == size
            assert by['candidate']['sha256'] == reads[0]['sha256']
            assert by['relay']['messageBytes'] == size+24 and not by['relay']['receiverSubmitted']
            assert by['pack']['poolJob'] == (name != 'manual2')
            if name in ('manual2','single'):
                assert by['indexRead']['merkleVerified']
        else:
            assert by['proposal']['sha256'] == by['submit']['sha256'] == reads[0]['sha256']
            assert by['pool']['submissions'] == 1 and by['pool']['ttl'] == 30
            assert by['peer']['blockMessageBytes'] == size+24 and not by['peer']['submittedToB']
            if name in ('route2', 'spill'):
                miner = by['miner']
                assert miner['seconds'] > 10 and miner['submit'] == [300] and miner['restored'] == 10
                assert miner['nextTask'] == [180] and miner['login'][:2] == [10,10]
                assert by['index']['merkle'] and by['index']['sameIds'] and by['index']['count'] == by['prepared']['count'] + 1
            else:
                assert by['complete']['passed'] and by['pool']['nextJob']
        print(name, size, reads[0]['height'])
    assert rows('probe')[-1]['passed']
    assert '507463116' in (E/'core/disk-observation.txt').read_text()
    for failed in ('manual','route'):
        assert not any(r['case']=='complete' for r in rows(failed))
        assert (E/'core'/(failed+'-failure.txt')).stat().st_size
    first, second, poll, end = rows('poll1')
    assert [first['node'],second['node']] == ['A','B'] and poll['binary'] == DAEMON
    assert poll['waitingAt32s'] and poll['completeRequestToReply'] > 32 and poll['matchedTip'] and end['stopped']


def regressions():
    counts = {r['group']:r['tests'] for r in rows('suites') if r['passed']}
    assert counts['field'] == 55 and counts['channel-retest'] == 1 and counts['path'] == 7
    assert counts['m3py'] == 29 and rows('m3js')[0]['passed']
    assert counts['gateway-waits'] == 1 and counts['field-waits'] == 5
    assert all(counts['limits-'+mode] == 5 for mode in ['field','fast','load'])
    for n in range(1,4):
        tests = rows('sessions-'+str(n))
        assert len(tests) == 3 and {r['stage'] for r in tests} == {'template','proposal','submit'}
        assert all(r['eof'] and r['journal_safe'] and r['submit_calls'] == int(r['stage']=='submit')
                   and r['next_session_template'] for r in tests)
    assert len(rows('window')) == 7 and all(r['passed'] for r in rows('window'))
    assert all(rows('pool-'+str(n))[-1]['status'] == 'passed' for n in [0,1])
    assert rows('gateway')[-1]['exited'] == 0 and rows('acceptance')[-1]['passed']
    assert rows('seller')[-1]['stopped'] and rows('seller')[-1]['passed']
    original = obj('orders/application')
    assert {k for k,v in original['currentExitCodes'].items() if v} == {'1','7','9'}
    retest = (E/'core/offline/exits.txt').read_text().splitlines()
    assert [s.split(':')[0] for s in retest if not s.endswith(':0')] == ['app-1','app-7','app-9']
    assert len(retest) == 12 and retest[-3:] == ['v4:0','bundle:0','window:0']
    assert set(original['currentAdapted']) == {'7','9'}
    assert obj('orders/orders')['after'][-1]['blockedActiveRollback']
    for mode in ('m2','m4'):
        ext = obj('browser/'+mode+'-extension')
        assert ext['passed'] and ext['hostPermissions'] == [] and ext['versionTwoRejected']
        assert ext['refusedRecipientAndChange'] == list(range(1,10)) and ext['accepted'] == 10
        assert ext['noTokenWrongTokenAndRestartBlocked'] and ext['tokenNotInBackup']
        assert obj('browser/'+mode+'-fast')['passed'] and obj('browser/'+mode+'-field')['passed']
    runpy.run_path(str(ROOT/'xchain/review7/node/verify.py'))['verify'](E/'node')
    runpy.run_path(str(ROOT/'xchain/review7/core/history.py'), run_name='__main__')


def inventory():
    paths = set()
    for line in (HERE/'SHA256SUMS').read_text().splitlines():
        expected, name = line.split('  ',1)
        file = ROOT/name
        assert file.resolve() == file and ROOT in file.parents and file not in paths
        assert sha256(file.read_bytes()).hexdigest() == expected, name
        paths.add(file)
        if file.suffix == '.md':
            for link in re.findall(r'\]\(([^)]+)\)',file.read_text()):
                if not link.startswith('https://'):
                    assert (file.parent/link).exists(), link
    assert {f for f in paths if HERE in f.parents} | {HERE/'SHA256SUMS'} == {
        f for f in HERE.rglob('*') if f.is_file() and '__pycache__' not in f.parts}
    report = (HERE/'README.md').read_text()
    issues = re.findall(r'^\| F-(\d+) ',report,re.M)
    assert len(issues) == len(set(issues)) == 25
    return len(paths)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('需要启用断言')
    check_blocks()
    regressions()
    print('第七轮证据一致，含失败留痕。核对文件数', inventory())
