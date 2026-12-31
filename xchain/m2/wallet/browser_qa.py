"""Isolated M2 wallet QA. Never import a user profile or connect to a live service."""
import argparse
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile
from weakref import WeakSet

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT.parent), str(ROOT/'m1'), str(ROOT/'m2'/'sdk')]
from accept import node, mine, coinbase, txid, FIRST_REWARD, REWARD, check
import sdk
from xchain.pr1.wallet.guard import guard as read_guard

ORIGIN = 'http://127.0.0.1:39566'
OTHER = 'http://127.0.0.1:39567'
events = []
_profiles = WeakSet()
_active_guard = {}


def _pair(profile, token):
    check(profile.page.url == f'chrome-extension://{profile.ext}/wallet.html', 'wallet context')
    profile.page.evaluate("guardToken=>chrome.storage.session.set({guardToken})", token)


@contextmanager
def guard(rpc, extension, *, network=None):
    # Only connect a test profile's own extension page, never its requesting site.
    with read_guard(rpc, extension, network=network) as token:
        for profile in list(_profiles):
            if profile.ext == extension and not profile.page.is_closed():
                _pair(profile, token)
        _active_guard[extension] = token
        try:
            yield
        finally:
            _active_guard.pop(extension, None)


def passed(case, **data):
    events.append(dict(case=case, **data))
    print('OK', case, flush=True)


class Profile:
    def __init__(self, ctx, evidence, extension=None):
        self.ctx, self.evidence = ctx, evidence
        if extension is not None:
            from xchain.review8.wall.launch import extension_id
            self.ext = extension_id(extension)
        else:
            worker = (ctx.service_workers or [ctx.wait_for_event('serviceworker')])[0]
            self.ext = worker.url.split('/')[2]
        self.site = ctx.pages[0]
        self.page = ctx.new_page()
        self.page.goto(f'chrome-extension://{self.ext}/wallet.html')
        self.page.wait_for_selector('#enter:enabled')
        check(self.page.evaluate('chrome.runtime.id') == self.ext, 'extension identity')
        self.origin(ORIGIN)
        _profiles.add(self)
        if self.ext in _active_guard:
            _pair(self, _active_guard[self.ext])

    def origin(self, url):
        self.site.goto(url+'/')
        self.site.evaluate("""([ext,network]) => {
            window.request = q => chrome.runtime.sendMessage(ext, {
                id:crypto.randomUUID(), network, ...q
            });
        }""", [self.ext, sdk.network])

    def setup(self, password, backup=None, unlock=False, wrong=False, legacy=False):
        p = self.page
        if backup:
            p.click('#restore')
            p.set_input_files('#file', dict(name='backup.json', mimeType='application/json', buffer=backup))
        elif not unlock:
            p.fill('#confirm', password)
        p.fill('#password', password)
        p.click('#enter')
        if legacy:
            p.wait_for_selector('#notice')
            text = p.inner_text('#notice')
            check('只含种子' in text and '带签字记录' in text and '完整备份' in text and
                  p.is_hidden('#dashboard') and not p.input_value('#password'), 'legacy backup warning')
            self.immediate(dict(op='connect'), 'LOCKED')
            passed('legacy-seed-only-import-rejected', warning=text, locked=True)
            p.click('#restore')  # Return from the unsuccessful restore to the creation screen.
            return
        if wrong:
            p.wait_for_selector('#notice')
            check('未更改' in p.inner_text('#notice') and p.is_hidden('#dashboard'), 'wrong password')
            return
        p.wait_for_selector('#dashboard')
        self.address = p.inner_text('#address')
        check(len(sdk.members(self.address)) == 1, 'address')
        check(not p.input_value('#password') and not p.input_value('#confirm'), 'clear inputs')
        return self.address

    def download(self, button):
        with self.page.expect_download() as item:
            self.page.click(button)
        return Path(item.value.path()).read_bytes()

    def immediate(self, q, error=None):
        pages = len(self.ctx.pages)
        r = self.site.evaluate('q=>request(q)', q)
        check(len(self.ctx.pages) == pages, 'unexpected approval prompt')
        if error:
            check(r == dict(ok=False, code=error), 'expected '+error)
        else:
            check(r['ok'], r.get('code'))
            return r['result']

    def approve(self, q, screenshot=None, decision='approve', dashboard=False):
        if dashboard:
            self.page.bring_to_front()
            check(self.page.locator('#send').evaluate('(f)=>f.checkValidity()'), 'invalid payment form')
        with self.ctx.expect_page() as popup:
            if dashboard:
                self.page.click('#review')
            else:
                self.site.evaluate("""q=>{
                    window.answer=null;
                    request(q).then(r=>window.answer=r,()=>window.answer={ok:false,code:'UNAVAILABLE'});
                }""", q)
        p = popup.value
        p.wait_for_selector('#approve:enabled')
        check(p.inner_text('#origin') == ('钱包内操作' if dashboard else ORIGIN), 'origin on screen')
        display = p.inner_text('#rows')
        check(self.address in display, 'own address on screen')
        if 'message' in q:
            check(q['message'] in display, 'message on screen')
        if 'source' in q:
            check(q['source']['txid'] in display and '合计手续费' in display, 'payment details')
            if 'to' in q:
                check(q['to'] in display, 'destination on screen')
        if screenshot:
            p.screenshot(path=self.evidence/(screenshot+'.png'), full_page=True)
        if decision == 'close':
            p.close()
        else:
            # The worker sends its response before asynchronously closing the
            # approval window. Finish the previous dialog lifecycle before
            # interacting with a different tab. Never retry a payment request.
            with p.expect_event('close'):
                p.click('#'+decision)
        if dashboard:
            self.page.wait_for_selector('#result')
            check(self.page.is_hidden('#review'), 'save before next payment')
            data = json.loads(self.download('#download'))
            check(self.page.is_visible('#review'), 'can continue after save')
            return data
        self.site.wait_for_function('!!window.answer')
        result = self.site.evaluate('window.answer')
        if decision != 'approve':
            code = 'DENIED' if decision == 'cancel' else 'CLOSED'
            check(result == dict(ok=False, code=code), 'approval refused')
            return
        check(result.get('ok'), result.get('code'))
        return result['result']


