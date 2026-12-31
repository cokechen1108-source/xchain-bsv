"""M4, two local Chrome profiles, two fresh M2 nodes. Do not use with real assets."""
from contextlib import ExitStack
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
import argparse
import json
import re
import secrets
import tempfile
import time

from playwright.sync_api import sync_playwright
from ...m2 import sdk as pq
from ...m3 import sdk
from .session import PORTS, RATE, record_for, start, wait_tip
from accept import block


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


def file_hash(path):
    digest = sha256()
    with path.open('rb') as f:
        for data in iter(lambda: f.read(1 << 20), b''):
            digest.update(data)
    return digest.hexdigest()


def millis():
    return time.perf_counter_ns() // 1_000_000


def fixture(root, number):
    path = root / ('synthetic-%d.bin' % number)
    size = 36 * 1024**2 + 137 if number == 1 else 250 * 1024 + 23
    with path.open('xb') as f:
        for offset in range(0, size, 1 << 20):
            f.write(secrets.token_bytes(min(1 << 20, size-offset)))
    return path


class Audit:
    def __init__(self, root):
        self.root = root
        self.events = []
        self.step = 'launch'
        self.start = millis()

    def add(self, event, **data):
        row = dict(event=event, elapsed_ms=millis()-self.start, **data)
        self.events.append(row)
        with (self.root/'events.jsonl').open('a', encoding='utf-8') as f:
            print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=f)
        print(event, data.get('step',''), data.get('role',''), flush=True)


