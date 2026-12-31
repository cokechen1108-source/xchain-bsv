"""A fresh Chrome profile, synthetic coins, signed file exchange, one fast-v4 process."""
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory

from xchain.m2.wallet import browser_qa as qa
from xchain.m2 import sdk
from xchain.m3 import sdk as records
from xchain.review1.orders.seller import Seller
from .relay import relay
from .seller_console import process

check = qa.check
events = []


def record(case, **data):
    events.append(dict(case=case, **data))
    print('OK', case, flush=True)


def refused(fn):
    try:
        fn()
    except (ValueError, KeyError):
        return
    raise AssertionError('expected refusal')


def digest(raw):
    return sha256(bytes.fromhex(raw)).hexdigest()


@contextmanager
def profile(browser, folder, ext):
    ctx = browser.chromium.launch_persistent_context(
        str(folder), executable_path=os.environ['CHROME'], headless=True,
        args=['--disable-extensions-except='+ext, '--load-extension='+ext, '--disable-sync',
              '--disable-background-networking', '--disable-component-update', '--no-first-run',
              '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
    try:
        ctx.set_default_timeout(12000)
        ctx.route(re.compile(r'^https?://'), lambda r: (
            r.continue_() if r.request.url == 'http://127.0.0.1:39568/source'
            else r.fulfill(status=200, content_type='text/html', body='<body>Local test</body>')))
        yield qa.Profile(ctx, folder)
    finally:
        ctx.close()


def message(p, op, **data):
    return p.evaluate('msg=>chrome.runtime.sendMessage(msg)', dict(op=op, **data))


def count(p):
    return p.evaluate("async()=> (await chrome.storage.local.get('vault')).vault.count")


def receipt(a, *, legacy=False):
    with a.page.expect_download() as item:
        a.page.click('#backup')
    check(item.value.suggested_filename == 'xchain-pq-backup.json', 'neutral filename')
    archive = Path(item.value.path()).read_bytes()
    proof = json.loads(a.download('#receipt'))
    rows = json.loads(archive)
    head = (rows['records'] or [rows['seed']])[-1]
    check(proof['serial'] == str(rows['count']) and
          re.fullmatch('[0-9a-f]{64}', proof['fingerprint']) and
          (proof['fingerprint'] == sha256(head.encode()).hexdigest()) == legacy,
          'separate full receipt')
    return archive, proof


def buyer_form(a, mode, source, seller, amount, height=None):
    p = a.page
    p.select_option('#mode', mode)
    for key, value in dict(txid=source['txid'], vout=0, value=source['value'],
                           other=seller, amount=amount, rate=1000).items():
        p.fill('#'+key, str(value))
    if height:
        p.fill('#height', str(height))
    return a.approve(dict(source=source), dashboard=True)


def check_recovery(browser, root, ext, pwd, archive, proof):
    with profile(browser, root/'restored', ext) as a:
        a.setup(pwd, backup=archive)
        p = a.page
        p.wait_for_selector('#readonly')
        p.fill('#serial', proof['serial'])
        p.check('#acknowledged')
        p.click('#enable')
        check(p.is_hidden('#payments') and
              not message(p,'confirmLatest',serial=proof['serial'],acknowledged=True)['ok'], 'no fingerprint')
        rows = json.loads(archive)
        computed = sha256((rows['records'] or [rows['seed']])[-1].encode()).hexdigest()
        check(message(p,'confirmLatest',serial=proof['serial'],fingerprint=computed,
                      acknowledged=True).get('code') == 'UNVERIFIED', 'self-derived receipt')
        wrong = ('0' if proof['fingerprint'][0] != '0' else '1') + proof['fingerprint'][1:]
        p.fill('#fingerprint', wrong)
        p.click('#enable')
        p.wait_for_selector('#notice')
        check(p.is_hidden('#payments'), 'wrong fingerprint')
        p.fill('#fingerprint', proof['fingerprint'])
        p.click('#enable')
        p.wait_for_selector('#payments')
        record('6.1-3 fresh profile', readOnly=True, serialOnly=False, wrongHead=False, validReceipt=True)
        p.click('#lock')


def dust(a, source, seller, rpc, script):
    p = a.page
    rec = dict(namespace='xchain.credit', type='identity', ref='', content=dict(profile_hash='ab'*32))
    memo_fee = records.quote_record(source, rec, 137)['fee']
    fee = sdk.quote(sdk.payment(source,seller,10000,1000))['fee']
    for change in range(1,10):
        a.immediate(dict(op='pay',source=source,to=seller,amount=change,rate=1000),'DUST')
        tiny = dict(source,value=memo_fee+change)
        refused(lambda: records.quote_record(tiny, rec, 137))
        refused(lambda: records.build_record(None,tiny,rec,137))
    for change in (1,5,9):
        for key, value in dict(txid=source['txid'], value=source['value'], to=seller,
                               amount=source['value']-fee-change).items():
            p.fill('#'+key, str(value))
        p.click('#review')
        p.wait_for_function("document.querySelector('#feedback').innerText.includes('至少 10')")
        check(count(p)==0, 'no journal growth')
    p.fill('#amount',str(source['value']-fee-10))
    tx=a.approve(dict(source=source), dashboard=True)
    qa.submit(rpc, script, 'ten-change', tx)
    check(tx['plan']['outputs'][1]['value']==10, 'minimum confirmed')
    record('5.1-3 dust', tinyChangeRejected=[1,5,9], tinyRecipientsRejected=list(range(1,10)),
           recordChangeAlsoBlocked=True, countBeforeValid=0, inPoolAndMined=True,
           change=10, txid=tx['transaction']['txid'],height=rpc('getblockcount'))


def restore_same(a, archive, pwd):
    p=a.page
    p.click('#lock')
    # Simulate removal of the active bank only. Preserve this profile's local checkpoint.
    p.evaluate("()=>chrome.storage.local.remove('vault')")
    p.reload()
    p.click('#restore')
    p.set_input_files('#file',dict(name='backup.json',mimeType='application/json',buffer=archive))
    p.fill('#password',pwd)
    p.click('#enter')
    p.wait_for_selector('#notice')
    check('早于' in p.inner_text('#notice') and p.is_hidden('#dashboard'), 'same-profile rollback')
    record('6.4 older archive stopped by retained checkpoint')


def run(root,browser,ext,rpc,wallet,control):
    delay=int(os.environ.get('DELAY','0'))
    check(delay in (0,1),'fixed delay')
    pwd = secrets.token_hex(24)
    seller=wallet.address
    independent=root/'independent'
    independent.mkdir(mode=0o700)
    receipt_path=independent/'current.json'
    Seller.initialize(root/'ledger',receipt=receipt_path)
    service=Seller(root/'ledger',wallet,rpc,receipt=receipt_path)
    with profile(browser,root/'original',ext) as a, qa.guard(rpc,a.ext):
        address=a.setup(pwd)
        script=bytes.fromhex(sdk.lock_hex(address))
        record('startup',browser=a.ctx.browser.version,network=rpc('getblockchaininfo')['chain'],
               peers=rpc('getconnectioncount'),genesis=rpc('getblockhash',0),
               worker=sha256((Path(ext)/'worker.js').read_bytes()).hexdigest())
        other=bytes.fromhex(sdk.lock_hex(control.address))
        for height in range(1,qa.FIRST_REWARD+502):
            qa.mine(rpc,other if height==qa.FIRST_REWARD+2 else script)
        def reward(n):
            return dict(address=address,txid=qa.txid(qa.coinbase(qa.FIRST_REWARD+n,script)),
                        vout=0,value=qa.REWARD)
        dust(a,reward(0),seller,rpc,script)
        archive, proof = receipt(a)
        record('6.5 independent receipt',backup='xchain-pq-backup.json',serial=proof['serial'],
               fingerprintChars=len(proof['fingerprint']))
        source=reward(1)
        h=rpc('getblockcount')+1
        req=buyer_form(a,'pair',source,seller,10000000,h)
        check(set(req)=={'lockPlan','refundPlan','buyerRefundShare','pause'} and req['pause']==30 and
              not rpc('getrawmempool') and count(a.page)==7, 'no broadcast or signed parent')
        a.immediate(dict(op='pay',source=source,to=seller,amount=9999000,rate=2000),'ALREADY_SIGNED')
        a.page.reload()
        a.page.wait_for_selector('#dashboard')
        check(json.loads(retrieve(a))==req,'same request after page refresh')
        record('7.3 without seller',pool=0,returnedParent=False,changedFeeResign=False)
        for _ in range(delay):
            qa.mine(rpc,script)
        request_file,receipt_file=root/'request.json',root/'refund.json'
        request_file.write_text(json.dumps(req))
        returned=process(service,'prepare',request_file,receipt_file)
        check(set(returned)=={'refundSaved','lockId'},'seller console redaction')
        reply=json.loads(receipt_file.read_bytes())
        check(receipt_file.stat().st_mode & 0o777 == 0o600,'private receipt')
        src=reply['plan']['source']
        for label in ('sequence','locktime','version','signature','outpoint','wire'):
            bad=deepcopy(reply)
            if label=='signature':
                bad['shares'][1]['signature']='00'*2420
            elif label=='outpoint':
                bad['plan']['source']['txid']='aa'*32
            elif label=='wire':
                bad['transaction']['hex']='00'
            else:
                bad['plan'][label]=dict(sequence=0xffffffff,locktime=0,version=2)[label]
            check(not message(a.page,'sealRefund',response=bad)['ok'] and
                  count(a.page)==7 and not rpc('getrawmempool'),label)
        check(json.loads(retrieve(a))==req,'no parent released on invalid seller reply')
        record('7.4 invalid reply',blocked=['sequence','locktime','version','signature','outpoint','wire'],
               pool=0,unchanged=True)
    with profile(browser,root/'original',ext) as a, qa.guard(rpc,a.ext):
        check(a.setup(pwd,unlock=True)==address,'restart after seller timeout')
        check(json.loads(retrieve(a))==req,'restart preserves request')
        p=a.page
        p.click('#sellerReply summary')
        p.set_input_files('#refundFile',dict(name='refund.json',mimeType='application/json',
                                              buffer=json.dumps(reply).encode()))
        p.click('#seal')
        p.wait_for_selector('#result')
        bundle=json.loads(a.download('#download'))
        check(count(p)==9 and bundle['refund']==reply and not rpc('getrawmempool'), 'durable before release')
        check(json.loads(retrieve(a,'pair'))==bundle,'original sealed bytes')
        p.reload()
        p.wait_for_selector('#dashboard')
        check(json.loads(retrieve(a,'pair'))==bundle,'timeout replay reuses bytes')
    with profile(browser,root/'original',ext) as a, qa.guard(rpc,a.ext):
        a.setup(pwd,unlock=True)
        again=json.loads(retrieve(a,'pair'))
        check(again==bundle and src['txid']==qa.txid(bytes.fromhex(again['transaction']['hex'])),
              'exact parent after restart')
        refused(lambda:relay(rpc,req,'lock'))
        check(relay(rpc,again,'lock')==src['txid'] and src['txid'] in rpc('getrawmempool'),'pool')
        qa.mine(rpc,script,[bytes.fromhex(again['transaction']['hex'])])
        check(rpc('getblockcount')==h+delay, 'lock height')
        record('7.2 restart and timeout',parent=src['txid'],rawSha256=digest(again['transaction']['hex']),
               pageReloadEqual=True,browserRestartEqual=True,rowsBeforeBroadcast=9,expected=h,lockHeight=h+delay)
        for _ in range(5):
            qa.mine(rpc,script)
        p=a.page
        a.immediate(dict(op='release',source=src,to=seller,rate=1000),
                    'INVALID' if os.environ.get('VARIANT')=='m4' else 'ALREADY_SIGNED')
        for amount in (20000,50000):
            part=buyer_form(a,'cumulative',src,seller,amount)
            order_file=root/('partial-'+str(amount)+'.json')
            order_file.write_text(json.dumps(part))
            check(not part['transaction'] and process(service,'accept',order_file)['highest']==amount,
                  'seller accepted only buyer share')
        for who,amt,rate in ((seller,50000,1000),(seller,10000,1000),(address,80000,1000),
                             (seller,80000,2000)):
            result=message(p,'request',request=dict(network=sdk.network,id=secrets.token_hex(12),
                           op='cumulative',source=src,seller=who,amount=amt,rate=rate))
            check(not result['ok'] and count(p)==11,'order mismatch')
        record('4 buyer approvals',popups=2,highest=50000,blocked=['same','lower','seller','rate','release'])
        f=reply['plan']['locktime']+1
        while rpc('getblockcount')<f-2:
            qa.mine(rpc,script)
        refused(lambda:relay(rpc,again,'refund'))
        late=message(p,'request',request=dict(network=sdk.network,id=secrets.token_hex(12),
                     op='cumulative',source=src,seller=seller,amount=80000,rate=1000))
        check(late.get('code')=='PAUSED','late payment stopped')
        qa.mine(rpc,script)
        latest,_=receipt(a)
        p.click('#lock')
        with profile(browser,root/'refund-only',ext) as restored:
            check(restored.setup(pwd,backup=latest)==address,'recovered order owner')
            restored.page.wait_for_selector('#readonly')
            refund=json.loads(retrieve(restored,'sealed'))
            check(count(restored.page)==11 and restored.page.is_hidden('#payments'),'no new signing')
        check(a.setup(pwd,unlock=True)==address,'original profile after read-only recovery')
        refused(lambda:relay(rpc,refund,'lock'))
        check(refund==reply and relay(rpc,refund,'refund')==refund['transaction']['txid'],'refund submission')
        qa.mine(rpc,script,[bytes.fromhex(refund['transaction']['hex'])])
        out=rpc('gettxout',refund['transaction']['txid'],0,False)
        check(rpc('getblockcount')==f==h+43 and out['scriptPubKey']['hex']==script.hex() and
              Decimal(str(out['value']))*100_000_000==refund['plan']['outputs'][0]['value'],'refund at F')
        record('7.1 saved refund at F',H=h+delay,expected=h,F=f,childOnly=True,readOnlyRecovery=True,refund=refund['transaction']['txid'],paidToBuyer=True,
               latePaymentBlocked=True)
        check(service.tick(src)['state']=='REFUNDED','seller sees buyer refund')
        refused(lambda: process(service,'checkout',order_file))
        record('seller file bridge',privateReceipt=True,refundRecognized=True,lateCheckoutStopped=True)
        restore_same(a,archive,pwd)
    check_recovery(browser,root,ext,pwd,archive,proof)


def retrieve(a,op=None):
    a.page.click('#history')
    a.page.wait_for_selector('#saved:visible')
    if op:
        marker='共签锁款' if op=='pair' else '完整退款单'
        label=a.page.locator('#saved option',has_text=marker).first.inner_text()
        a.page.select_option('#saved',label=label)
    return a.download('#retrieve')


def contrast(rpc,buyer,seller):
    lock=bytes.fromhex(sdk.lock_hex(buyer.address))
    source=dict(address=buyer.address,value=qa.REWARD,vout=0,
                txid=qa.txid(qa.coinbase(qa.FIRST_REWARD+2,lock)))
    plan=sdk.payment(source,sdk.joint_address(buyer.address,seller.address),10000000,1000)
    first,second=[sdk.combine(plan,[sdk.sign_plan(buyer,plan)]) for _ in range(2)]
    check(first['txid']!=second['txid'],'randomized control')
    h=rpc('getblockcount')+1
    original=sdk.refund(dict(plan['outputs'][0],txid=first['txid'],vout=0),buyer.address,1000,h)
    orphan=sdk.combine(original,[sdk.sign_plan(k,original) for k in (buyer,seller)])
    qa.mine(rpc,lock,[bytes.fromhex(second['hex'])])
    while rpc('getblockcount')<original['locktime']:
        qa.mine(rpc,lock)
    check(rpc('gettxout',first['txid'],0,False) is None and rpc('gettxout',second['txid'],0,False),
          'only second exists')
    rejection=rpc('sendrawtransaction',orphan['hex'],reject=True)
    check(rejection['code']==-25 and 'Missing inputs' in rejection['message'] and
          orphan['txid'] not in rpc('getrawmempool'),'orphan rejected')
    record('7.5 separate synthetic control',first=first['txid'],second=second['txid'],
           missingOriginal=True,error=str(rejection)[:90])


def main():
    daemon=Path(os.environ['DAEMON']).resolve(strict=True)
    ext=str(Path(os.environ['EXTENSION']).resolve(strict=True))
    wallet,control=sdk.create_wallet(),sdk.create_wallet()
    try:
        with TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp, qa.sync_playwright() as browser:
            root=Path(tmp).resolve()
            with qa.node(daemon,root/'node') as rpc:
                check(rpc('getconnectioncount')==0 and rpc('getblockhash',0)==sdk.genesis,'isolated')
                run(root,browser,ext,rpc,wallet,control)
                contrast(rpc,control,wallet)
                check(not rpc('getconnectioncount'),'no peers')
    finally:
        for key in (wallet,control):
            sdk.destroy_wallet(key)
    result=dict(passed=True,daemon=sha256(daemon.read_bytes()).hexdigest(),events=events)
    target='orders-m4.json' if os.environ.get('VARIANT')=='m4' else 'orders-chrome.json'
    (Path(os.environ['E'])/target).write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':
    main()