def submit(rpc, lock, name, signed, first=None):
    plan, tx, share = signed['plan'], signed['transaction'], signed['share']
    check(sdk.verify_share(plan, share), 'OpenSSL verification of Chrome share')
    shares = [first, share] if first else [share]
    check(tx == sdk.combine(plan, shares), 'same serialization in Chrome and OpenSSL')
    check(rpc('sendrawtransaction', tx['hex']) == tx['txid'], 'broadcast')
    check(tx['txid'] in rpc('getrawmempool'), 'pool')
    block = mine(rpc, lock, [bytes.fromhex(tx['hex'])])
    for i, output in enumerate(plan['outputs']):
        item = rpc('gettxout', tx['txid'], i, False)
        check(item['confirmations'] >= 1 and item['scriptPubKey']['hex'] == sdk.lock_hex(output['address'])
              and Decimal(str(item['value'])) * 100_000_000 == output['value'], 'confirmed output')
    passed(name, txid=tx['txid'], block=block, height=rpc('getblockcount'), bytes=tx['bytes'],
           fee=tx['fee'], rate=plan['rate'], outputs=[out['value'] for out in plan['outputs']])
    return dict(txid=tx['txid'], vout=0, **plan['outputs'][0])


def bad_targets(first, second):
    def checksum(payload):
        body = 'xcft2:' + payload
        return body + sha256(body.encode()).hexdigest()[:8]

    low, high = sorted([first[6:-8], second[6:-8]])
    return ['1BoatSLRHtKNngkdXEeobR76b53LETtpyT', checksum(high + low),
            checksum(low + low), '76a914' + '00' * 20 + '88ac']


