"""Fresh synthetic order. Stop both browsers and both nodes immediately after lock."""
import argparse
from pathlib import Path
import os
import secrets
import tempfile

from durable_ui import ui
from qa import check, now, digest
from pq import Key
from hashlib import sha256


def wait(page,goal):
    page.wait_for_function("s=>[s,'error'].includes(document.body.dataset.state)",arg=goal,timeout=120000)
    check(page.locator('body').get_attribute('data-state')==goal,
          'stopped before '+goal+' '+page.locator('#status').inner_text()[:85])


def sign(app,page,role,button,stage,title,goal):
    t=now()
    page.locator('#'+button).click()
    page.wait_for_function("""s=>document.body.dataset.state==='error'||
                        document.querySelector('[data-stage='+s+']')!==null""",arg=stage,timeout=120000)
    issued=now()
    check(page.locator('body').get_attribute('data-state')!='error','stopped before signing '+page.inner_text('#status')[:90])
    print('prepared',button,'ms',issued-t,flush=True)
    while True:
        pops=[p for p in page.context.pages if p.url.startswith('chrome-extension://'+app.ids[role]+'/popup.html')]
        if pops:
            break
        check(now()-issued<20000,'popup timed out')
        page.wait_for_timeout(60)
    check(len(pops)==1,'ambiguous confirmation')
    popup=pops[0]
    popup.locator('#approve:enabled').wait_for(timeout=15000)
    body=popup.locator('#rows').inner_text()
    check(popup.inner_text('#title')==title and app.sample['sha256'] in body,'approval terms')
    if button in ('lock','claim'):
        check(app.current in body and all(v in body for v in ('10,001','9,701','300','1,000')),
              'unexpected amount or order')
    print('popup',button,'ms',now()-issued,flush=True)
    popup.click('#approve')
    wait(page,goal)


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    for name in ['daemon','chrome','modules']:
        parser.add_argument('--'+name,required=True,type=Path)
    args=parser.parse_args()
    args.smoke=True
    os.environ['XCHAIN_R8_STORE_KEY']=secrets.token_hex(32)
    root=Path(tempfile.mkdtemp(prefix='reopen-')).resolve()/'trial'
    platform=Key()
    fingerprint=sha256(platform.public).hexdigest()
    passwords={k:secrets.token_hex(30) for k in ('seller','buyer')}
    def unlock(app,pages,new):
        for role,site in pages.items():
            dashboard=site.context.new_page()
            dashboard.goto('chrome-extension://'+app.ids[role]+'/wallet.html')
            dashboard.wait_for_function("()=>!document.querySelector('#refresh').disabled && document.querySelector('#state').textContent!=='正在检查钱包'")
            check(('临时' if new else '已锁定') in dashboard.inner_text('#state'),'wrong wallet mode')
            dashboard.fill('#password',passwords[role])
            if new:
                dashboard.fill('#confirm',passwords[role])
            dashboard.click('#submit')
            dashboard.wait_for_selector('#lock:visible',timeout=20000)
            if role=='seller':
                if new:
                    dashboard.fill('#partnerKey',platform.public.hex())
                    dashboard.fill('#fingerprint',fingerprint)
                    dashboard.click('#setPartner')
                    dashboard.wait_for_function("f=>document.querySelector('#partner').textContent===f",arg=fingerprint)
                check(dashboard.inner_text('#partner')==fingerprint,'platform identity changed')
            dashboard.close()
    def create(app,pages):
        unlock(app,pages,True)
        seller,buyer=pages['seller'],pages['buyer']
        seller.fill('#price','10001')
        seller.fill('#rate','300')
        sign(app,seller,'seller','publish','list-ready','卖家签署挂单','listed')
        buyer.click('#join')
        wait(buyer,'joined')
        sign(app,seller,'seller','pack','seal-ready','卖家签署交付条款','packed')
        begin=now()
        buyer.click('#verify')
        wait(buyer,'checked')
        print('checked package ms',now()-begin,flush=True)
        check(not app.counts,'premature request')
        sign(app,buyer,'buyer','lock','sign-request','买家锁款','locked')
        check(app.counts=={'prepare-lock':1,'submit-lock':1},'more than one request')
        print('signed once and stopping both profiles, order host and two nodes',flush=True)
    def resume(app,pages):
        unlock(app,pages,False)
        seller,buyer=pages['seller'],pages['buyer']
        for page,goal in [(seller,'packed'),(buyer,'locked')]:
            page.select_option('#orders',app.current)
            page.click('#resume')
            wait(page,goal)
            check(page.locator('#lock').count()==0 and len(page.context.pages)==1,'duplicate authorization')
        check(app.counts=={'prepare-lock':1,'submit-lock':1},'recovery triggered payment')
        print('PASS both original wallets and locked order restored without resubmission',flush=True)
        sign(app,seller,'seller','claim','sign-request','卖家领取并交付','claim')
        buyer.reload()
        wait(buyer,'buy')
        buyer.select_option('#orders',app.current)
        buyer.click('#resume')
        wait(buyer,'claimed')
        with buyer.expect_download(timeout=90000) as result:
            buyer.click('#open')
            wait(buyer,'download')
        path=result.value.path()
        check(digest(path)==app.sample['sha256'] and path.stat().st_size==app.sample['bytes'],'file mismatch')
        check(app.counts=={'prepare-lock':1,'submit-lock':1,'prepare-claim':1,'submit-claim':1},
              'unexpected payment count')
        print('PASS restored order and verified download',path.stat().st_size,digest(path),flush=True)
    ids=ui(args,root,create)
    check(ids==ui(args,root,resume),'extension changed')


if __name__=='__main__':
    main()
