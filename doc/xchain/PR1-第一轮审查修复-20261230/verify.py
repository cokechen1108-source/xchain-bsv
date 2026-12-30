"""Offline consistency and checksum checks only. No node, credentials or external access."""
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

if not __debug__:
    raise SystemExit('请勿关闭断言')
here = Path(__file__).resolve().parent
repo = here.parents[2]
e = here/'evidence'


def load(name):
    return json.loads((e/name).read_text())


def lines(name):
    return [json.loads(line) for line in (e/name).read_text().splitlines()]


def case(items, key, value):
    selected = [obj for obj in items if obj.get(key) == value]
    assert len(selected)==1, (key,value)
    return selected[0]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


build = load('limit/build.json')
binary = build['sha256']['after']
for file, fingerprint in build['source_sha256'].items():
    assert digest(repo/file) == fingerprint, file
times = {'before':[], 'after':[], 'configured':[]}
limited = []
for i in range(1,4):
    test = lines(f'limit/pressure-{i}.jsonl')
    assert test[-1]['passed']
    assert test[1]['transactions']==64 and test[1]['authorizations']==1024
    for side in times:
        p = case(test,'side',side)
        assert p['daemon_sha256']==build['sha256']['before' if side=='before' else 'after']
        assert p['accepted'] + p['limited']==64 and (p['limited']==0)==(side=='before')
        if side=='after':
            limited.append(p['limited'])
        times[side].append(p['elapsed_ms'])
    info = case(test,'event','isolation')
    assert info['banscores']==[0,0] and not info['listbanned'] and info['same_ip_budget']
    assert info['refilled'] and info['rpc_ms']>0 and info['last_invalid_limited']
    assert info['accepted_after_refill'] and info['block_includes_refused']
assert {side:median(samples) for side,samples in times.items()} == build['median_elapsed_ms']
for n,budget in enumerate([1024,8336]):
    rows = lines(f'limit/limits-{n}.jsonl')
    assert rows[-1]['passed']
    old,new = [r for r in rows if r.get('event')=='ceilings']
    for row in old,new:
        assert (row['tx128'],row['tx129'])==('accepted-pool-and-block','pq-tx-budget')
        assert (row['accepted'],row['denied'],row['reason'])==(budget,budget+1,'pq-block-budget')
    assert all(old[k]==new[k] for k in ('tip','following_block','rejected_block'))
native=lines('limit/checks.jsonl')
assert native[-1]['passed'] and [o['signers'] for o in native[:-1]]==[1,2]
for row in native[:-1]:
    assert row['first_ip']=='limited' and row['second_ip']==row['warm_at_zero']=='accepted'
    assert row['failed_final_charged'] and not row['invalid_suffix_cached']
    assert row['shared_admitted']==256 and row['attempts']==800
sdk=load('orders/sdk-orders.json')
assert sdk['ok'] and sdk['identical_orders']==5 and sdk['invalid_plans_per_sdk']==24
assert sdk['dust_rejections_per_sdk']==63 and load('orders/sdk-interop.json')['ok']
assert [(w['remaining'],w['paused']) for w in sdk['windows'][1:4]]==[(30,False),(29,True),(29,False)]
for name, label in [('node-full','after'),('node-orders','incremental_smoke')]:
    rows=lines(f'orders/{name}.jsonl')
    def event(key):
        return case(rows,'event',key)
    assert rows[-1]['passed'] and rows[-1]['stopped']
    assert rows[0]['binarySha256']==build['sha256'][label] and not rows[0]['peers']
    h=rows[0]['H']
    assert event('locks_confirmed')['height']==h and event('locks_confirmed')['tenChangeInPoolAndBlock']
    assert event('preflight')['oneBlockLateAccepted'] and event('late_confirmation')['paused']
    assert event('unsafe_control')['confirmed']==h+1
    assert [r['target'] for r in rows if r['event']=='early_block_rejected' and
            r['reason']=='bad-txns-nonfinal']==[h+36,h+37]
    assert [(r['locktime'],r['height']) for r in rows if r['event']=='refund_confirmed'
            and r['verified']]==[(h+36,h+37),(h+37,h+38)]
    assert event('delivery')['openCheckoutRefused'] and event('delivery')['noBroadcast']
    cc=event('concurrent_checkout')
    assert cc['signatures']==1 and cc['requests']==2 and cc['receiptChecked'] and cc['repeatRefused']
    assert cc['winnerAmount']==6000000 and cc['heightSent']<h+31
    faults=[r for r in rows if r['event']=='disk_fault']
    assert len(faults)==2 and all(not f['returnedSignature'] and not f['sent'] for f in faults)
    assert event('rollback')['staleSettlementRefused'] and event('isolation')['unrelatedOrderTracked']
    assert event('watcher_only_restart')['safeStatus']
    restart=event('node_and_watcher_restart')
    assert restart['emptyPool'] and restart['sameWire'] and restart['keylessWatcher'] and restart['attempts']==2
    assert event('auto')['sent']==h+30 and event('auto')['confirmed']==h+31
    assert event('seller_offline')['deadlineMissed'] and event('race')['result']=='REFUNDED'
