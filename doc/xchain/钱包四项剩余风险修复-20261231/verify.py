"""Local checks only. No node, browser, wallets, secrets or network required."""
import hashlib
import json
from pathlib import Path
import subprocess

here = Path(__file__).resolve().parent
root = here.parents[2]
ev = here/'evidence'
if not __debug__:
    raise SystemExit('请勿禁用 Python 断言')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(name):
    return json.loads((ev/(name+'.json')).read_bytes())


def lines(name):
    return [json.loads(row) for row in (ev/(name+'.jsonl')).read_bytes().splitlines()]


def git(*args):
    return subprocess.check_output(['git',*args], cwd=root, text=True).strip()


manifest = (here/'SHA256SUMS').read_text().splitlines()
items = dict(line.split('  ', 1)[::-1] for line in manifest)
expected = {'README.md','verify.py','sources.json'} | {'evidence/'+p.name for p in ev.iterdir()}
assert len(manifest) == len(items) and set(items) == expected
for name, fingerprint in items.items():
    assert not (here/name).is_symlink() and sha(here/name) == fingerprint, name
src = json.loads((here/'sources.json').read_bytes())
for path, digest in src['files'].items():
    assert path.startswith('xchain/') and '..' not in path and sha(root/path) == digest, path
if (root/'.git').exists():
    assert git('rev-parse',src['code']+'^') == src['base']
    assert set(git('diff','--name-only',src['base'],src['code']).splitlines()) == set(src['files'])
    print('报告提交',git('log','-1','--format=%H','--',str(here.relative_to(root))) or '尚未提交')
for version in ('m2','m4'):
    w, r, h, b, a = [read(name+'-'+version) for name in ('web','restore','handover','browser','acceptance')]
    assert all(x['passed'] for x in (w,r,h,b,a))
    assert w['network'] == r['network'] == b['network'] == h['network'] == 'xchain-pq-fast-v4'
    assert w['peers'] == r['peers'] == b['peers'] == 0 and w['stopped'] and w['ratePerKB']==1000
    assert w['workerSha256'] == r['binaries']['worker'] == b['worker'] == a['events'][0]['worker']
    assert w['daemonSha256'] == r['binaries']['daemon'] == a['daemon']
    assert len(set(w['locks'])) == 5 and w['automaticFreeze'] == w['deadline']-5
    assert w['deadline'] == min(w['H']+31,w['F']-6) and w['approvedConfirmations'] == 6
    assert w['higherReconciled'] == [20000,50000] and w['payment']['highest'] == 50000
    assert w['savedStates'] == ['ack','split','agreed','agreed','open']
    assert w['preemptedOpenApproval'] and w['duplicateAckNoWrite'] and w['noCheckoutWithoutAck']
    assert w['simulatedFirstSendTimeout'] and w['lateAckAfterRefundBlocked'] and w['conflictsStopped']
    assert w['readonlyRefunds'] == 3 and set(w['refundTxids']) == {'seller','buyer','noAck'}
    sp = w['split']
    assert len(set(w['refundTxids'].values()) | {w['payment']['txid'],sp['txid']}) == 5
    assert sp['seller'] == (sp['locked']-sp['fee'])*sp['sellerBps']//10000
    assert sp['seller']+sp['buyer']+sp['fee'] == sp['locked']
    assert r['simulatedInterruptionAfterParent'] and r['originalLockUnchanged']
    assert r['confirmedJointOutput'] and r['waitingPoolObserved'] and r['confirmedStateObserved']
    assert b['oldDeviceRetired'] and b['credentialSeparate'] and b['newGeneration'] == 1
    assert h['deviceGenerations']==[0,1,2] and h['oldFileUnmodified'] and h['broadcasts']==0
    assert h['noNewSignaturesOnRestore'] and h['interruptedAttemptRestored'] and h['webReceiptDenied']
    assert h['seedOnlyRefused'] and h['wrongReceiptRejected'] and h['alteredHistoryRefused']
buyer, seller = read('faults'), read('agreement')
assert len(buyer['results']) == len(seller['interrupts']) == 16
assert all(x['noUnsavedReply'] and x['onlyOneStoredParent'] for x in buyer['results'])
assert buyer['recoveryInterruptedAgain'] and buyer['otherInputAvailable'] and buyer['verifiedOriginalImported']
assert all(x['issuedVariants']==1 and x['sent']==0 for x in seller['interrupts'])
assert seller['beforeAckSignatures']==seller['expiredAttempts']==0 and seller['staleDeviceAcrossOrders']
assert seller['previous']['openAndFrozenRequiredAck'] and seller['previous']['sealedReplayedWithoutSignature']
assert {row['kind'] for row in seller['races']} == {'manual','auto','split'}
for row in seller['races']:
    assert (row['signatures'],row['result']) in ((0,'REFUND_ONLY'), (1,'SENT'))
receipt = lines('seller-receipt')
assert receipt[-1]['checksPassed'] and any(x.get('bothRolledBackDetected') is False for x in receipt)
assert any(x.get('sameWire') for x in lines('seller-node'))
for case in ('seller-node','seller-history','migration','joint','sdk_node','joint_node'):
    assert lines(case)[-1]['passed']
assert read('notices')['fees']==[7625,15250] and read('notices')['bothDirections']
assert read('proportional')['fees_by_rate']=={'1000':7625,'1001':7633,'2000':15250}
assert read('split')['exactTimeoutRetry'] and read('split')['deadlineNewSends']==0
for case in ('archival','m3-js','legacy-workers','previous','worker','quotes','interruption'):
    assert read(case)['passed']
assert read('sdk')['ok'] and read('interop')['ok'] and read('console')['passAll']
for name in ('m3-python.txt','cli-tests.txt','audit-tests.txt'):
    assert (ev/name).read_text().strip().endswith('OK')
attempts = read('attempts')
for name in attempts['sources']:
    if name.endswith('.txt'):
        continue
    assert any(row.get('logSha256') == items['evidence/'+name] and row['exit']==0 for row in attempts['tests']) or name.startswith(('baseline-','acceptance-','direct.')), name
print('校验通过，清单',len(items),'项，源码及说明',len(src['files']),'份，历史非零退出',sum(t['exit']!=0 for t in attempts['tests']),'次。')