class Profile:
    def __init__(self, browser, stack, root, args, audit, role):
        self.audit, self.role = audit, role
        self.origin = 'http://127.0.0.1:%d' % PORTS[role]
        ext = str(args.extension.resolve(strict=True))
        self.ctx = browser.chromium.launch_persistent_context(
            str(root/role), headless=True, executable_path=str(args.chrome),
            accept_downloads=True, viewport={'width':1280, 'height':900},
            args=['--disable-extensions-except='+ext, '--load-extension='+ext,
                  '--disable-sync', '--disable-background-networking', '--disable-component-update',
                  '--no-first-run', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        stack.callback(self.ctx.close)
        self.ctx.set_default_timeout(20000)
        # Block non-loopback origins only. Keep the real extension and local HTTP sessions.
        self.ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1:(?:39566|39567|39568)/)'),
                       lambda route: route.abort())
        worker = (self.ctx.service_workers or [self.ctx.wait_for_event('serviceworker')])[0]
        self.ext = worker.url.split('/')[2]
        self.page = self.ctx.pages[0]
        self.wallet = wallet = self.ctx.new_page()
        wallet.goto('chrome-extension://'+self.ext+'/wallet.html')
        wallet.wait_for_selector('#enter:enabled')
        password = secrets.token_hex(20)
        wallet.fill('#password',password)
        wallet.fill('#confirm',password)
        wallet.click('#enter')
        wallet.wait_for_selector('#dashboard')
        self.address = wallet.inner_text('#address')
        check(len(pq.members(self.address)) == 1 and not wallet.input_value('#password')
              and not wallet.input_value('#confirm'), 'wallet creation')
        self.windows = []
        self.pay_requests = []
        self.intents = []
        self.submitted = []
        self.ctx.on('page', lambda page: self.windows.append(page))
        self.page.on('request', self.count_pay)

    def count_pay(self, req):
        if req.url==self.origin+'/api' and req.method=='POST':
            body = req.post_data_json
            if body.get('step')=='pay':
                self.pay_requests.append(body['action'])
            if body.get('action')=='intent':
                self.intents.append(body['step'])
            if body.get('action')=='submit':
                tx=body['result']['transaction']
                self.submitted.append((body['step'],tx['txid'],sha256(bytes.fromhex(tx['hex'])).hexdigest()))

    def ready(self, selector):
        suffix = '[href]' if selector=='download' else ':enabled'
        self.page.wait_for_selector('#'+selector+suffix,state='visible',timeout=45000)

    def photo(self, name, page=None):
        (page or self.page).screenshot(path=self.audit.root/(name+'.png'),full_page=True)

    def reload(self, marker, expect, reopen=False):
        self.audit.step = marker
        before = (len(self.windows),list(self.pay_requests))
        if reopen:
            self.page.close()
            self.page = self.ctx.new_page()
            check(self.windows.pop() is self.page,'wrong new tab')
            self.page.on('request',self.count_pay)
            self.page.goto(self.origin+'/')
        else:
            self.page.reload()
        self.ready(expect)
        check(before==(len(self.windows),self.pay_requests),'unexpected prompt after refresh')
        self.audit.add('reopened' if reopen else 'refreshed',role=self.role,step=marker,
                       next_action=expect,automatic_payment_requests=0,automatic_prompts=0)

    def duplicate_tab(self):
        self.audit.step='duplicate-tab'
        before=(len(self.windows),list(self.pay_requests))
        page=self.ctx.new_page()
        check(self.windows.pop() is page,'unexpected tab')
        page.on('request',self.count_pay)
        try:
            page.goto(self.origin+'/')
            page.wait_for_selector('body[data-halted="1"]')
            check('原页面' in page.inner_text('#error') and not page.locator('button:visible').count()
                  and page.is_hidden('#download'),'second tab not locked out')
        finally:
            page.close()
        check(before==(len(self.windows),self.pay_requests),'unexpected prompt from duplicate')
        self.audit.add('duplicate-tab',role=self.role,blocked=True)

    def vault(self, market, expected, pending=None):
        """Observe only necessary metadata, never return keys, IVs or ciphertext."""
        with market.lock:
            order=('pending:' if pending else '')+market.order
            ids=market.ids.copy()
        summary=self.page.evaluate("""({order,ids}) => new Promise((resolve,reject)=>{
            const request=indexedDB.open('r8-order-keys-v1',1)
            request.onsuccess=()=>{
                const db=request.result
                const op=db.transaction('orders').objectStore('orders').get(order)
                op.onsuccess=()=>{
                    const v=op.result
                    db.close()
                    if (!v) return resolve({status:'absent'})
                    const linked=['catalog','promise','pay','paid','deliver'].every(
                        (k,i)=>v.bind.anchor[i+5]===(ids[k]||null))
                    if (v.saved) return resolve({status:'receipt',linked,
                        secrets_removed:Object.keys(v).sort().join(',')==='bind,saved'})
                    resolve({status:'sealed',linked,
                        non_extractable:v.key instanceof CryptoKey && v.key.extractable===false &&
                            v.key.algorithm.name==='AES-GCM',
                        bytes:v.cipher.byteLength})
                }
                op.onerror=()=>reject(op.error)
            }
            request.onerror=()=>reject(request.error)
        })""",{'order':order,'ids':ids})
        check(summary['status']==expected and summary.get('linked',True),'vault state mismatch')
        if expected=='sealed':
            check(summary['non_extractable'] and summary['bytes']>16,'encryption metadata')
            if not pending:
                check(summary['bytes']==(2416 if self.role=='buyer' else 48),'key length')
        if expected=='receipt':
            check(summary['secrets_removed'],'key removal')
        if pending:
            self.audit.add('pending-vault',step=pending,role=self.role,**summary)
        else:
            self.audit.add('vault',role=self.role,**summary)

    def begin(self, step, number):
        self.audit.step = '%d-%s-%s' % (number,self.role,step)
        self.ready(step)
        self.before = self.page.evaluate('()=>window.r8Log.length')
        self.opened = len(self.windows)
        self.started = millis()
        self.page.click('#'+step)
        self.audit.add('clicked',step=step,role=self.role,order=number)

    def finish(self, step, number, expected='done', prompt=False):
        self.page.wait_for_function("""([start,step])=>document.body.dataset.busy==='0' &&
          window.r8Log.slice(start).some(e=>e.step===step && ['done','error'].includes(e.stage))""",
          arg=[self.before,step],polling=100,timeout=120000)
        log = self.page.evaluate("""([start,step])=>window.r8Log.slice(start)
            .filter(e=>e.step===step).map(({step,stage,ms})=>({step,stage,ms}))""",
            [self.before,step])
        check(log[-1]['stage']==expected, step+' unexpected outcome')
        check(len(self.windows)==self.opened+int(prompt),'unexpected window count')
        if prompt:
            stages = [i['stage'] for i in log]
            check(stages.count('approval')==stages.count('approved')==1, 'unexpected signature count')
        self.audit.add('action',step=step,role=self.role,order=number,log=log,
                       elapsed_action_ms=millis()-self.started,expected=expected)

    def plain(self, step, number, expected='done'):
        self.begin(step,number)
        self.finish(step,number,expected)

    def sign(self, market, step, number, button=None, drop=False):
        before = len(market.history)
        button=button or step
        self.begin(button,number)
        if button=='recover':
            self.audit.step+='-'+step
        # The file can take considerably longer than a new Chrome popup. Measure separately.
        self.page.wait_for_function("""([start,step])=>window.r8Log.slice(start)
          .some(e=>e.step===step && ['approval','error'].includes(e.stage))""",
          arg=[self.before,button],polling=100,timeout=150000)
        ready = millis()
        check(self.page.evaluate('document.body.dataset.phase')!='error', 'pre-sign failure')
        if len(self.windows)==self.opened:
            self.ctx.wait_for_event('page',timeout=20000)
        check(len(self.windows)==self.opened+1,'expected exactly one approval')
        p = self.windows[-1]
        p.wait_for_selector('#approve:enabled',timeout=20000)
        visible = millis()
        check(p.url.startswith('chrome-extension://'+self.ext+'/popup.html#'),'extension origin')
        check(p.inner_text('#origin')==self.origin,'website origin')
        rows = p.inner_text('#rows')
        check(self.address in rows,'author missing')
        if button=='recover':
            check(p.inner_text('#caption')=='取回已签原文','not an explicit recovery')
        summary = dict(caption=p.inner_text('#caption'),rows_sha256=sha256(rows.encode()).hexdigest(),
                       origin=self.origin, preparation_ms=ready-self.started, popup_wait_ms=visible-ready)
        if step!='connect':
            with market.lock:
                src = market.sources[self.role].copy()
                price = market.listing['price'] if market.listing else None
                check(src['address']==self.address and
                      src['txid']+' #'+str(src['vout']) in rows, 'source mismatch')
                if step=='pay':
                    dest = market.people['seller']['address']
                    quote = pq.quote(pq.payment(src,dest,price,RATE))
                    check(dest in rows and format(price,',') in rows, 'wrong direct payment')
                else:
                    fields = p.locator('#rows dd').all_text_contents()
                    content = json.loads(fields[3])
                    rec = record_for(step,market.people[self.role],market.listing,market.ids,
                                     price,content.get('evidence_hash'))
                    check(rec['content']==content and rec['namespace']+' · '+rec['type']==fields[1]
                          and (rec['ref'] or '无')==fields[2], 'wrong public statement')
                    quote = sdk.quote_record(src,rec,RATE)
                    check(format(quote['change'],',') in rows,'wrong change')
                check(format(quote['fee'],',') in p.locator('#rows dd').all_text_contents()
                      and format(quote['bytes'],',') in rows, 'fee or size mismatch')
                check('未花费' in rows,'missing independent source check')
                summary.update(bytes=quote['bytes'],fee=quote['fee'])
        self.photo(self.audit.step+'-popup',p)
        self.audit.add('approval',step=step,role=self.role,order=number,**summary)
        p.click('#approve')
        if not p.is_closed():
            p.wait_for_event('close',timeout=20000)
        self.finish(button,number,expected='error' if drop else 'done',prompt=True)
        with market.lock:
            if drop:
                check(len(market.history)==before and not market.halted,'interrupted before submit')
            elif step=='connect':
                check(market.people[self.role]['address']==self.address,'wrong wallet bound')
            else:
                last = market.history[-1]
                check(len(market.history)==before+1 and last['step']==step and last['role']==self.role
                      and last['round']==number and last['fee']==summary['fee']
                      and last['bytes']==summary['bytes'], 'confirmation mismatch')


