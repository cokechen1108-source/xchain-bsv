"""Local extensions only. The field RPC is a fixture, never a mined network."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from xchain.m2 import sdk
from xchain.m2.wallet import browser_qa as qa
from xchain.review1.orders.seller import Seller
from xchain.review1.wallet.acceptance import count, message, profile, receipt, refused
from xchain.review1.wallet.relay import relay
from xchain.review2.buyer.browser import seal
from xchain.review2.field.check import Fixture, FIXTURE

check = qa.check


def fill(a, mode, source, seller, amount, expected=None):
    p = a.page
    p.bring_to_front()
    p.select_option('#mode', mode)
    for key, value in dict(txid=source['txid'], vout=source['vout'], value=source['value'],
                           other=seller, amount=amount, rate=1000).items():
        p.fill('#'+key, str(value))
    if expected:
        p.fill('#height',str(expected))


def pair(a, service, source, expected, candidate):
    fill(a,'pair',source,service.owner,10_000_000,expected)
    with a.ctx.expect_page() as popup:
        a.page.click('#review')
    p = popup.value
    p.wait_for_selector('#approve:enabled')
    rows = p.inner_text('#rows')
    check(p.inner_text('#origin') == '钱包内操作' and source['txid'] in rows and
          all(x in rows for x in ['10 至 9,992,365','9,992,366 至 9,992,420','9,992,421',
                                  str(expected+43), str(candidate), service.owner]), 'range before signing')
    with p.expect_event('close'):
        p.click('#approve')
    a.page.wait_for_selector('#result')
    req = json.loads(a.download('#download'))
    check(set(req)=={'pause','lockPlan','refundPlan','buyerRefundShare'} and req['pause']==30
          and req['refundPlan']['locktime']==expected+42, 'refund terms only')
    def prepare(pause):
        return service.prepare(req['lockPlan'],req['refundPlan'],req['buyerRefundShare'],pause=pause)
    response = prepare(req['pause'])
    refused(lambda:prepare(20))
    return response


def bad_amount(a, source, seller):
    start = count(a.page)
    pages = len(a.ctx.pages)
    for amount, near in [(9_992_366,9_992_365),(9_992_420,9_992_421)]:
        fill(a,'cumulative',source,seller,amount)
        a.page.click('#review')
        a.page.wait_for_selector('#feedback:not(:empty)')
        text = a.page.inner_text('#feedback')
        check('找零不足' in text and '最接近的可签金额为 '+str(near) in text
              and a.page.input_value('#amount') == str(amount) and len(a.ctx.pages)==pages
              and count(a.page)==start and a.page.is_hidden('#result'), 'bad amount changed nothing')


def pay(a, service, source):
    fill(a,'cumulative',source,service.owner,20_000)
    part = a.approve(dict(source=source),dashboard=True)
    check(part['transaction'] is None and sdk.verify_share(part['plan'],part['share']), 'buyer share')
    row = service.accept(part['plan'],part['share'],part['message'])
    check(row['pause']==30 and row['highest']==20_000 and row['confirmations']==6, 'seller accepts')
    return row['remaining']


def seller_at(root, seller, rpc):
    ticket = root/'checkpoint'
    ledger = root/'ledger'
    Seller.initialize(ledger,receipt=ticket)
    return Seller(ledger,seller,rpc,pause=20,receipt=ticket)


def request(a, op, source, seller, **terms):
    return message(a.page,'request',request=dict(network=sdk.network,id=secrets.token_hex(12),op=op,
                   source=source,seller=seller,rate=1000,**terms))


def fast(browser, root, ext, seller):
    # Funding from one synthetic reward with independent confirmed outputs.
    from accept import double, keylock, signed_tx
    from testkey import Key
    daemon = Path(os.environ['DAEMON']).resolve(strict=True)
    with qa.node(daemon,root/'node') as rpc, profile(browser,root/'buyer',ext) as a, qa.guard(rpc,a.ext):
        check(not rpc('getconnectioncount') and rpc('getblockhash',0)==sdk.genesis,'local fast only')
        password = secrets.token_hex(24)
        address = a.setup(password)
        script = bytes.fromhex(sdk.lock_hex(address))
        service = seller_at(root,seller,rpc)
        with closing(Key()) as funding:
            lock = keylock(funding)
            for _ in range(qa.FIRST_REWARD+499):
                qa.mine(rpc,lock)
            inputs = [(double(qa.coinbase(qa.FIRST_REWARD,lock)),0,qa.REWARD)]
            value = (qa.REWARD-100_000)//12
            funded = signed_tx(funding,inputs,[(value,script)]*12)
            qa.mine(rpc,script,[funded])
        while rpc('getblockcount')<507:
            qa.mine(rpc,script)
        def source(n):
            return dict(address=address,txid=qa.txid(funded),vout=n,value=value)
        def stopped(answer):
            check(not answer['ok'] and answer['code']=='PAUSED' and '551' in answer['hint'],
                  'explain paused order with earliest height')
        # Hold one valid submission in the pool until block 517. Keep another
        # valid response unsealed to test the buyer at each forbidden height.
        delayed = seal(a,pair(a,service,source(9),508,508))
        original = delayed['transaction']
        delayed_id = relay(rpc,delayed,'lock')
        pending = pair(a,service,source(10),508,508)
        packages, cases = {}, []
        for height in range(508,523):
            check(rpc('getblockcount')+1==height, 'exact candidate')
            accepted = height <= 516
            case = dict(candidate=height, signed=accepted, sealed=accepted, submitted=accepted)
            txs = []
            if accepted:
                packages[height] = package = seal(a,pair(a,service,source(height-508),508,height))
                check(package['pause']==30 and relay(rpc,package,'lock')==package['transaction']['txid'],
                      'successful relay')
                txs.append(bytes.fromhex(package['transaction']['hex']))
            else:
                before = count(a.page)
                stopped(request(a,'pair',source(11),seller.address,amount=10_000_000,expectedHeight=508))
                stopped(message(a.page,'sealRefund',response=pending))
                check(count(a.page)==before,'no journal growth when too late')
                case['unchangedHistory'] = True
                if height==517:
                    check(delayed_id in rpc('getrawmempool'), 'still queued')
                    txs.append(bytes.fromhex(original['hex']))
            qa.mine(rpc,script,txs)
            cases.append(case)
            if height-5 in packages:
                source_coin = packages[height-5]['refund']['plan']['source']
                if height==513:
                    bad_amount(a,source_coin,seller.address)
                remaining = pay(a,service,source_coin)
                check(remaining==551-height, 'remaining exactly')
                cases[height-5-508]['paymentAt'] = height
                cases[height-5-508]['remaining'] = remaining
        child = delayed['refund']['plan']['source']
        start = count(a.page)
        stopped(request(a,'cumulative',child,seller.address,amount=20_000))
        check(service.tick(child)['paused'] and count(a.page)==start,'both paused')
        # The startup setting 20 would allow further payments. The actual
        # order setting 30 stops both sides at tip 522.
        first = packages[508]['refund']['plan']['source']
        stopped(request(a,'cumulative',first,seller.address,amount=50_000))
        check(service.tick(first)['paused'] and count(a.page)==start,'saved order pause used')
        while rpc('getblockcount')<549:
            qa.mine(rpc,script)
        refund = message(a.page,'retrieve',source=child,amount='sealed')['result']
        check(refund==delayed['refund'] and child['txid']==delayed_id==original['txid'],'same original')
        refused(lambda:relay(rpc,refund,'refund'))
        qa.mine(rpc,script)
        refund_id = relay(rpc,refund,'refund')
        qa.mine(rpc,script,[bytes.fromhex(refund['transaction']['hex'])])
        coin = rpc('gettxout',refund_id,0,False)
        check(rpc('getblockcount')==551 and coin['scriptPubKey']['hex']==script.hex()
              and not rpc('gettxout',delayed_id,0,False) and not rpc('getconnectioncount'),
              'real confirmed refund')
        # Hand over the actual multi-order profile. The retired device remains
        # usable for reading the original refund, never for another signature.
        before=count(a.page)
        a.page.click('#handoverToggle')
        a.page.check('#handoverAck')
        complete=a.download('#handover')
        proof=json.loads(a.download('#receipt'))
        state=message(a.page,'state')['result']
        check(state['retired'] and state['readonly'] and state['device']==0, 'device not retired')
        check(not message(a.page,'confirmLatest',**proof,acknowledged=True)['ok'], 'retired device reactivated')
        check(proof['fingerprint'].encode() not in complete, 'credential must remain separate')
        with profile(browser,root/'replacement',ext) as b:
            check(b.setup(password,backup=complete)==address,'transfer identity')
            state=message(b.page,'state')['result']
            check(state['readonly'] and state['recovery']['mode']=='handover' and
                  state['recovery']['gapCount']>=1 and count(b.page)==before,'unsealed retained')
            b.page.fill('#serial',proof['serial'])
            b.page.fill('#fingerprint',proof['fingerprint'])
            b.page.check('#acknowledged')
            b.page.click('#enable')
            b.page.wait_for_selector('#payments')
            b.page.wait_for_selector('#pairAudit > div')
            check(message(b.page,'state')['result']['device']==1 and count(b.page)==before,
                  'transfer changed transaction history')
        return dict(passed=True, realNode=True, peers=0, chrome=a.ctx.browser.version,
                    oldDeviceRetired=True,newGeneration=1,encryptedHistoryAndUnsealedOrders=True,
                    unchangedRecordCount=before,credentialSeparate=True,
                    expected=508, earliest=551, cases=cases, sellerSetting=20, orderPause=30,
                    changedPauseRefused=True, bothPausedAt522=True, delayedLock=delayed_id,
                    delayedQueuedFrom=507, delayedIncludedAt=517, originalRefundConfirmed=551,
                    refundTxid=refund_id, gapVisibleBeforeLock=True, refusedAmounts=[9992366,9992420],
                    nearest=[9992365,9992421], changedAmount=False, generatedOnGap=False)


def field(browser, root, lab, variant, seller):
    check(sdk.network=='xchain-pq-v4' and sdk.genesis==FIXTURE, 'fixture only, no real pin')
    rpc = Fixture()
    ext = str(lab/(variant+'-field'))
    password = secrets.token_hex(24)
    with profile(browser,root/'field',ext) as a, qa.guard(rpc,a.ext,network=sdk.network):
        address = a.setup(password)
        check(address.startswith('xccl1:') and sdk.genesis in a.page.inner_text('#chain'),'field pinned')
        service = seller_at(root,seller,rpc)
        for n in [1,2]:
            src = dict(address=address,txid=f'{n:064x}',vout=0,value=20_000_000)
            rpc.coins[src['txid'],0] = src,550
            for prop,bad in [('network','xchain-pq-fast-v4'),('genesis',f'{2:064x}')]:
                good = getattr(rpc,prop)
                setattr(rpc,prop,bad)
                result = request(a,'pair',src,seller.address,amount=10_000_000,expectedHeight=rpc.height+1)
                check(result==dict(ok=False,code='NODE'), 'wrong node refused')
                setattr(rpc,prop,good)
            expected = rpc.height+1
            package = seal(a,pair(a,service,src,expected,expected))
            txid = relay(rpc,package,'lock')
            child = package['refund']['plan']['source']
            check(child['txid']==txid, 'fixture relay')
            del rpc.coins[src['txid'],0]
            rpc.coins[txid,0] = child,expected
            rpc.height = expected+5
            if n == 1:
                bad_amount(a,child,seller.address)
                pay(a,service,child)
                continue
            refund = message(a.page,'retrieve',source=child,amount='sealed')['result']
            refused(lambda:relay(rpc,refund,'refund'))
            rpc.height = expected+42
            check(relay(rpc,refund,'refund')==refund['transaction']['txid'],'due refund to fixture')
        archive,proof = receipt(a)
        check(proof['network']==sdk.network and proof['genesis']==sdk.genesis,'field receipt')
        chrome = a.ctx.browser.version
    def reject(folder, extension, raw):
        with profile(browser,root/folder,str(extension)) as b:
            b.setup(password,backup=raw,wrong=True)
            check(not message(b.page,'state')['result']['saved'],'no active wallet after wrong backup')
    reject('wrong-network', lab/variant, archive)
    reject('wrong-pin', lab/(variant+'-other'), archive)
    with profile(browser,root/'fast',str(lab/variant)) as b:
        # This browser is fast, while the Python process intentionally stays on the fixture.
        b.page.fill('#confirm',password)
        b.page.fill('#password',password)
        b.page.click('#enter')
        b.page.wait_for_selector('#dashboard')
        fast_backup,fast_proof = receipt(b)
        check(fast_proof['network']=='xchain-pq-fast-v4','fast receipt')
    reject('cross',ext,fast_backup)
    reject('relabeled',ext,json.dumps(dict(json.loads(fast_backup),network=sdk.network)).encode())
    with profile(browser,root/'restored',ext) as b:
        check(b.setup(password,backup=archive)==address,'matching field archive accepted')
    return dict(passed=True, realNode=False, realField='没有数据', rpc='in-memory fixture',
                chrome=chrome, wrongNodeRejected=['network','genesis'], matchingBackupRestored=True,
                crossImportBlocked=['fast to field','field to fast','different field pin','relabeled fast'],
                lockToFixture=2, cumulativeAccepted=20000, prematureRefundBlocked=True,
                dueRefundToFixture=True, gapVisibleAndRejected=True)


if __name__=='__main__':
    lab = Path(os.environ['LAB'])
    variant = os.environ['VARIANT']
    check(variant in ['m2','m4'],'known extension')
    simulated = 'XCHAIN_FIELD_GENESIS' in os.environ
    worker = lab/(variant+'-field' if simulated else variant)/'worker.js'
    wallet = sdk.create_wallet()
    try:
        with TemporaryDirectory(dir=os.environ['TMPDIR']) as temp, qa.sync_playwright() as browser:
            if simulated:
                result = field(browser,Path(temp),lab,variant,wallet)
            else:
                check(sdk.network=='xchain-pq-fast-v4','fast only')
                result = fast(browser,Path(temp),str(lab/variant),wallet)
    finally:
        sdk.destroy_wallet(wallet)
    print(json.dumps(dict(variant=variant, network=sdk.network,
                          worker=sha256(worker.read_bytes()).hexdigest(),**result),indent=2,ensure_ascii=False))
