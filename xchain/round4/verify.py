"""Read-only checks for round four. No node, miner or network access."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from ..round3.summarize import read, require, summarize

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT/'doc/xchain/PR1-第四轮-20261229'
E = DOC/'evidence'


def data(name):
    return json.loads((E/(name+'.json')).read_text())


def cases(name):
    return {item['case']:item for item in read(E/'chain'/(name+'.jsonl'))}


def main():
    files = {str(p.relative_to(DOC)):sha256(p.read_bytes()).hexdigest()
             for p in E.rglob('*') if p.is_file()}
    lines = (DOC/'SHA256SUMS').read_text().splitlines()
    require(len(files)==len(lines) and {v[66:]:v[:64] for v in lines}==files,'SHA256SUMS')
    for name,count in [('genesis',11), ('time_identity',5), ('pool',8), ('backup',6), ('compactsize',27)]:
        log = (E/'tests'/(name+'.txt')).read_text()
        require(f'Ran {count} tests' in log and log.strip().endswith('OK'),name)
    output = (E/'tests/time_identity.txt').read_text()
    clocks = [json.loads(m) for m in re.findall(r'\{"mock": true, "age_s":[^{}\n]+\}',output)]
    require({(r['age_s'],r['height']) for r in clocks}==
            {(-1,0),(0,0),(300,0),(86399,0),(86400,0),(86401,0),(86401,1),(172800,720)},'time fixtures')
    for row in clocks:
        open_window = row['age_s']>=0 and (row['age_s']<86400 or row['height']>0)
        require(('通过模拟模板检查' in row['result'])==open_window,'clock boundary')
    identity = cases('identity')
    require(identity['missing-expected']['rejected'] and identity['mismatched-expected']['untouched']
            and identity['same-expected']['connected'] and identity['previous-v3']['disconnected']
            and identity['absent']['disconnected'] and identity['different']['disconnected'] and
            not identity['complete']['sealed_chain'],'identity')
    hashes = [read(E/'bench'/f'xchain-pq-{name}-v3.jsonl')[0]['genesis'] for name in ('fast','load')]
    require(len(set(hashes))==2 and all(d in identity[case]['diagnostic'] for d in hashes
            for case in ('mismatched-expected','different')),'printed hashes')
    guards = cases('isolation')
    for key in ('no-seal','bad-seal','missing-expected','bad-expected','bench-closed','bench-lan',
                'subnet-first','subnet-last','narrow-first','narrow-last','peer-reserved'):
        require(guards[key]['rejected'] and guards[key]['untouched'],key)
    require(sum(r.get('disconnected',False) for r in read(E/'chain/peers.jsonl'))==3,'foreign networks')
    for suite in ('accept','check_pool'):
        require(cases(suite)['complete']['status']=='passed',suite)
    require(cases('accept')['over-transaction-budget']['block']=='pq-tx-budget' and
            any('128-inputs' in r.get('cases',{}) for r in read(E/'chain/accept.jsonl')),'per-tx cap')
    bench = data('bench/summary')
    with tempfile.TemporaryDirectory() as tmp:
        require(summarize(E/'bench',Path(tmp),network_version='v3')==bench,'block limits')
    require(bench['blocks']==6 and bench['submitted']==21060 and
            all(g['rejected']==0 for g in bench['rows']),'admissions')
    subprocess.run([sys.executable,'-B','-m','xchain.round3.check_series',E/'sim'],cwd=ROOT,check=True)
    sim = data('sim/summary')
    require(sim['checks']==[1024,8336,128] and sim['bits']=='0x1a0290ef' and
            sim['consistency']==sim['candidate_check']==0 and
            data('sim/rewards')['from_height_1_delta']==0,'unchanged parameters')
    build = data('build')
    require(build['config']['USE_HARDENING']=='ON' and '-O2' in build['compile_flags_checked'],'release')
    browser = data('r8/browser')
    require(build['sha256']['bitcoind']==identity['complete']['daemon']==browser[0]['daemon']==
            data('wallet/wallet')['binaries']['bitcoind']==bench['daemon']==sim['node_sha256']==
            data('sim/rewards')['sha256']['daemon'],'macOS binary')
    worker = data('wallet/worker')
    require(all(worker[k] for k in ('seedOnlyImportRejected','seedOnlyUnlockRejected',
            'newWalletSigns','duplicateBlockedAfterRestore','exactRecovery')),'wallet imports')
    old = data('wallet/previous-v3')
    require(old['passed'] and old['sameResult'] and old['duplicateRejected'],'prior v3')
    for name in ('capacity','full-import'):
        row=data('wallet/'+name)
        require(row['signed']==row['verifiedAfterRestore']==row['duplicateBlocked']==5001
                and row['broadcasts']==0 and row['passed'],'wallet capacity')
    def events(kind):
        return [r for r in browser if r['event']==kind]
    final, = events('final')
    downloaded, = events('download')
    restored = events('record-restored')
    require(browser[-1]['passed'] and final['payment_requests']==2 and final['two_nodes_agree']
            and len(final['transactions'])==15 and final['records']==13 and
            downloaded['original_sha256']==downloaded['downloaded_sha256']==events('listing')[0]['plaintext_sha256']
            and not events('negative-package')[0]['payment_requests'] and not events('rollback')[0]['repeated_payments'],
            'R8 receipt')
    require(len(restored)==5 and {r['step'] for r in restored}=={'pay','paid','deliver','honest','fraud'}
            and all(r['same_txid'] and r['same_bytes'] and r['signing_intents']==r['submissions']==1
                    for r in restored),'recovery')
    require(sum(len(r['fields']) for r in events('rejected-recovery')
                if r['prompts']==r['submissions']==0)==25,'tamper cases')
    linux = data('linux-inventory')
    require(not linux['guest_created'] and linux['linux_build'] is None
            and linux['linux_regression'] is None,'Linux data missing')
    print(json.dumps(dict(evidence_verified=len(files),macos=True,linux=None,real_genesis=None,
                          time_cases=len(clocks),transactions=bench['submitted'],restored_steps=len(restored))))


if __name__=='__main__':
    main()