def broken_package(market,buyer):
    with market.lock:
        before = market.tip, len(market.history), dict(market.ids), market.sources['buyer'].copy()
        packet = market.packet
    corrupt = bytes([packet[0]^1])+packet[1:]
    check(len(corrupt)==len(packet) and sha256(corrupt).digest()!=sha256(packet).digest(),
          'invalid corruption fixture')
    endpoint = buyer.origin+'/download'
    hits = []
    def inject(route):
        hits.append(1)
        route.fulfill(status=200,content_type='application/octet-stream',body=corrupt)
    buyer.page.route(endpoint,inject)
    try:
        buyer.plain('verify',1,'error')
        buyer.page.wait_for_selector('#error:visible')
        buyer.photo('1-buyer-damaged-package-refused')
        check(buyer.page.is_hidden('#pay') and hits==[1] and not buyer.pay_requests,
              'unexpected payment after corrupt download')
        with market.lock:
            check(before==(market.tip,len(market.history),dict(market.ids),market.sources['buyer'])
                  and not market.paid_attempts and not market.primary('getrawmempool')
                  and market.primary('getbestblockhash')==market.replica('getbestblockhash')==market.tip,
                  'negative test must not move funds')
        buyer.audit.add('negative-package',order=1,bytes=len(corrupt),tampered_same_length=True,
                        wallet_prompts=0,payment_requests=0,chain_unchanged=True)
    finally:
        buyer.page.unroute(endpoint,inject)


