"""Read-only checks for round five. No node, miner or network access."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from ..round3.summarize import read, require, summarize

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT/'doc/xchain/PR1-第五轮-20261229'
E = DOC/'evidence'


def data(name):
    return json.loads((E/(name+'.json')).read_text())


def cases(name):
    return {item['case']:item for item in read(E/'chain'/(name+'.jsonl'))}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_sources():
    source = data('source-check')
    require(not source['src_diff'] and not source['cmake_diff']
            and source['check_time_identical'] and source['pool_time_calls_identical']
            and not (E/'round5-src.tsv').read_bytes(), 'round 5 scope')
    previous = DOC.parent/'PR1-第四轮-20261229/evidence'
    require((E/'upstream-src.tsv').read_bytes()==(previous/'upstream-src.tsv').read_bytes(),
            'same upstream file list')
    for name, value in source['unchanged_sha256'].items():
        require(digest(ROOT/name)==value, name)
    require(data('build')['sha256']==json.loads((previous/'build.json').read_text())['sha256'],
            'same macOS executables')
    linux = data('linux/document-check')
    doc = ROOT/linux['document']
    require(linux['linux_run_this_round'] is False and linux['shell_syntax_ok']
            and digest(doc)==linux['sha256'] and not linux['changed_cmake_files'],'Linux guide')
    prior = DOC.parent/'PR1-Linux补测-20261229'
    for page in (doc,prior/'README.md'):
        entries = []
        for line in page.read_text().replace('\\\n',' ').splitlines():
            if line.startswith(('cmake -S . ', 'cmake --build "$BUILD"')):
                entries.append(shlex.split(line.partition(' >')[0]))
        require(entries[:2]==linux['cmake_argv_matching_appendix_A'], 'Linux command comparison')
    for version in ('B-v2','B-v3','B-v4'):
        rows = json.loads((prior/'evidence/build'/version/'scope-commands.json').read_text())
        cmds = [r['command'] for r in rows if 'crc32c_arm64.cc' in r['command']]
        require(cmds and all(0<=c.find('-Werror')<c.find('-Wno-error=address') for c in cmds),
                'warning exception '+version)


def check_startup():
    row = data('cpp/startup')
    require(row['passed'] and row['startup_byte_exact'] and not row['production_genesis_solved']
            and row['daemon_sha256']==data('build')['sha256']['bitcoind']
            and row['private_target_change']==['0x1a0290ef','0x207fffff']
            and [f['meets_test_target'] for f in row['fixtures']]==[True,False], 'test fixture')
    for name, value in row['source_sha256'].items():
        require(digest(ROOT/'src'/name)==value, name)
    results = {r['case']:r for r in row['test_process']}
    future = '创世时间在未来，请等本机时钟自然追上，不要改系统时间或证明'
    for test,delta,text in [('future',1,future),('equal',0,'accepted'),('past',-300,'accepted')]:
        r = results[test]
        require((r['genesis_minus_clock_s'],r['output'])==(delta,text), test)
    for test in ('missing-proof','malformed-proof','wrong-hash','insufficient-work',
                 'missing-pin','invalid-pin','different-pin'):
        r = results[test]
        require(r['genesis_minus_clock_s']==1 and r['output'] not in ('accepted',future),test)
    unknown, private = row['production_rejections']
    require(all(r['exit_code']==1 and r['untouched'] for r in (unknown,private))
            and 'Unsupported -xchainpq argument' in unknown['message']
            and 'Invalid PQ genesis hash or proof of work' in private['message'],'real executable')


def check_field():
    log = (E/'tests/clock.txt').read_text()
    rows = [json.loads(s) for s in re.findall(r'\{[^{}\n]+\}',log)]
    simple = {r['delta_s']:r['result']=='通过' for r in rows if r.get('bound_s')==0}
    require(simple=={n:abs(n)<=2 for n in range(-3,4)},'both clock directions')
    require({r['delta_s'] for r in rows if r.get('rejected_extra_ns') and r['equal_limit']}=={-1,1}
            and any('不可信' in r['result'] for r in rows if r.get('exit')==1),'clock error bound')
    loop = [r for r in rows if r.get('same_host')]
    require([r['same_port_attempt'] for r in loop]==[1,2] and all(
        r['temporary_port_closed'] and abs(r['b_minus_a_ns'])+r['bound_ns']<=2_000_000_000
        for r in loop),'loopback retry')
    identity = (E/'tests/identity.txt').read_text()
    for phrase in ('记录指纹不一致','最终指纹不一致','两人最终指纹核对通过','两人最终指纹不同',
                   'test_pool_rechecks_paper_digest_after_password'):
        require(phrase in identity,phrase)
    old = read(E/'tests/directory.jsonl')
    require({tuple(r['markers']) for r in old}=={(),('reserved',),('signed',),('reserved','signed')},
            'old directory layouts')
    for r in old:
        require(r['unchanged'] and not r['signed'] and r['before_sha256']==r['after_sha256']
                and '第三轮格式的现场钱包目录' in r['directory_error']
                and ('人工核对' in r['directory_error'])==bool(r['markers'])
                and '旧版备份仅含种子' in r['restore_error'],'read-only warning')


def main():
    files = {str(p.relative_to(DOC)):sha256(p.read_bytes()).hexdigest()
             for p in E.rglob('*') if p.is_file()}
    lines = (DOC/'SHA256SUMS').read_text().splitlines()
    require(len(files)==len(lines) and {v[66:]:v[:64] for v in lines}==files,'SHA256SUMS')
    check_sources()
    check_startup()
    check_field()
    for name,count in [('genesis',11), ('time_identity',5), ('pool',8), ('backup',6),
                       ('compactsize',27), ('clock',6), ('identity',6), ('directory',1)]:
        log = (E/'tests'/(name+'.txt')).read_text()
        require(re.search(rf'^Ran {count} tests? in ',log,re.M) and log.strip().endswith('OK'),name)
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
    require(data('r8/transfer')['matching'] and data('r8/recovery')['passed']
            and events('rollback')[0]['both_halted'] and len(events('approval'))==24,
            'browser and transfer')
    require(data('sim/compare')['matched_bits']==4800 and bench['samples']>0
            and sim['hashes_per_s']==234_000_000_000_000 and abs(sim['expected_s']-120)<0.001
            and build['config']['enable_debug']=='OFF','baseline')
    print(json.dumps(dict(evidence_verified=len(files),macos=True,linux=None,real_genesis=None,
                          time_cases=len(clocks),transactions=bench['submitted'],restored_steps=len(restored))))


if __name__=='__main__':
    main()
