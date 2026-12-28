"""Pre-payment recovery checks. Only non-payment offer approvals are ever clicked."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from qa import ROOT, PORTS, GENESIS, check, sync_playwright, LocalHost
sys.path.insert(0, str(ROOT.parent))
from mock_bridge import Mock


def wait(page, goal):
    page.wait_for_function('g=>[g,"error"].includes(document.body.dataset.state)', arg=goal, timeout=30000)
    check(page.locator('body').get_attribute('data-state')==goal, 'stopped before '+goal)


def run(work, result):
    binary=Path(os.environ['CHROME_TEST']).resolve(strict=True)
    modules=Path(os.environ['NODE_MODULES']).resolve(strict=True)
    ext=work/'extension'
    subprocess.run(['node',str(ROOT/'build.mjs'),str(modules),str(ext),GENESIS,'mock'],check=True)
    contexts={}
    pages={}
    with LocalHost(Mock(),'mock').serve() as app, sync_playwright() as pw, contextlib.ExitStack() as stack:
        app.extension=ext
        app.sample=dict(name='resume.bin', bytes=1024**2, sha256=hashlib.sha256(bytes(range(256))*4096).hexdigest())
        for role,port in PORTS.items():
            ctx=pw.chromium.launch_persistent_context(str(work/(role+'-profile')),executable_path=str(binary),
                headless=True,accept_downloads=False,locale='zh-CN',viewport={'width':800,'height':950},
                args=['--disable-extensions-except='+str(ext),'--load-extension='+str(ext),
                      '--disable-background-networking','--no-first-run','--disable-sync','--no-default-browser-check',
                      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--disable-component-update'])
            stack.callback(ctx.close)
            contexts[role]=ctx
            local='http://127.0.0.1:%d/'%port
            def restrict(origin):
                return lambda route:route.continue_() if route.request.url.startswith(origin) else route.abort()
            ctx.route('http**://**/*',restrict(local))
            worker=(ctx.service_workers or [ctx.wait_for_event('serviceworker',timeout=18000)])[0]
            app.ids[role]=worker.url.split('/')[2]
            pages[role]=ctx.pages[0]
            pages[role].goto(local)
            wait(pages[role],'sell' if role=='seller' else 'buy')

        def recover(role, state):
            page=pages[role]
            page.reload()
            wait(page,'sell' if role=='seller' else 'buy')
            page.locator('#orders').select_option(app.current)
            page.locator('#resume').click()
            wait(page,state)
            check(app.current in page.locator('#details').inner_text(),'wrong order')
            check(not app.counts and len(contexts[role].pages)==1,'unexpected payment or popup')
            result['checks'].append([role,state])

        seller,buyer=pages['seller'],pages['buyer']
        with contexts['seller'].expect_page(timeout=15000) as wallet:
            seller.locator('#wallet').click()
        panel=wallet.value
        panel.wait_for_url('chrome-extension://'+app.ids['seller']+'/wallet.html')
        panel.locator('#account').wait_for(state='visible',timeout=12000)
        panel.close()
        result['checks'].append(['seller','wallet-opened'])
        seller.locator('#price').fill('9999')
        check(seller.locator('#publish').is_disabled(),'underpriced listing enabled')
        seller.locator('#price').fill('25001')
        seller.locator('#rate').fill('125')
        check(seller.locator('#commission').inner_text()=='312','wrong rounding')
        result['checks'].append(['seller','price-checked'])

        def approve(button,title,state):
            with contexts['seller'].expect_page(timeout=15000) as win:
                seller.locator('#'+button).click()
            popup=win.value
            popup.wait_for_url('chrome-extension://'+app.ids['seller']+'/popup.html#*')
            popup.locator('#approve:enabled').wait_for(timeout=10000)
            check(popup.locator('#title').inner_text()==title,'unexpected popup')
            rows=popup.locator('#rows').inner_text()
            check('25,001' in rows and '24,689' in rows and '312' in rows and app.sample['sha256'] in rows,
                  'offer terms not bound')
            popup.locator('#approve').click()
            wait(seller,state)
            result['checks'].append(['seller',button])

        approve('publish','卖家签署挂单','listed')
        buyer.locator('#refresh').click()
        buyer.locator('#orders').select_option(app.current)
        buyer.locator('#join').click()
        wait(buyer,'joined')
        recover('seller','reselect')
        recover('buyer','joined')
        approve('pack','卖家签署交付条款','packed')
        recover('buyer','checked')
        check(buyer.locator('#lock').count()==1,'missing manual lock option')
        # Inject only a pending state. Do not request a payment or create any transaction.
        with app.lock:
            app.orders[app.current]['pending']=('lock','simulation-only')
        for role in ('seller','buyer'):
            recover(role,'pending-review')
            check(not pages[role].locator('#actions button').count(),'pending order not frozen')
        buyer.screenshot(path=work/'pending-review.png',full_page=True)
        check(not app.errors and not app.counts and not app.bridge.locks,'unexpected transaction')
        result.update(passed=True,paymentRequests=0,transactions=0)


if __name__=='__main__':
    os.umask(0o077)
    work=Path(tempfile.mkdtemp(prefix='r8-session-',dir=Path(os.environ['CLIENT_RUNS']).resolve(strict=True)))
    result=dict(passed=False,mode='mock',checks=[])
    print('Evidence directory',work,flush=True)
    try:
        run(work,result)
    finally:
        (work/'report.json').write_text(json.dumps(result,indent=2))
    print('PASS R8 pre-payment recovery')