def reject_mutations(market,actor,step):
    """The real extension must reject changes before a popup or network submit."""
    before=(len(actor.windows),len(actor.intents),len(actor.submitted))
    source=market.sources[actor.role].copy()
    rejected=actor.page.evaluate("""async ({extension,network,source,step})=>{
        const result=[]
        const changes=[{rate:138},{amount:1},{to:source.address},
                       {step:step==='pay'?'paid':'pay'},{source:{...source,value:source.value+1}}]
        for(const change of changes){
            const msg={id:crypto.randomUUID(),op:'recover',network,step,source,...change}
            const answer=await Promise.race([chrome.runtime.sendMessage(extension,msg),
                new Promise(resolve=>setTimeout(()=>resolve(null),5000))])
            if(!answer || answer.ok!==false || answer.result) throw Error('unexpected recovery')
            result.push(answer.code)
        }
        return result
    }""",dict(extension=actor.ext,network=pq.network,source=source,step=step))
    check(rejected==['INVALID']*3+['MISSING']*2 and
          before==(len(actor.windows),len(actor.intents),len(actor.submitted)),
          'changed recovery was not rejected safely')
    actor.audit.add('rejected-recovery',step=step,prompts=0,submissions=0,
                    fields=['rate','amount','to','step','source.value'],codes=rejected)