def payments(a, b, c, rpc, opened, password, early_backup):
    lock = bytes.fromhex(sdk.lock_hex(a.address))
    for _ in range(FIRST_REWARD + 501):
        mine(rpc, lock)

    def pay(n, to):
        source = dict(address=a.address, value=REWARD, txid=txid(coinbase(n, lock)), vout=0)
        return dict(op='pay', source=source, to=to, amount=900_001, rate=1000)

    direct = pay(FIRST_REWARD, b.address)
    a.immediate(dict(direct, to=a.address), 'INVALID')
    a.immediate(dict(direct, to=b.address[:-1]+'!'), 'INVALID_TARGET')
    for target in bad_targets(a.address, b.address):
        a.immediate(dict(direct, to=target), 'INVALID_TARGET')
        try:
            sdk.payment(direct['source'], target, 1, 1000)
            raise AssertionError('unauthorized payment target')
        except ValueError as exc:
            check('收款目标' in str(exc) or '双签' in str(exc), 'explicit Chinese reason')
    passed('reject-legacy-reversed-duplicate-raw-script-both-wallet-and-sdk', cases=4)
    a.immediate(dict(direct, source=dict(direct['source'], value=REWARD+1)), 'MISMATCH')
    b.immediate(dict(direct, to=a.address, source=dict(direct['source'], address=b.address)), 'MISMATCH')
    a.immediate(dict(direct, source=dict(direct['source'], txid='00'*32)), 'SPENT')
    passed('independent-live-node-rejects-wrong-value-script-and-missing-input-before-prompt')
    a.immediate(dict(direct, source=dict(direct['source'], address=b.address)), 'INVALID')
    a.immediate(dict(direct, rate=0), 'INVALID')
    a.immediate(dict(direct, extra=True), 'INVALID')
    immature = pay(FIRST_REWARD+3,b.address)
    mature = pay(FIRST_REWARD+2,b.address)
    for request,depth in [(immature,499),(mature,500)]:
        coin=rpc('gettxout',request['source']['txid'],0,True)
        check(coin['coinbase'] and coin['confirmations']==depth, 'simulated reward depth')
    a.immediate(immature,'UNCONFIRMED')
    a.approve(mature, decision='cancel')
    passed('reward-depth-499-blocked-500-approval-cancelled',refused=499,allowed=500)
    check(not rpc('getrawmempool'), 'refused payment never sent')
    passed('payment-invalid-address-owner-rate-unknown-field-and-cancel')
    p = a.page
    for field, value in dict(txid=direct['source']['txid'], value=REWARD, to=b.address,
                             amount=direct['amount']).items():
        p.fill('#'+field, str(value))
    try:
        tx = a.approve(direct, 'direct', dashboard=True)
    except Exception:
        diagnostic = dict(case='dashboard-stopped',mempool=len(rpc('getrawmempool')),
                          feedback=p.inner_text('#feedback')[:96],pages=len(a.ctx.pages),
                          result_visible=p.is_visible('#result'))
        (a.evidence/'dashboard-stop.json').write_text(json.dumps(diagnostic,ensure_ascii=False))
        raise
    submit(rpc, lock, 'chrome-dashboard-to-node', tx)
    a.immediate(direct, 'ALREADY_SIGNED')
    passed('duplicate-outpoint-refused')

    # An earlier authenticated V3 snapshot cannot know about later payments.
    # Never rely on the backup alone to prove an outpoint is unspent.
    with opened('prior') as prior:
        check(prior.setup(password, backup=early_backup)==a.address, 'early backup restored')
        prior.immediate(direct, 'SPENT')
    passed('earlier-v3-snapshot-spent-input-independently-refused')

    # A different single-signature destination can spend the confirmed output again.
    change = dict(txid=tx['transaction']['txid'],vout=0,**tx['plan']['outputs'][0])
    single = dict(op='pay', source=change, to=a.address, amount=100000, rate=1000)
    submit(rpc, lock, 'native-single-receive-and-reuse', b.approve(single))

    joint = sdk.joint_address(a.address, b.address)
    funding = a.approve(pay(FIRST_REWARD+1, joint), 'joint')
    src = submit(rpc, lock, 'chrome-fund-joint', funding)
    q = dict(op='split', source=src, rate=1000)
    part = a.approve(q)
    check(part['transaction'] is None and sdk.verify_share(part['plan'], part['share']), 'first signature')
    # Interrupt transmission before any party receives the first share.
    original_digest = sha256(json.dumps(part, sort_keys=True).encode()).digest()
    del part
    archive = a.download('#backup')
    check(json.loads(archive)['version']==3 and src['txid'].encode() not in archive,
          'encrypted signed log')
    with opened('after-fault') as restored:
        check(restored.setup(password, backup=archive)==a.address, 'restore with signing history')
        restored.immediate(q, 'ALREADY_SIGNED')
        restored.immediate(dict(q, rate=2000), 'ALREADY_SIGNED')
        restored.page.click('#history')
        restored.page.wait_for_selector('#saved:visible')
        check(src['txid'] in restored.page.locator('#saved option').first.inner_text(), 'outpoint on screen')
        part = json.loads(restored.download('#retrieve'))
        check(sha256(json.dumps(part,sort_keys=True).encode()).digest()==original_digest and
              sdk.verify_share(part['plan'],part['share']), 'byte-for-byte first share recovery')
    passed('restore-blocks-resigning-and-recovers-identical-first-share-without-rebroadcast')
    b.immediate(dict(q, share=part['share'], rate=2000), 'INVALID')
    b.immediate(dict(q, share=part['share'], op='release', to=b.address), 'INVALID')
    b.approve(dict(q, share=part['share']), decision='cancel')
    check(rpc('gettxout', src['txid'], 0, False) and not rpc('getrawmempool'), 'joint left locked')
    passed('one-share-no-spend-modified-plan-and-refusal')
    both = b.approve(dict(q, share=part['share']), 'split')
    check(both['plan'] == sdk.split(src, q['rate']), 'equal split plan')
    submit(rpc, lock, 'two-chrome-profiles-split', both, part['share'])

    funding = a.approve(pay(FIRST_REWARD+2, sdk.joint_address(a.address, c.address)))
    src = submit(rpc, lock, 'chrome-fund-joint-openssl', funding)
    plan = sdk.release(src, c.address, 1000)
    first = sdk.sign_plan(c, plan)
    q = dict(op='release', source=src, rate=1000, to=c.address, share=first)
    a.immediate(dict(q, to=b.address), 'INVALID')
    a.immediate(dict(q, to=a.address), 'INVALID')
    both = a.approve(q, 'release')
    check(both['plan'] == plan, 'same OpenSSL plan')
    submit(rpc, lock, 'openssl-first-chrome-second-release', both, first)