for name,delay in [('orders-chrome',0),('orders-m4',1)]:
    result=load(f'wallet/{name}.json')
    assert result['passed'] and result['daemon']==binary
    rows=result['events']
    assert not rows[0]['peers'] and rows[1]['countBeforeValid']==0 and rows[1]['change']==10
    assert rows[1]['tinyRecipientsRejected']==list(range(1,10)) and rows[1]['tinyChangeRejected']==[1,5,9]
    assert rows[2]['fingerprintChars']==64 and rows[2]['backup']=='xchain-pq-backup.json'
    assert rows[3]['pool']==0 and not rows[3]['returnedParent'] and rows[4]['unchanged']
    assert rows[5]['pageReloadEqual'] and rows[5]['browserRestartEqual'] and rows[5]['rowsBeforeBroadcast']==4
    assert rows[6]['popups']==2 and rows[6]['highest']==50000
    assert rows[7]['F']==rows[7]['expected']+43==rows[7]['H']+43-delay
    assert rows[7]['paidToBuyer'] and rows[7]['childOnly'] and rows[7]['readOnlyRecovery']
    assert rows[8]['lateCheckoutStopped'] and rows[9]['case'].startswith('6.4')
    assert rows[10]['validReceipt'] and not rows[10]['serialOnly'] and not rows[10]['wrongHead']
    assert rows[11]['first']!=rows[11]['second'] and 'Missing inputs' in rows[11]['error']
assert load('wallet/seller-console.json')['credited']==50000 and load('wallet/faults.json')['pass']
assert load('wallet/worker.json')['passed'] and load('wallet/legacy.json')['passed']
assert load('wallet/browser-baseline.json')['binaries']['bitcoind']==binary
for file,total in [('field',8),('regression',34),('channel',1)]:
    text=(e/f'ops/{file}.log').read_text()
    assert f'Ran {total} test' in text and text.strip().endswith('OK')
assert text.count('permitopen none')==4 and text.count('permitopen 127.0.0.1:39772')==2
assert len(lines('ops/windows.jsonl'))==7 and all(o['passed'] for o in lines('ops/windows.jsonl'))
assert load('ops/cross-uid.json')['cross_uid_read']=='没有数据'
fast=lines('ops/fast.jsonl')
assert fast[0]['sha256']==binary and fast[-1]['exited']==0 and fast[-1]['cookie_removed']
assert {s for r in fast for s in r.get('endpoints',[])}=={'127.0.0.1:'+str(port)
                                                        for port in (39672,39673,39568,39772)}
assert case(fast,'case','real_fast_v4')['included']==505 and case(fast,'case','limited')['status']==429
assert case(fast,'case','filters')['management']==404
report=(here/'README.md').read_text()
entries=re.findall(r'^\| (\d+\.\d+) \| (通过|部分验证) \|',report,re.M)
assert [k for k,_ in entries]==[f'{i}.{j}' for i,n in enumerate([5,6,5,6,5,5,5,6,5],1)
                               for j in range(1,n+1)]
partial=[k for k,v in entries if v=='部分验证']
assert partial==['1.1','8.4','9.3']
for doc in here.rglob('*.md'):
    for link in re.findall(r'\]\(([^)#]+)',doc.read_text()):
        if '://' not in link:
            assert (doc.parent/link).exists(), (doc.name,link)
files=set()
for line in (here/'SHA256SUMS').read_text().splitlines():
    h,file=line.split('  ',1)
    assert digest(here/file)==h, file
    files.add(file)
assert files=={str(p.relative_to(here)) for p in here.rglob('*') if p.is_file()
              and p.name!='SHA256SUMS' and '__pycache__' not in p.parts}
print(json.dumps(dict(checkedFiles=len(files),items=len(entries),passed=len(entries)-len(partial),
                      partial=partial,pressureLimited=limited,offline=True),ensure_ascii=False))
