"""Verify the public evidence offline. Does not run a node or contact any service."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .summarize import read, require, summarize

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT/'doc/xchain/PR1-20261229'
BASE = DOC/'evidence'


def get(name):
    return json.loads((BASE/(name+'.json')).read_text())


def main():
    manifest = (DOC/'SHA256SUMS').read_text().splitlines()
    entries = {line[66:]:line[:64] for line in manifest}
    real = {str(p.relative_to(DOC)):sha256(p.read_bytes()).hexdigest()
            for p in BASE.rglob('*') if p.is_file()}
    require(entries == real and len(entries)==len(manifest), 'evidence manifest')
    bench = get('bench/summary')
    with tempfile.TemporaryDirectory() as tmp:
        require(summarize(BASE/'bench',Path(tmp),network_version='v3')==bench,'benchmark summary')
    require(bench['blocks']==30 and bench['submitted']==105300 and
            all(g['rejected']==0 for g in bench['rows']),'sample size or pool rejection')
    subprocess.run([sys.executable,'-B','-m','xchain.round3.check_series',BASE/'sim'],
                   cwd=ROOT,check=True)
    rewards = get('sim/rewards')
    require(rewards['from_height_1_delta']==0 and rewards['nominal_equal'] and
            rewards['networks']['xchain-pq-v3']['genesis'] is None,'schedule')
    sim = get('sim/summary')
    require(sim['bits']=='0x1a0290ef' and sim['checks']==[1024,8336,128] and
            sim['consistency']==sim['candidate_check']==sim['standard']==0,'chain')
    events = get('r8/browser')
    daemon = get('build')['sha256']['bitcoind']
    require(daemon==events[0]['daemon']==bench['daemon']==sim['node_sha256']==
            rewards['sha256']['daemon']==get('wallet/wallet')['binaries']['bitcoind'],'mixed binaries')
    for item in ('capacity','full-import'):
        log = get('wallet/'+item)
        require(log['passed'] and log['signed']==log['duplicateBlocked']==log['verifiedAfterRestore']==5001
                and log['broadcasts']==0,'capacity')
    require(get('wallet/full-import')['identicalHeaderFieldsAndOrderedCiphertexts'] and
            get('wallet/worker')['exactRecovery'],'import')
    by_event = lambda name: [e for e in events if e['event']==name]
    download, = by_event('download')
    final, = by_event('final')
    require(events[-1]['passed'] and final['two_nodes_agree'] and final['payment_requests']==2
            and len(final['transactions'])==15 and final['records']==13 and
            download['original_sha256']==download['downloaded_sha256']==by_event('listing')[0]['plaintext_sha256']
            and not by_event('negative-package')[0]['payment_requests'],'R8')
    restored = by_event('record-restored')
    require(len(restored)==5 and {r['step'] for r in restored}=={'pay','paid','deliver','honest','fraud'}
            and all(r['same_txid'] and r['same_bytes'] and r['signing_intents']==r['submissions']==1
                    for r in restored),'recovery')
    require(sum(len(r['fields']) for r in by_event('rejected-recovery')
                if r['prompts']==r['submissions']==0)==25,'mutation')
    for case, count in [('genesis-offline',10),('field-offline',8),('compactsize',27)]:
        tests = (BASE/'tests'/(case+'.txt')).read_text()
        require(f'Ran {count} tests' in tests and tests.strip().endswith('OK'),case)
    for suite in ('accept','check_pool'):
        require(read(BASE/'chain'/(suite+'.jsonl'))[-1]['status']=='passed',suite)
    guards = {r['case']:r for r in read(BASE/'chain/isolation.jsonl')}
    for k in ('no-seal','bad-seal','bench-closed','bench-lan','subnet-first','subnet-last',
              'narrow-first','narrow-last','peer-reserved'):
        require(guards[k]['rejected'] and guards[k]['untouched'],k)
    peers = read(BASE/'chain/peers-v3.jsonl')
    require(peers[-1]['passed'] and sum(r.get('disconnected',False) for r in peers)==3,'networks')
    for link in re.findall(r'\]\(([^)]+)\)',(DOC/'README.md').read_text()):
        if not link.startswith('https://'):
            target=(DOC/link).resolve()
            require(ROOT in target.parents and target.exists(),link)
    print(json.dumps(dict(passed=True,evidence_files=len(entries),blocks=bench['blocks'],
                          transactions=bench['submitted'],daemon=daemon)))


if __name__ == '__main__':
    main()