def interrupted_record(market,actor,step,n):
    """Simulate loss after approval, before any submit request leaves the page."""
    check(step in ('pay','paid','deliver','honest','fraud'),'unexpected interruption')
    start_intents=len(actor.intents)
    start_submitted=len(actor.submitted)
    actor.page.evaluate("""step=>{
        const original=window.fetch.bind(window)
        window.interrupted=[]
        window.fetch=async (path,options)=>{
            if (path==='/api' && options?.method==='POST') {
                const body=JSON.parse(options.body)
                if(body.action==='submit' && body.step===step){
                    const tx=body.result.transaction
                    const bytes=Uint8Array.from(tx.hex.match(/../g),b=>parseInt(b,16))
                    const hash=await crypto.subtle.digest('SHA-256',bytes)
                    window.interrupted.push({txid:tx.txid,sha256:Array.from(new Uint8Array(hash),
                        v=>v.toString(16).padStart(2,'0')).join('')})
                    throw Error('模拟签署完成后、请求发出前断线')
                }
            }
            return original(path,options)
        }
    }""",step)
    actor.sign(market,step,n,drop=True)
    dropped=actor.page.evaluate('window.interrupted')
    check(len(dropped)==1 and step not in market.ids and len(actor.submitted)==start_submitted,
          'unexpected submit before recovery')
    original=dropped[0]
    check('取回已签原文并提交' in actor.page.inner_text('#error'),'missing recovery instructions')
    actor.photo(str(n)+'-'+step+'-interrupted')
    actor.audit.add('deliberate-interruption',step=step,order=n,automatic_retry=False,
                    original_txid=original['txid'],wire_sha256=original['sha256'],submissions=0)
    actor.reload(step+'-recovery','recover',reopen=step in ('pay','fraud'))
    check(actor.page.locator('button:visible').count()==1 and actor.page.is_hidden('#'+step)
          and original['txid'] in actor.page.inner_text('#details'),'resign visible or wrong transaction')
    actor.photo(str(n)+'-'+step+'-pending')
    actor.vault(market,'sealed',pending=step)
    reject_mutations(market,actor,step)
    actor.sign(market,step,n,button='recover')
    actor.vault(market,'absent',pending=step)
    check(market.ids[step]==original['txid'] and actor.intents[start_intents:]==[step] and
          actor.submitted[start_submitted:]==[(step,original['txid'],original['sha256'])],
          'unexpected new intent, submit count or wire bytes')
    actor.audit.add('record-restored',step=step,order=n,original_txid=original['txid'],
                    same_txid=True,same_bytes=True,signing_intents=1,submissions=1,
                    explicit_wallet_confirmation=True)


def rollback(market,seller,buyer):
    """Use a longer competing branch without the second payment."""
    buyer.audit.step='rollback'
    with market.lock:
        before=market.tip
        height=market.height
        payment=market.ids['pay']
        common=next(v['height'] for v in market.history if v['txid']==payment)-1
        check(height-common>=2,'rollback too short')
        tip=market.primary('getblockhash',common)
        for n in range(common+1,height+2):
            tip,raw=block(n,tip,market.locking,tag=b'fork')
            market.primary('submitblock',raw.hex())
        wait_tip((market.primary,market.replica),tip)
        check(all(rpc('gettxout',payment,0,False) is None
                  for rpc in (market.primary,market.replica)),'old payment remains on chain')
        detected=millis()
    for actor in (seller,buyer):
        actor.page.wait_for_selector('body[data-halted="1"]',timeout=10000)
        check('人工核账' in actor.page.inner_text('#stage') and
              '已暂停' in actor.page.inner_text('#chain') and
              not actor.page.inner_text('#status') and
              actor.page.locator('button:visible').count()==0 and
              actor.page.is_hidden('#download'),'rollback did not block actions')
        actor.photo('2-rollback-'+actor.role)
        actor.audit.add('halted',role=actor.role,reason='reorg',observed_ms=millis()-detected)
    check(market.halted and market.rollback and buyer.pay_requests==['intent','submit']*2,
          'rollback state or payment attempts')
    buyer.page.reload()
    buyer.page.wait_for_selector('body[data-halted="1"]',timeout=10000)
    check('人工核账' in buyer.page.inner_text('#stage'),'rollback halt lost on refresh')
    buyer.audit.add('rollback',previous_tip=before,new_tip=tip,detached=height-common,
                    attached=height+1-common,both_halted=True,persisted_on_refresh=True,
                    repeated_payments=0)


