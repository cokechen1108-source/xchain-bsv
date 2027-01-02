"""Read-only review of round seven evidence. Does not start a node or download anything."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..round3.summarize import require, read, summarize
from .derive import derive
from .pool_summary import ROOT, calculate

DOC = ROOT/'doc/xchain/PR1-第七轮-20261229'
E = DOC/'evidence'
OLD = DOC.parent/'PR1-第六轮-20261229'/'evidence'


def data(name, root=E):
    return json.loads((root/(name+'.json')).read_text())


def cases(name):
    return {r['case']:r for r in read(E/'chain'/(name+'.jsonl'))}


def identities(daemon):
    info = data('identity')
    current = info['networks']
    require(info['daemon']==daemon and len(info['history'])==12, 'registry')
    known = {net[key] for net in info['history'] for key in ('net','disk')}
    new = {net[key] for net in current.values() for key in ('net','disk')}
    require(len(new)==6 and not known & new,'magic values')
    for key,spec in derive().items():
        net = current[key]
        require(all(net[k]==v for k,v in spec.items()) and net['node_hash']==net['genesis']
                and net['node_header']==spec.get('header',spec.get('unsealed_header')) and
                net['network']==net['default_directory'],key)
    for mode,kind in enumerate(('fast','load')):
        rows=read(E/'peers7'/f'target-{mode}.jsonl')
        def subset(name):
            return [r for r in rows if r['case']==name]
        positive,=subset('positive')
        require(positive['peers_each']==1 and positive['genesis']==current[kind]['genesis'],'same network')
        foreign=subset('foreign')
        require(len(foreign)==len({(r['revision'],r['source']) for r in foreign})==13
                and all(r['disconnected'] and not r['previously_banned'] and r['banned_after']
                        and r['peers']==0 and r['source_net']!=r['target_net']
                        and r['target_net']==current[kind]['net'] for r in foreign),'isolated frames')
        require(sum(r['revision']=='sixth' and r['genesis_in_version'] for r in foreign)==2,'sixth frames')
        require(len(subset('directory'))==2-mode and
                all(r['before']==r['after'] and r['exit']==1 for r in subset('directory')),'old directories')
        if mode==0:
            require(len(subset('closed-unsealed'))==5 and
                    all(r['exit']==1 and r['before']==r['after'] for r in subset('closed-unsealed')),'closed')
    old = data('legacy7/domains')
    require(old['daemon']==daemon and old['passed'] and old['oldAddressPaymentPlanAccepted']
            and old['oldWebProofRejected'] and old['oldXcaiRejected'] and old['unspent']
            and old['rejection']['block']=='pq-signature' and 'pq-signature' in old['rejection']['pool']['message']
            and not old['installed'] and old['stagingCleared'],'v3 signatures and wallet')
    field = data('legacy7/field')
    require(field['passed'] and field['oldArchiveUnchanged'] and not field['newWalletCreated'],'v3 field')


def performance(daemon):
    summary=calculate(E/'pool7')
    require(summary==data('pool7/summary') and summary['daemons']['v4']==daemon,'pool sampling')
    for mode,size in enumerate((1024,8336)):
        for side,label in [('before','fifth'),('after','v4')]:
            rows = read(E/'verify6'/f'{mode}-{side}.jsonl')
            def event(name):
                return [r for r in rows if r['event']==name]
            require(rows[-1]['passed'] and rows[0]['daemon']==summary['daemons'][label],'direct')
            pooled,=event('pool-through-block')
            require(pooled['total']==(3 if side=='before' else 2),'verification count')
            require(len(event('rejected'))==2 and all(r['unchanged'] and r['reason']=='pq-signature'
                    for r in event('rejected')),'bad signature')
            for kind in ('dependent','independent'):
                timed,counted = [[r for r in event(name) if r['kind']==kind][0]
                                 for name in ('full-block-time','full-block-counts')]
                # The two binaries on one network use identical bytes. Different
                # networks require different signatures and block IDs.
                require(timed['block']==counted['block'] and counted['evp']==counted['inputs']==size
                        and timed['connect_total_ms']>0,'per-network block')
                if side=='after':
                    require(counted['threads']>1,'parallel')
            if side=='after':
                require(len(event('cache'))==2 and all(len(r['cases'])==17 for r in event('cache'))
                        and pooled['block']['hit']==1,'cache')
    with TemporaryDirectory() as tmp:
        blocks=summarize(E/'bench',Path(tmp))
    require(blocks==data('bench/summary') and blocks['daemon']==daemon and
            blocks['submitted']==21060 and blocks['blocks']==6 and not any(r['rejected'] for r in blocks['rows']),
            'full blocks')
    for side in ('before','after'):
        current, prior = [read(root/'policy6'/(side+'.jsonl')) for root in (E,OLD)]
        def decisions(rows):
            keys=('case','bytes','outputs','fee_units','pool','reason','accepted','both_agree',
                  'tx_count','selected_count','selected_bytes','peer_agrees','external_block_accepted')
            return [tuple(r.get(k) for k in keys) for r in rows]
        require(decisions(current)==decisions(prior),'policy vs round six')


def regression(daemon):
    require(data('build')['config']==data('build',OLD)['config'],'release')
    sim=data('sim/summary')
    require(sim['node_sha256']==daemon and sim['bits']=='0x1a0290ef' and sim['unsealed_template_matches']
            and sim['checks']==[1024,8336,128] and sim['consistency']==sim['candidate_check']==0
            and data('sim/compare')['matched_bits']==4800 and data('sim/rewards')['from_height_1_delta']==0,
            'startup and rewards')
    subprocess.run([sys.executable,'-B','-m','xchain.round3.check_series',E/'sim'],cwd=ROOT,check=True)
    before,now=[data('chronicle/'+s)['results'] for s in ('before','after')]
    require(now['daemon_sha256']==daemon and len(now['pq'])==64 and now['pq']==before['pq']
            and now['pq']==data('chronicle/eras',OLD)['current']['pq']
            and all(r['chronicle_height']==1 for r in now['params'])
            and sorted(r['coinbase_maturity'] for r in now['maturity'])==[100]*4+[500]*3,
            'script checks')
    require(all(r['block_spend']=='pq-key-lock' and r['unchanged_tip']
                for r in data('chronicle/node')['outputs']),'ordinary outputs')
    startup=data('cpp/startup')
    require(startup['passed'] and startup['startup_byte_exact'] and not startup['production_genesis_solved']
            and startup['daemon_sha256']==daemon and all(sha256((ROOT/'src'/name).read_bytes()).hexdigest()==h
                for name,h in startup['source_sha256'].items()),'time program')
    for name,count in [('genesis',11),('time_identity',5),('pool',8),('clock',6),('time_auth',5),
                       ('identity',6),('compactsize',27),('backup',6),('directory',1),('backup6/field',1)]:
        log=(E/'tests'/(name+'.txt')).read_text()
        require(re.search(rf'^Ran {count} tests? in ',log,re.M) and log.strip().endswith('OK'),name)
    layouts=read(E/'tests/directory.jsonl')
    require(len(layouts)==4 and all(r['unchanged'] and not r['signed'] and
            r['before_sha256']==r['after_sha256'] for r in layouts),'directory snapshots')
    guards=cases('isolation')
    for name in ('missing-expected','bad-expected','no-seal','bench-closed','bench-lan','subnet-first',
                 'subnet-last','narrow-first','narrow-last','chronicle-override','magic-override'):
        require(guards[name]['rejected'] and guards[name]['untouched'],name)
    peers=cases('identity')
    require(peers['same-expected']['connected'] and peers['previous-v3']['disconnected']
            and peers['complete']['daemon']==daemon and peers['absent']['disconnected']
            and peers['different']['disconnected'] and peers['mismatched-expected']['untouched'],'identity')
    cooldown=data('node6/handshake')
    require(cooldown['correct_during_ban_rejected'] and cooldown['post_expiry_handshake']
            and cooldown['ban']['banned_until']-cooldown['ban']['ban_created']==15,'cooldown')
    pool=cases('check_pool')
    require(pool['immature-reward']['block']=='bad-txns-premature-spend-of-coinbase'
            and pool['pool-rewards']['confirmations']==500 and pool['reward-spent']['height']==506
            and pool['complete']['status']=='passed','maturity')
    pay=cases('accept')
    require(pay['over-transaction-budget']['block']=='pq-tx-budget' and
            any('128-inputs' in r.get('cases',{}) for r in read(E/'chain/accept.jsonl'))
            and pay['complete']['status']=='passed' and cases('joint_node')['joint-complete']['passed'],
            'single and joint')
    require([r['wire_version'] for r in read(E/'chain/sdk_node.jsonl') if 'wire_version' in r]==[1]*6
            and data('legacy7/versions')['same_bytes_on_both'] and data('sdk6/networks')['rejected']==54
            and read(E/'credit/acceptance.jsonl')[-1]['passed'],'SDK')
    require(len(read(E/'clock6/window.jsonl'))==7 and all(r['passed'] for r in read(E/'clock6/window.jsonl')),
            'time window')
    wallet=data('wallet/wallet')
    require(len(wallet['events'])==20 and wallet['binaries']['bitcoind']==daemon
            and data('wallet/worker')['seedOnlyImportRejected'] and data('legacy7/workers')['passed'],
            'wallet')
    for name in ('capacity','full-import'):
        result=data('wallet/'+name)
        require(result['signed']==result['verifiedAfterRestore']==result['duplicateBlocked']==5001
                and result['broadcasts']==0 and result['passed'],name)
    trace=data('r8/browser')
    def events(kind):
        return [r for r in trace if r['event']==kind]
    download,=events('download')
    records=events('record-restored')
    require(trace[0]['daemon']==daemon and trace[-1]['passed'] and len(events('approval'))==24
            and events('final')[0]['payment_requests']==2 and not events('negative-package')[0]['payment_requests']
            and not events('rollback')[0]['repeated_payments'] and download['original_sha256']==download['downloaded_sha256']
            and len(records)==5 and all(r['same_txid'] and r['same_bytes'] and
                r['signing_intents']==r['submissions']==1 for r in records),'browser')


def main():
    files={str(p.relative_to(DOC)):sha256(p.read_bytes()).hexdigest() for p in E.rglob('*') if p.is_file()}
    lines=(DOC/'SHA256SUMS').read_text().splitlines()
    require(len(lines)==len(files) and {line[66:]:line[:64] for line in lines}==files,'manifest')
    daemon=data('build')['sha256']['bitcoind']
    identities(daemon)
    performance(daemon)
    regression(daemon)
    print(json.dumps(dict(evidence_verified=len(files),macos=True,linux=None,real_closed_genesis=None,
                          historical_frames=24,cross_network_frames=2,pooled_transactions=93600)))


if __name__=='__main__':
    main()
