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
from .session import PORTS, RATE, record_for, start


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
        self.ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1:(?:39566|39567)/)'),
                       lambda route: route.abort())
        worker = (self.ctx.service_workers or [self.ctx.wait_for_event('serviceworker')])[0]
        self.ext = worker.url.split('/')[2]
        self.page = self.ctx.pages[0]
        wallet = self.ctx.new_page()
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
        self.ctx.on('page', lambda page: self.windows.append(page))
        self.page.on('request', self.count_pay)

    def count_pay(self, req):
        if req.url==self.origin+'/api' and req.method=='POST':
            body = req.post_data_json
            if body.get('step')=='pay':
                self.pay_requests.append(body['action'])

    def ready(self, selector):
        suffix = '[href]' if selector=='download' else ':enabled'
        self.page.wait_for_selector('#'+selector+suffix,state='visible',timeout=45000)

    def photo(self, name, page=None):
        (page or self.page).screenshot(path=self.audit.root/(name+'.png'),full_page=True)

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

    def sign(self, market, step, number):
        before = len(market.history)
        self.begin(step,number)
        # The file can take considerably longer than a new Chrome popup. Measure separately.
        self.page.wait_for_function("""([start,step])=>window.r8Log.slice(start)
          .some(e=>e.step===step && ['approval','error'].includes(e.stage))""",
          arg=[self.before,step],polling=100,timeout=150000)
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
                summary.update(bytes=quote['bytes'],fee=quote['fee'])
        self.photo(self.audit.step+'-popup',p)
        self.audit.add('approval',step=step,role=self.role,order=number,**summary)
        p.click('#approve')
        if not p.is_closed():
            p.wait_for_event('close',timeout=20000)
        self.finish(step,number,prompt=True)
        with market.lock:
            if step=='connect':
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
    buyer.sign(market,'pay',n)
    check(buyer.pay_requests==['intent','submit']*n, 'duplicate or missing payment request')
    buyer.sign(market,'paid',n)
    if n==1:
        seller.sign(market,'deliver',n)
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
        buyer.sign(market,'honest',n)
    else:
        check(market.wrapped is None and 'deliver' not in market.ids,'unexpected delivery')
        buyer.ready('evidence')
        buyer.page.fill('#evidence','合成测试订单已付款，测试卖方未交付文件。仅用于本机演示。')
        buyer.sign(market,'fraud',n)
    buyer.photo(str(n)+'-buyer-complete')
    seller.ready('next')
    seller.photo(str(n)+'-seller-complete')


def exercise(run,market,seller,buyer):
    for actor in (seller,buyer):
        actor.page.goto(actor.origin+'/')
        actor.sign(market,'connect',1)
    seller.sign(market,'identity',1)
    buyer.sign(market,'identity',1)
    order(run,market,seller,buyer,1)
    seller.plain('next',1)
    order(run,market,seller,buyer,2)
    with market.lock:
        synced = market.idx.sync()
        check(not market.halted and not synced['rejected'] and synced['tip']==market.tip and
              market.tip==market.primary('getbestblockhash')==market.replica('getbestblockhash'),
              'node and index tips differ')
        steps = ['identity','identity','catalog','promise','pay','paid','deliver','honest',
                 'catalog','promise','pay','paid','fraud']
        check([r['step'] for r in market.history]==steps and market.paid_attempts=={1,2},
              'unexpected history')
        check(not seller.pay_requests and buyer.pay_requests==['intent','submit']*2,
              'duplicate payments')
        check(len(seller.windows)+len(buyer.windows)==len(steps)+2,'unexpected approval count')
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
                        payment_requests=len(buyer.pay_requests)//2,windows=len(steps)+2,
                        reviews=['honest','fraud'],transactions=market.history,
                        records=synced['records'],two_nodes_agree=True)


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
            with start(args.daemon.resolve(),chain,args.web.resolve(),seller.ext) as market:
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