def order(root,market,seller,buyer,n):
    original = fixture(root,n)
    file_size = original.stat().st_size
    expected = file_hash(original)
    seller.ready('file')
    seller.page.set_input_files('#file',original)
    title = '本机文件交付验真' if n==1 else '未交付测试样本'
    seller.page.fill('#title',title)
    seller.page.fill('#price','900001')
    seller.sign(market,'catalog',n)
    with market.lock:
        listing = market.listing.copy()
        check(listing['hash']==expected and listing['size']==file_size
              and listing['title']==title and listing['price']==900001
              and listing['cipher']==sha256(market.packet).hexdigest() != expected,
              'published file fingerprint or price')
    seller.audit.add('listing',order=n,bytes=file_size,plaintext_sha256=expected,
                     ciphertext_sha256=listing['cipher'],ciphertext_bytes=len(market.packet))
    seller.sign(market,'promise',n)
    buyer.ready('verify')
    buyer.photo(str(n)+'-before-verification')
    if n==1:
        broken_package(market,buyer)
    buyer.plain('verify',n)
    buyer.ready('pay')
    buyer.photo(str(n)+'-verified-before-payment')
    check(len(buyer.pay_requests)==2*(n-1), 'payment before buyer authorization')
    if n==1:
        interrupted_record(market,buyer,'pay',n)
    else:
        buyer.sign(market,'pay',n)
    check(buyer.pay_requests==['intent','submit']*n, 'duplicate or missing payment request')
    if n==1:
        buyer.reload('after-payment','paid')
        buyer.vault(market,'sealed')
        buyer.duplicate_tab()
        interrupted_record(market,buyer,'paid',n)
        seller.reload('before-delivery','deliver',reopen=True)
        seller.vault(market,'sealed')
        interrupted_record(market,seller,'deliver',n)
        seller.vault(market,'absent')
        buyer.reload('after-delivery','decrypt',reopen=True)
        buyer.vault(market,'sealed')
        buyer.plain('decrypt',n)
        check(buyer.page.is_hidden('#saved') and buyer.page.is_hidden('#honest'),
              'cannot confirm before download')
        buyer.reload('before-saving','decrypt')
        buyer.plain('decrypt',n)
        buyer.ready('download')
        with buyer.page.expect_download(timeout=30000) as download:
            buyer.page.click('#download')
        local = Path(download.value.path())
        actual = file_hash(local)
        check(local.stat().st_size==file_size and actual==expected, 'download fingerprint')
        buyer.audit.add('download',order=n,bytes=file_size,original_sha256=expected,
                        downloaded_sha256=actual,identical=True)
        buyer.photo('1-after-decryption')
        buyer.plain('saved',n)
        buyer.vault(market,'receipt')
        buyer.reload('after-saving','honest')
        check(buyer.page.is_hidden('#decrypt') and not buyer.page.get_attribute('#download','href'),
              'secret unexpectedly available after clearing')
        buyer.photo('1-after-erasure')
        interrupted_record(market,buyer,'honest',n)
    else:
        buyer.sign(market,'paid',n)
        check(market.wrapped is None and 'deliver' not in market.ids,'unexpected delivery')
        buyer.ready('evidence')
        buyer.page.fill('#evidence','合成测试订单已付款，测试卖方未交付文件。仅用于本机演示。')
        interrupted_record(market,buyer,'fraud',n)
    buyer.photo(str(n)+'-buyer-complete')
    seller.ready('next')
    seller.photo(str(n)+'-seller-complete')
    buyer.vault(market,'absent')
    seller.vault(market,'absent')


