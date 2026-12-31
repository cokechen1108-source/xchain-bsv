"""Verify the archived wallet evidence and code. Does not start a node or sign."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

if not __debug__:
    raise SystemExit('请开启断言')
here=Path(__file__).resolve().parent
repo=here.parents[2]
e=here/'evidence'

def load(file):
    return json.loads((e/file).read_bytes())

def lines(file):
    return [json.loads(row) for row in (e/file).read_text().splitlines()]

def git(*args):
    return subprocess.check_output(['git','-C',repo,*args],text=True).strip()

manifest=(here/'SHA256SUMS').read_text().splitlines()
for line in manifest:
    expected,name=line.split('  ',1)
    assert sha256((here/name).read_bytes()).hexdigest()==expected,name
versions=load('files.json')
code,base=versions['code'],versions['base']
assert git('rev-parse',code+'^')==base=='6a306ad56d0fa497d9707ac8505a053ca924a0d6'
assert git('diff','--name-only',base,code).splitlines()==sorted(versions['files'])
for path,digest in versions['files'].items():
    assert path.startswith('xchain/') and sha256((repo/path).read_bytes()).hexdigest()==digest,path
assert load('baseline/old-cli.json')['computedFromBackupAccepted']
for name in ['baseline/initial-worker.json','baseline/verified-original.json','previous.json',
             'previous-workers.json','check-worker.json','interruption.json','quotes.json','fee-config.json']:
    assert load(name)['passed'],name
assert load('check-worker.json')['failedParentWriteBlocksResignAndExport']
assert load('interruption.json')['closedBlocksBothAfterRestore']
assert load('faults.json')['originalBytesEqual']
assert load('chrome-direct.json')['profiles']==5
for v,file in [('m2','orders-chrome.json'),('m4','orders-m4.json')]:
    assert load('baseline/'+file)['passed'] and load(file)['passed']
    q=load('web-'+v+'.json')
    w=load('window-'+v+'.json')
    restored=load('restore-'+v+'.json')
    assert q['passed'] and q['stopped'] and w['passed'] and w['realNode'] and restored['passed']
    assert q['peers']==w['peers']==restored['peers']==0
    assert q['workerSha256']==w['worker']==restored['binaries']['worker']==versions['localBuilds'][v]['worker.js']
    assert q['daemonSha256']==versions['tools']['DAEMON']==load(file)['daemon']
    assert q['ratePerKB']==1000 and q['approvedConfirmations']==6 and q['blockedConfirmations']==[0,5]
    assert q['F']==q['H']+43 and q['deadline']==min(q['H']+31,q['F']-6)
    assert q['sellerNoticeBeforePool'] and q['manualSplitNoDefault'] and q['explicitRefundOnly']
    assert q['payment']['highest']==50000 and q['conflictsStopped'] and q['restartedWithoutSigningKey']
    assert restored['missingOrderResignBlocked'] and restored['independentPaymentVerified']
    split=q['split']
    net=split['locked']-split['fee']
    assert split['seller']==net*split['sellerBps']//10000 and split['buyer']==net-split['seller']
    assert q['refusedSplitRefund']['buyer']==split['locked']-7579
    assert len(set(q['locks']+[split['txid'],q['payment']['txid'],q['refusedSplitRefund']['txid']]))==6
p=load('proportional.json')
assert p['ok'] and p['matching_proportional_transactions']==6 and p['identical_rounding_rejected']
for rate,fee in p['fees_by_rate'].items():
    assert fee==(7625*int(rate)+999)//1000
assert load('console.json')['passAll']
for name in ['joint_node','sdk_node','seller-node','seller-history','migration']:
    assert lines(name+'.jsonl')[-1]['passed'],name
rows=lines('seller-receipt.jsonl')
assert rows[-1]['checksPassed'] and not next(r for r in rows if r['event']=='4.5')['bothRolledBackDetected']
s=load('split.json')
assert s['concurrentCheckoutSignatures']==s['concurrentSplitSignatures']==s['mixedCheckoutSignatures']==1
assert s['exactTimeoutRetry'] and s['deadlineNewSends']==0
cli=lines('cli.jsonl')
assert cli[0]['independentReceipt'] and cli[1]['passed'] and cli[1]['latest_restored']==101
print(json.dumps(dict(checkedFiles=len(manifest),codeFiles=len(versions['files']),code=code,
    archivedEvidenceVerified=True,newTransactions=0)))
