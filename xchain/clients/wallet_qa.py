"""Exercise the actual MV3 extension in disposable Chrome profiles, with two isolated test nodes.

The only web origin is a Playwright-fulfilled blank loopback page. No socket is
opened for it. Role secrets and credentials are generated fresh, never logged.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from tx import GENESIS, NETWORK, address, p2pk, sha
from identity import authenticate, owner_for
from wallet import ROLES, restore
from pq import verify, Key
from tx import lock, Source, Tx, txid
import identity
import localnet as net
from browser_bridge import Bridge
from r8_terms import approval_bytes

def check(value,message):
    if not value:
        raise AssertionError(message)
    print('PASS',message,flush=True)

def token():
    return secrets.token_hex(32)

def submit(page,button):
    page.locator('#'+button).click()
    page.wait_for_function("id=>!document.getElementById(id).disabled",arg=button,timeout=25000)

def sign(page,ctx,q,approve=True):
    msg=dict(order=q['order'],op='sign',quote=q)
    page.evaluate('m=>{window.result=null;window.request(m).then(r=>window.result=r)}',msg)
    for _ in range(160):
        pops=[p for p in ctx.pages if '/popup.html#' in p.url]
        if pops:break
        if page.evaluate('window.result!==null'):break
        page.wait_for_timeout(50)
    check(len(pops)==1,'one extension confirmation')
    pop=pops[0]
    pop.locator('#approve:enabled').wait_for(timeout=10000)
    rows=pop.locator('#rows').inner_text()
    values=[q['amount']] if q['action']=='refund' else [q['amount'],*q['payouts']]
    check(all(f'{n:,}' in rows for n in values),'reviewed price and applicable payouts')
    pop.locator('#approve' if approve else '#cancel').click()
    page.wait_for_function('window.result!==null')
    return page.evaluate('window.result')

def download(page,locator):
    with page.expect_download(timeout=8000) as receipt:
        locator.click()
    return receipt.value.path().read_bytes()

def setup(page,password):
    for control in ['password','confirm']:page.fill('#'+control,password)
    submit(page,'submit')
    check(page.is_visible('#lock'),'encrypted save')

def refund_order(ctx,page,bridge,platform):
    buyer=ctx.new_page()
    buyer.goto('http://127.0.0.1:39467/')
    buyer.evaluate("""({e,genesis,network})=>{
        window.request=m=>chrome.runtime.sendMessage(e,{...m,genesis,network,id:crypto.randomUUID().replaceAll('-','')})
    }""",dict(e=page.url.split('/')[2],genesis=GENESIS,network=NETWORK))
    oid=token()
    buyer_key=buyer.evaluate('m=>request(m)',dict(op='key',order=oid))['result']['publicKey']
    merchant=Key()
    q=dict(order=oid,network=NETWORK,fileHash=token(),secretHash=token(),packageHash=token(),
        sellerKey=Key().public.hex(),buyerKey=buyer_key,platformKey=platform.hex(),
        payeeKey=merchant.public.hex(),publicKey=buyer_key,amount=123456,payouts=[86420,37036],fee=1000)
    q.update(listingApproval=merchant.sign(approval_bytes(q)).hex(),orderApproval=merchant.sign(approval_bytes(q,q,q)).hex())
    wires=[]
    for action in ('lock','refund'):
        q['action']=action
        if action=='refund':
            bridge.handle('advance',q)
            q['tip']=bridge.height()
        quote=bridge.handle('prepare',q)
        response=sign(buyer,ctx,quote)
        check(response['ok'],'authorized '+action)
        result=bridge.handle('submit',dict(quote,signature=response['result']['signature']))
        if action=='lock':q['lock']=result
        raw=bytes.fromhex(bridge.peer('getblock',result['blockHash'],0))
        wire=raw[81+len(net.coinbase(result['height'],bridge.reward)):]
        check(txid(wire)==result['txid'],'peer validated '+action)
        wires.append(wire)
    check(bridge.handle('status',q)['state']=='refunded','refund confirmed')
    return wires

def claim_order(ctx,site,bridge,listing,listing_signature):
    # Independent test buyer. The seller and platform retain their own browser profiles.
    buyer=Key()
    secret=secrets.token_bytes(32)
    q=dict(listing,action='authorize',packageHash=token(),secretHash=sha(secret).hex(),
           listingApproval=listing_signature,buyerKey=buyer.public.hex())
    approved=sign(site,ctx,q)
    check(approved['ok'],'seller authorizes existing listing after restart')
    q.update(action='lock',orderApproval=approved['result']['signature'],publicKey=buyer.public.hex())
    lock_quote=bridge.handle('prepare',q)
    q['lock']=bridge.handle('submit',dict(lock_quote,signature=buyer.sign(bytes.fromhex(lock_quote['digest'])).hex()))
    q.update(action='claim',publicKey=q['sellerKey'],secret=secret.hex())
    bridge.handle('advance',q)
    q['tip']=bridge.height()
    claim=dict(bridge.handle('prepare',q),secret=secret.hex())
    consent=sign(site,ctx,claim)
    check(consent['ok'],'seller approves claim in extension')
    result=bridge.handle('submit',dict(claim,signature=consent['result']['signature']))
    block=bytes.fromhex(bridge.peer('getblock',result['blockHash'],0))
    wire=block[81+len(net.coinbase(result['height'],bridge.reward)):]
    check(txid(wire)==result['txid'] and bridge.handle('status',q)['state']=='claimed','peer verified claim payout')
    return wire

def include(bridge,wire):
    tid=txid(wire)
    check(bridge.node('sendrawtransaction',wire.hex())==tid,'mempool accepted transfer')
    bridge.mine(tx=wire)
    check(bridge.peer('gettxout',tid,0) is not None,'peer verified output')
    return tid

def transfer(page,bridge,wire,index,target,amount):
    for field,value in dict(previous=wire.hex(),index=index,payExpiry=280,recipient=address(p2pk(target)),value=amount).items():
        page.fill('#'+field,str(value))
    submit(page,'review')
    check(page.is_visible('#draft') and txid(wire) in page.inner_text('#details'),'verified previous output')
    submit(page,'confirmPayment')
    raw=bytes.fromhex(download(page,page.locator('#receipt a')).decode())
    tid=include(bridge,raw)
    dest=bridge.peer('gettxout',tid,0)
    check(round(dest['value']*100000000)==amount and dest['scriptPubKey']['hex']==lock(p2pk(target)).hex() and
        bridge.peer('gettxout',txid(wire),index) is None,'recipient, amount and consumed UTXO')
    print('txid',tid,flush=True)
    for field,val in dict(previous=wire.hex(),index=index,payExpiry=280,recipient=address(p2pk(target)),value=amount).items():
        page.fill('#'+field,str(val))
    submit(page,'review')
    check(not page.is_visible('#draft'),'spent source cannot reach a second confirmation')

def anchor(bridge,desc,payer):
    funding=p2pk(payer.public)
    source=Source(txid(net.coinbase(1,lock(funding))),0,5000000000,funding)
    redeem=identity.account_redeem(desc['doc']['body']['fields']['lock'])
    script=bytes.fromhex(desc['script'])
    tx=Tx([source],[(100000,lock(redeem)),
        (source.value-101000,lock(funding))],180,script[7:])
    wire=tx.signed(payer)
    tid=include(bridge,wire)
    for node in (bridge.node,bridge.peer):
        view=identity.Index().supply(desc['doc'])
        identity.sync(view,node)
        check(view.receipts[tid]=='register' and desc['owner'] in view.state['accounts'],'node index accepts signed wallet registration')
    return wire

def run(base,chrome,modules,daemon):
    run=Path(tempfile.mkdtemp(dir=base,prefix='wallet-check-'))
    ext=run/'wallet'
    subprocess.run(['node',str(ROOT/'build.mjs'),str(modules),str(ext),GENESIS,'node'],check=True)
    print('worker-sha256',sha256((ext/'worker.js').read_bytes()).hexdigest())
    pw=token()
    rolepw=[token() for _ in ROLES]
    payer=Key()
    source=txid(net.coinbase(1,lock(p2pk(payer.public))))+':0'
    partner_pw=token()
    @contextmanager
    def opened(name):
        context=browser.chromium.launch_persistent_context(str(run/name),headless=True,executable_path=str(chrome),
            args=['--disable-extensions-except='+str(ext),'--load-extension='+str(ext),'--disable-sync',
              '--disable-background-networking','--disable-component-update','--no-first-run',
              '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        try:
            context.route('http**://**/*',lambda r:r.fulfill(status=200,content_type='text/html',body='<body>Test</body>'))
            worker=(context.service_workers or [context.wait_for_event('serviceworker',timeout=16000)])[0]
            site=context.pages[0]
            site.goto('http://127.0.0.1:39466/')
            site.evaluate("""({e,genesis,network})=>{
                window.request=m=>chrome.runtime.sendMessage(e,{...m,genesis,network,id:crypto.randomUUID().replaceAll('-','')})
            }""",dict(e=worker.url.split('/')[2],genesis=GENESIS,network=NETWORK))
            with context.expect_page(timeout=8000) as dashboard:
                check(site.evaluate("async()=> (await request({op:'openWallet'})).ok"),'open extension dashboard')
            page=dashboard.value
            page.wait_for_selector('#submit:enabled',timeout=16000)
            page.wait_for_function("!document.querySelector('#refresh').disabled && document.querySelector('#state').textContent!=='正在检查钱包'")
            yield context,site,page
        finally:context.close()
    with sync_playwright() as browser, Bridge(daemon,run/'dual') as bridge:
        bridge.mine(lock(p2pk(payer.public)))
        with opened('platform') as (_,_,page):
            setup(page,partner_pw)
            platform=bytes.fromhex(page.input_value('#publicKey'))
        with opened('first') as (ctx,site,page):
            check('临时' in page.inner_text('#state'),'new temporary profile')
            check(not site.evaluate("async()=> (await request({op:'backup'})).ok"),'site denied access to wallet management')
            ident=page.inner_text('#id')
            setup(page,pw)
            page.fill('#partnerKey',platform.hex())
            page.fill('#fingerprint',sha(platform).hex())
            submit(page,'setPartner')
            check(page.inner_text('#partner')==sha(platform).hex(),'separate platform identity')
            page.fill('#source',source)
            page.fill('#expiry','180')
            for control,password in zip(('daily','spare','rekey'),rolepw):page.fill('#'+control,password)
            submit(page,'register')
            check(page.locator('#files a').count()==4,'independent registration and three backup links')
            files=[]
            for i in range(4):
                with page.expect_download(timeout=6000) as rolefile:
                    page.locator('#files a').nth(i).click()
                files.append(rolefile.value.path().read_bytes())
            desc=json.loads(bytes(files[0]))
            kind,fields,signed=authenticate(bytes.fromhex(desc['script']),desc['doc'],[source],120)
            check(kind=='register' and owner_for(fields,signed)==desc['owner'],'XCAI independent proof and anchor')
            keys=[restore(bytes(blob),role,password.encode(),bytes.fromhex(signed[role]))
                  for role,password,blob in zip(ROLES,rolepw,files[1:])]
            check([sha(k.public).hex() for k in keys]==[signed[r] for r in ROLES],'Python restoration of all role envelopes')
            check(ident==signed['daily'] and address(p2pk(keys[0].public))==page.inner_text('#address'),'wallet address and daily identity')
            order=token()
            keymsg=dict(op='key',order=order)
            result=site.evaluate('m=>request(m)',keymsg)['result']
            check(result['payeeKey']==keys[0].public.hex() and result['platformKey']==platform.hex(),'separate payout identities')
            q=dict(network=NETWORK,genesis=GENESIS,order=order,action='publish',sellerKey=result['publicKey'],
                payeeKey=result['payeeKey'],platformKey=result['platformKey'],amount=123456,
                payouts=[86420,37036],fee=1000,fileHash=token())
            wrong=dict(q,payouts=[2,123454])
            check(not site.evaluate('m=>request(m)',dict(order=order,op='sign',quote=wrong))['ok'],'reject excessive platform share')
            ack=sign(site,ctx,q)
            msg=json.dumps(['xchain-local-v2/offer/1',GENESIS,'publish',q['fileHash'],order,q['sellerKey'],
                q['payeeKey'],q['platformKey'],q['amount'],*q['payouts'],1000,6,36,37],separators=(',',':')).encode()
            check(ack['ok'] and verify(keys[0].public,msg,bytes.fromhex(ack['result']['signature'])),'independent approval signature')
            submit(page,'refresh')
            check('挂单' in page.inner_text('#orders'),'signed order history')
            change,refund=refund_order(ctx,page,bridge,platform)
            anchor(bridge,desc,payer)
            archive=download(page,page.locator('#backup'))
            obj=json.loads(archive)
            check(set(obj)=={'meta','ciphertext','nonce'} and all(v.encode() not in archive for v in [pw,order,*rolepw]),'opaque wallet export')
            submit(page,'lock')
            check(not page.is_visible('#account') and not site.evaluate('m=>request(m)',keymsg)['ok'],'manual lock denies key lookup')
            page.fill('#password',token())
            submit(page,'submit')
            check(not page.is_visible('#account'),'reject incorrect password')
        with opened('first') as (ctx,site,page):
            check('已锁定' in page.inner_text('#state'),'restart locked')
            page.fill('#password',pw)
            submit(page,'submit')
            check(page.inner_text('#id')==ident and site.evaluate('m=>request(m)',keymsg)['result']==result,'restart retains account and order keys')
            check(not site.evaluate('m=>request(m)',dict(order=order,op='sign',quote=q))['ok'],'durable duplicate guard')
            submit(page,'reexport')
            check([download(page,link) for link in page.locator('#files a').all()]==files,'identical encrypted identity exports after restart')
            transfer(page,bridge,change,1,payer.public,5000)
            check(True,'buyer spent change after refund and browser restart')
            claim_wire=claim_order(ctx,site,bridge,q,ack['result']['signature'])
            transfer(page,bridge,claim_wire,0,payer.public,q['payouts'][0]-1000)
            check(True,'seller spent its claimed payout')
        with opened('second') as (_,site,page):
            def recover(raw):
                page.set_input_files('#file',dict(name='wallet.xcw',mimeType='application/octet-stream',buffer=raw))
                page.fill('#recoverPassword',pw)
                submit(page,'restore')
            obj['meta'][3]=token()
            recover(json.dumps(obj).encode())
            check('临时' in page.inner_text('#state'),'reject foreign chain')
            obj=json.loads(archive)
            obj['ciphertext']=('0' if obj['ciphertext'][0]!='0' else '1')+obj['ciphertext'][1:]
            recover(json.dumps(obj).encode())
            check('临时' in page.inner_text('#state'),'reject damaged archive')
            recover(archive)
            check(page.inner_text('#id')==ident and '恢复只读' in page.inner_text('#orders'),'restore to new profile')
            check(not site.evaluate('m=>request(m)',dict(order=order,op='sign',quote=q))['ok'],'restored orders frozen')
            check(site.evaluate('m=>request(m)',dict(op='key',order=token()))['ok'],'restored wallet accepts new orders')
            transfer(page,bridge,refund,0,payer.public,122456)
            check(True,'restored buyer spent refund after closed order')
        with opened('platform') as (_,_,page):
            page.fill('#password',partner_pw)
            submit(page,'submit')
            transfer(page,bridge,claim_wire,1,payer.public,q['payouts'][1]-1000)
            check(True,'independent platform spent its actual commission')
        check(bridge.node('getbestblockhash')==bridge.peer('getbestblockhash'),'nodes agree after all spends')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for arg in ('scratch','chrome','modules','daemon'):p.add_argument('--'+arg,type=Path,required=True)
    args=p.parse_args()
    run(args.scratch.resolve(strict=True),args.chrome.resolve(strict=True),args.modules.resolve(strict=True),args.daemon.resolve(strict=True))