def run(args):
    args.out.mkdir(mode=0o700)
    run = Path(tempfile.mkdtemp(dir=args.scratch, prefix='isolated-'))
    ext = args.extension.resolve(strict=True)

    @contextmanager
    def opened(name):
        ctx = browser.chromium.launch_persistent_context(
            str(run/name), headless=True, executable_path=str(args.chrome),
            args=['--disable-extensions-except='+str(ext), '--load-extension='+str(ext),
                  '--disable-sync', '--disable-background-networking', '--disable-component-update',
                  '--no-first-run', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        try:
            ctx.set_default_timeout(10000)
            # Two synthetic test sites. The extension still queries the real node via its own bridge.
            ctx.route(re.compile(r'^https?://'), lambda r: (
                r.continue_() if r.request.url == 'http://127.0.0.1:39568/source' else
                r.fulfill(status=200, content_type='text/html',body='<body>Local wallet test</body>')))
            yield Profile(ctx, args.out, ext)
        finally:
            ctx.close()

    password = secrets.token_hex(20)
    with sync_playwright() as browser:
        with opened('new') as original:
            chrome_version = original.ctx.browser.version if original.ctx.browser else 'unknown'
            legacy = sdk.create_wallet()
            try:
                seed_only = json.dumps(sdk.backup_wallet(legacy, password)).encode()
                original.setup(password, backup=seed_only, legacy=True)
            finally:
                sdk.destroy_wallet(legacy)
            address = original.setup(password)
            backup = original.download('#backup')
            receipt = json.loads(original.download('#receipt'))
            empty = json.loads(backup)
            check(receipt['serial'] == '0' and len(receipt['fingerprint']) == 64, 'independent receipt')
            check(empty['version'] == 3 and empty['count'] == 0 and empty['records'] == [] and
                  empty['proof'] and empty['seed'], 'authenticated new wallet')
            original.page.click('#lock')
            original.page.wait_for_selector('#login')
            original.immediate(dict(op='connect'), 'LOCKED')
            original.setup(secrets.token_hex(20), unlock=True, wrong=True)
            check(original.setup(password, unlock=True) == address, 'unlock')
            passed('new-wallet-v3-authenticated-empty-history-lock-wrong-password-unlock')
        with opened('restored') as a, opened('second') as b:
            check(a.setup(password, backup=backup) == address, 'Chrome restore into new profile')
            a.page.wait_for_selector('#readonly')
            check(a.page.is_hidden('#payments') and a.page.is_disabled('#backup'), 'first restore is read-only')
            a.immediate(dict(op='signMessage',message='测试'), 'UNVERIFIED')
            a.page.fill('#serial','0')  # independently observed empty history at export
            a.page.fill('#fingerprint', receipt['fingerprint'])
            a.page.check('#acknowledged')
            a.page.click('#enable')
            a.page.wait_for_selector('#payments')
            passed('fresh-profile-readonly-before-independent-serial-and-fingerprint')
            check(b.setup(secrets.token_hex(20)) != address, 'independent second profile')
            a.page.screenshot(path=args.out/'wallet.png', full_page=True)
            passed('chrome-authenticated-zero-history-restore-and-independent-profiles')
            a.origin('http://127.0.0.1:39568')
            a.immediate(dict(op='connect'), 'INVALID')
            a.origin(ORIGIN)
            a.immediate(dict(op='backup'), 'INVALID')
            a.immediate(dict(op='connect', network='other'), 'INVALID')
            check(a.approve(dict(op='connect')) == dict(address=address), 'address consent')
            message = '本机测试 · 确认签名内容，未授权转账。'
            q = dict(op='signMessage', message=message)
            a.immediate(dict(q, message='\u202e'+message), 'INVALID')
            a.approve(q, decision='cancel')
            a.approve(q, decision='close')
            passed('origin-network-management-hidden-text-denied-and-popup-closed')
            proof = a.approve(q, 'message')
            check(sdk.verify_message(ORIGIN, message, proof) and
                  sdk.public_address(proof['publicKey']) == address, 'OpenSSL verifies Chrome')
            c = sdk.create_wallet()
            try:
                query = dict(op='verifyMessage', message=message, proof=sdk.sign_message(c, ORIGIN, message))
                check(a.immediate(query)['verified'], 'Chrome verifies OpenSSL')
                check(not a.immediate(dict(query, message=message+'!'))['verified'], 'modified message')
                a.origin(OTHER)
                check(not a.immediate(query)['verified'], 'cross-origin replay')
                a.origin(ORIGIN)
                passed('chrome-openssl-bidirectional-messages-tamper-and-replay')
                with node(args.daemon, run/'node') as rpc, guard(rpc, a.ext):
                    payments(a, b, c, rpc, opened, password, backup)
            finally:
                sdk.destroy_wallet(c)
    sources = [ROOT/'m2'/'sdk'/f for f in ('sdk.mjs', 'sdk.py', '_openssl.py')]
    manifest = dict(network=sdk.network, genesis=sdk.genesis, profiles=5, events=events,
                    chrome=chrome_version, playwright=version('playwright'),
                    binaries={f.name:sha256(f.read_bytes()).hexdigest() for f in [args.daemon, *sources]},
                    extension={f.name:sha256(f.read_bytes()).hexdigest() for f in sorted(ext.iterdir())})
    (args.out/'wallet.json').write_text(json.dumps(manifest, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for arg in ('chrome', 'extension', 'daemon', 'scratch', 'out'):
        parser.add_argument('--'+arg, type=Path, required=True)
    run(parser.parse_args())