def exercise(run,market,seller,buyer):
    for actor in (seller,buyer):
        actor.page.goto(actor.origin+'/')
        actor.sign(market,'connect',1)
    with market.lock:
        confirmations = {role:market.replica('gettxout',s['txid'],s['vout'],False)['confirmations']
                         for role,s in market.sources.items()}
        heights = {role:market.height-c+1 for role,c in confirmations.items()}
        check(heights=={'seller':5,'buyer':6} and min(confirmations.values())>=501,
              'unexpected or immature reward')
        buyer.audit.add('funding',height=market.height,sources=heights,confirmations=confirmations)
    seller.sign(market,'identity',1)
    buyer.sign(market,'identity',1)
    first_recipient=market.people['buyer']['public']
    order(run,market,seller,buyer,1)
    seller.plain('next',1)
    for actor in (seller,buyer):
        actor.sign(market,'connect',2)
    seller.sign(market,'identity',2)
    buyer.sign(market,'identity',2)
    check(first_recipient!=market.people['buyer']['public'],'reused order key')
    buyer.audit.add('fresh-order-key',rotated=True)
    order(run,market,seller,buyer,2)
    with market.lock:
        synced = market.idx.sync()
        check(not market.halted and not synced['rejected'] and synced['tip']==market.tip and
              market.tip==market.primary('getbestblockhash')==market.replica('getbestblockhash'),
              'node and index tips differ')
        steps = ['identity','identity','catalog','promise','pay','paid','deliver','honest',
                 'identity','identity','catalog','promise','pay','paid','fraud']
        check([r['step'] for r in market.history]==steps and market.paid_attempts=={1,2},
              'unexpected history')
        check(not seller.pay_requests and buyer.pay_requests==['intent','submit']*2,
              'duplicate payments')
        check(len(seller.windows)+len(buyer.windows)==len(steps)+9,'unexpected approval count')
        check(synced['records']==len(steps)-2,'unexpected record count')
        reviews = market.idx.reviews(seller.address)
        check([v['type'] for v in reviews]==['honest','fraud'], 'credit records')
        for n,v in enumerate(reviews,1):
            r = {e['step']:e['txid'] for e in market.history if e['round']==n}
            check(v['author']==buyer.address and v['txid']==r[v['type']]
                  and v['details']['payment_txid']==r['pay']
                  and v['details']['seller']==seller.address
                  and v['details']['data_hash']==market.idx.get(r['catalog'])['content']['hash'],
                  'review links')
        buyer.audit.add('final',tip=market.tip,height=market.height,
                        payment_requests=len(buyer.pay_requests)//2,windows=len(steps)+9,
                        reviews=['honest','fraud'],transactions=market.history,
                        records=synced['records'],two_nodes_agree=True)
    rollback(market,seller,buyer)


def run(args):
    args.out.mkdir(mode=0o700)
    args.scratch.mkdir(parents=True,exist_ok=True,mode=0o700)
    root = Path(tempfile.mkdtemp(dir=args.scratch,prefix='browser-'))
    audit = Audit(args.out)
    people = []
    try:
        with sync_playwright() as browser, ExitStack() as stack:
            for role in ('seller','buyer'):
                people.append(Profile(browser,stack,root,args,audit,role))
            seller,buyer = people
            check(seller.ext==buyer.ext and seller.address!=buyer.address, 'separate profile identity')
            audit.add('versions',playwright=version('playwright'),
                      chrome=seller.ctx.browser.version if seller.ctx.browser else 'unknown',
                      daemon=file_hash(args.daemon),
                      extension={p.name:file_hash(p) for p in args.extension.iterdir() if p.is_file()},
                      web={p.name:file_hash(p) for p in args.web.iterdir() if p.is_file()})
            chain = root/'chain'
            chain.mkdir(mode=0o700)
            def pair(token):
                for actor in people:
                    check(actor.wallet.url == f'chrome-extension://{actor.ext}/wallet.html', 'wallet context')
                    actor.wallet.evaluate("guardToken=>chrome.storage.session.set({guardToken})", token)

            with start(args.daemon.resolve(),chain,args.web.resolve(),seller.ext,pair=pair) as market:
                try:
                    exercise(root,market,seller,buyer)
                except Exception:
                    for actor in people:
                        try:
                            if actor.page.url.startswith(actor.origin+'/'):
                                actor.photo('stopped-'+actor.role)
                        except Exception:
                            pass
                    raise
    except Exception as exc:
        audit.add('stopped',step=audit.step,error=type(exc).__name__,automatic_retry=False)
        raise
    audit.add('complete',passed=True)
    (args.out/'browser.json').write_text(json.dumps(audit.events,indent=2,ensure_ascii=False)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('daemon','web','extension','chrome','scratch','out'):
        parser.add_argument('--'+name,required=True,type=Path)
    run(parser.parse_args())
