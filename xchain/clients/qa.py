#!/usr/bin/env python3
"""Playwright verification in two brand-new Chrome for Testing profiles. No payment retries."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback

from playwright.sync_api import sync_playwright
from local_host import LocalHost, PORTS, GENESIS

ROOT=Path(__file__).resolve().parent

def check(ok,label):
    if not ok: raise AssertionError(label)

def now():
    return round(time.monotonic()*1000)

def digest(path):
    sha=hashlib.sha256()
    with path.open('rb') as f:
        for buf in iter(lambda:f.read(1024*1024),b''):
            sha.update(buf)
    return sha.hexdigest()

def manual_trial(pages,contexts,app,sample,expected,smoke,record):
    app.sample={'sha256':expected,'name':sample.name,'bytes':sample.stat().st_size}
    for role,port in PORTS.items():
        page=pages[role]
        page.goto('http://127.0.0.1:%d/'%port)
        goal='sell' if role=='seller' else 'buy'
        page.wait_for_function('g=>document.body.dataset.state===g',arg=goal,timeout=30000)
        check(not page.locator('input[type=file]').count(),'manual session may only generate synthetic files')
    check(not app.counts,'manual startup must not create payment requests')
    record('manual-ready',bytes=sample.stat().st_size,requests=0,smoke=smoke)
    if smoke: return
    print('卖家窗口点击“核对并上架”，买家下单后，由卖家准备密文。买家验包后逐次确认签字。',flush=True)
    print('刷新后可选择原订单继续。关闭任一交易页或按 Ctrl+C 结束本次服务，订单不能跨服务恢复。',flush=True)
    # Never invoke a button, file picker or signature from this path.
    while not any(page.is_closed() for page in pages.values()):
        try:
            pages['seller'].wait_for_timeout(250)
        except Exception:
            if any(page.is_closed() for page in pages.values()): break
            raise
    record('manual-finished')

def main():
    p=argparse.ArgumentParser()
    for arg in ('node-source','modules','scratch','chrome'):
        p.add_argument('--'+arg,type=Path,required=True)
    p.add_argument('--mode',choices=('mock','node'),required=True)
    p.add_argument('--daemon',type=Path)
    modes=p.add_mutually_exclusive_group()
    modes.add_argument('--manual',action='store_true',help='Open two test windows. Never confirm or sign automatically.')
    modes.add_argument('--manual-smoke',action='store_true',help='Check a manual startup headlessly and stop before any order.')
    p.add_argument('--size-mib',type=int,default=33,choices=range(1,65))
    args=p.parse_args()
    manual=args.manual or args.manual_smoke
    if manual and args.mode!='node':
        p.error('manual mode requires the isolated node backend')
    os.umask(0o077)
    if manual:
        def terminate(*_): raise KeyboardInterrupt()
        signal.signal(signal.SIGTERM,terminate)
    sys.path.insert(0,str(args.node_source.resolve(strict=True)))
    if args.mode=='mock':
        from mock_bridge import Mock
        get_bridge=lambda:contextlib.nullcontext(Mock())
    else:
        from browser_bridge import Bridge
        check(args.daemon and args.daemon.is_file(),'need local daemon')
        get_bridge=lambda:Bridge(args.daemon.resolve(),run)
    run=Path(tempfile.mkdtemp(prefix=args.mode+'-',dir=args.scratch.resolve(strict=True)))
    print('Evidence directory',run,flush=True)
    ext=run/'wallet-extension'
    subprocess.run(['node',str(ROOT/'build.mjs'),str(args.modules.resolve()),str(ext),GENESIS,args.mode],check=True)
    sample=args.scratch.resolve()/('synthetic-%dMiB.bin'%args.size_mib)
    unit=bytes(range(256))*4096
    if not sample.exists():
        with sample.open('xb') as f:
            for i in range(args.size_mib): f.write(unit)
    expected=digest(sample)
    sha=hashlib.sha256()
    for i in range(args.size_mib):sha.update(unit)
    check(expected==sha.hexdigest(),'only synthetic input allowed')
    report={'mode':args.mode,'genesis':GENESIS,'size':sample.stat().st_size,'fileHash':expected,'passed':False,'events':[]}
    report['session']='manual-smoke' if args.manual_smoke else 'manual' if args.manual else 'automatic'
    if args.mode=='node':
        report['daemonSHA256']=digest(args.daemon)
        report['bridgeSHA256']=digest(args.node_source/'browser_bridge.py')
    report['extensionSHA256']=digest(ext/'worker.js')
    contexts={}
    pages={}
    app=None
    start=now()
    def record(phase,**fields):
        entry=dict(phase=phase,ms=now()-start,**fields)
        print(json.dumps(entry,ensure_ascii=False),flush=True)
        report['events'].append(entry)
        with (run/'events.jsonl').open('a') as stream:
            stream.write(json.dumps(entry,ensure_ascii=False)+'\n')
    def wait_state(page,state):
        page.wait_for_function("goal => [goal,'error'].includes(document.body.dataset.state)",arg=state,timeout=120000)
        if page.locator('body').get_attribute('data-state')!='error':
            check(state!='error','expected rejection')
            return
        # Never dump requests or browser state.
        if state!='error': raise AssertionError('stopped during '+state+': '+page.locator('#status').inner_text()[:110])
    def capture(page,label):
        page.screenshot(path=run/(label+'.png'),full_page=True,timeout=10000)
    def step(role,button,state):
        page=pages[role]
        t=now()
        page.locator('#'+button).click()
        wait_state(page,state)
        record(button,role=role,elapsed=now()-t,state=state)
    def restart_page(role,goal):
        counts=dict(app.counts)
        page=pages[role]
        page.reload()
        wait_state(page,'sell' if role=='seller' else 'buy')
        page.locator('#orders').select_option(app.current)
        step(role,'resume',goal)
        check(app.counts==counts and len(contexts[role].pages)==1,'recovery requested a new signature')
        check(page.locator('#lock').count()==0,'payment button returned after a confirmed lock')
        check(expected in page.locator('#details').inner_text(),'recovered a different order')
        record('recovered',order=app.current,role=role,state=goal,newRequests=0)

    def confirm(role,action,scenario):
        ctx=contexts[role]
        page=pages[role]
        begin=now()
        page.locator('#'+action).click()
        # Check product progress separately from wallet popup latency.
        page.wait_for_function("""() => document.body.dataset.state==='error'||document.querySelectorAll('[data-stage="sign-request"]').length >
           document.querySelectorAll('[data-stage="signed"]').length""",timeout=120000)
        check(page.locator('body').get_attribute('data-state')!='error','prepare request failed')
        issued=now()
        record('signature-request',role=role,action=action,prepareMs=issued-begin)
        while True:
            popups=[v for v in ctx.pages if v.url.startswith('chrome-extension://'+app.ids[role]+'/popup.html')]
            if popups:break
            if page.locator('body').get_attribute('data-state')=='error':
                raise AssertionError('no popup: '+page.locator('#status').inner_text()[:100])
            check(now()-issued<20000,'wallet popup timeout')
            page.wait_for_timeout(80)
        check(len(popups)==1,'exactly one real popup expected')
        popup=popups[0]
        popup.locator('#approve:enabled').wait_for(timeout=15000)
        title=popup.locator('#title').inner_text()
        rows=popup.locator('#rows').inner_text()
        check(title==dict(lock='买家锁款',claim='卖家领取并交付',refund='买家到期退款')[action],'popup title')
        check(expected in rows and app.current in rows and 'xchain-local-v2' in rows and '1,000' in rows,'popup binding')
        terms=app.orders[app.current]['listing']
        check(f"{terms['amount']:,}" in rows,'gross price')
        if action!='refund':
            check(all(f"{n:,}" in rows for n in terms['payouts']),'payouts')
        record('popup',action=action,latencyMs=now()-issued,extensionId=app.ids[role],title=title)
        capture(popup,scenario+'-'+action+'-popup')
        popup.locator('#approve').click()
        wait_state(page,'locked' if action=='lock' else action)
        receipt=app.orders[app.current]['receipts'][action]
        record('receipt',action=action,order=app.current,txid=receipt['txid'],height=receipt['height'],blockHash=receipt['blockHash'])
        return receipt['height']
    def seller_approve(button,state,stage,title,scenario):
        seller=pages['seller']
        begin=now()
        seller.locator('#'+button).click()
        seller.wait_for_function("s=>document.body.dataset.state==='error'||document.querySelector('[data-stage='+s+']')!==null",arg=stage,timeout=120000)
        issued=now()
        record(stage,fileMs=issued-begin)
        while True:
            popups=[v for v in contexts['seller'].pages if v.url.startswith('chrome-extension://'+app.ids['seller']+'/popup.html')]
            if popups: break
            if seller.locator('body').get_attribute('data-state')=='error':
                raise AssertionError('seller stopped: '+seller.locator('#status').inner_text()[:110])
            check(now()-issued<20000,'seller popup timeout')
            seller.wait_for_timeout(80)
        check(len(popups)==1,'one seller popup expected')
        popup=popups[0]
        popup.locator('#approve:enabled').wait_for(timeout=12000)
        check(popup.locator('#title').inner_text()==title and expected in popup.locator('#rows').inner_text(),'wrong seller popup')
        record('seller-popup',action=button,latencyMs=now()-issued,title=title)
        capture(popup,scenario+'-'+button+'-popup')
        popup.locator('#approve').click()
        wait_state(seller,state)
        record(state)
    def run_case(scenario):
        app.fault='packet' if scenario=='damaged' else None
        before=dict(app.counts)
        for user in PORTS:
            page=pages[user]
            page.goto('http://127.0.0.1:%d/'%PORTS[user])
            wait_state(page,'sell' if user=='seller' else 'buy')
        record('case',scenario=scenario)
        seller,buyer=pages['seller'],pages['buyer']
        if scenario=='claim':
            seller.locator('#price').fill('10001')
            seller.locator('#rate').fill('300')
            check(seller.locator('#net').inner_text()=='9,701' and seller.locator('#commission').inner_text()=='300','preview rounding')
        seller.locator('#file').set_input_files(str(sample))
        seller_approve('publish','listed','list-ready','卖家签署挂单',scenario)
        check(expected in seller.locator('#details').inner_text(),'listed fingerprint')
        terms=app.orders[app.current]['listing']
        check(terms['payouts']==([9701,300] if scenario=='claim' else [70000,30000]),'published split')
        record('signed-price',order=app.current,amount=terms['amount'],payouts=terms['payouts'])
        step('buyer','join','joined')
        seller_approve('pack','packed','seal-ready','卖家签署交付条款',scenario)
        check(len(contexts['buyer'].pages)==1,'premature popup')
        step('buyer','verify','error' if scenario=='damaged' else 'checked')
        check(len(contexts['buyer'].pages)==1 and app.counts==before,'unexpected payment at precheck')
        if scenario=='damaged':
            check('密文指纹不符' in buyer.locator('#status').inner_text(),'wrong rejection')
            capture(buyer,scenario)
            record('packet-rejected',requests=0)
            app.orders[app.current].pop('packet',None)
            return
        capture(buyer,scenario+'-precheck')
        h=confirm('buyer','lock',scenario)
        if scenario=='claim':
            restart_page('seller','packed')
        if scenario=='refund':
            restart_page('buyer','locked')
        if scenario in ('claim','dispute'):
            hc=confirm('seller','claim',scenario)
            check(h+6<=hc<=h+36,'claim timing')
            if scenario=='dispute':
                check(args.mode=='mock','fixture only')
                # Isolate the UI transition after a simulated local decryption failure.
                buyer.evaluate("() => {crypto.subtle.decrypt=async()=>{throw new Error('simulated local read failure')}}")
                downloads=[]
                buyer.on('download',lambda item:downloads.append(True))
                step('buyer','open','file-review')
                step('seller','review','file-review')
                check(not downloads and not buyer.locator('#actions button').count(),'dispute not frozen')
                capture(buyer,'file-review')
                return
            step('buyer','review','claimed')
            check(buyer.locator('#refund').count()==0,'stale refund after live review')
            restart_page('buyer','claimed')
            check(buyer.locator('#refund').count()==0,'refund offered after claim')
            with buyer.expect_download(timeout=90000) as download:
                step('buyer','open','download')
            path=download.value.path()
            downloaded=digest(path)
            check(downloaded==expected and path.stat().st_size==sample.stat().st_size,'downloaded bytes')
            capture(buyer,'download')
            record('verified-download',bytes=path.stat().st_size,sha256=downloaded)
            if args.mode=='mock':
                app.bridge.locks[app.current].update(state='disclosed-review')
                step('buyer','review','disclosed-review')
                step('seller','review','disclosed-review')
                check(not buyer.locator('#actions button').count() and not seller.locator('#actions button').count(),'review not frozen')
                capture(buyer,'disclosed-review')
            else:
                step('buyer','review','download')
        else:
            hr=confirm('buyer','refund',scenario)
            check(hr==h+37,'refund at first permitted block')
            check(not buyer.locator('#open').count() and 'secret' not in app.orders[app.current]['receipts']['refund'],'refund revealed material')
            capture(buyer,'refund')
            step('seller','review','refund')
            check(seller.locator('#claim').count()==0,'stale claim after refund')
            record('refund-verified',elapsedBlocks=hr-h)
            if args.mode=='mock':
                app.bridge.locks[app.current].update(state='reorg-review')
                step('buyer','review','reorg-review')
                check(not buyer.locator('#actions button').count(),'review not frozen')
                capture(buyer,'reorg-review')
            else:
                step('buyer','review','refund')
    try:
        with get_bridge() as bridge, LocalHost(bridge,args.mode).serve() as app, sync_playwright() as pw, contextlib.ExitStack() as stack:
            app.extension=ext
            check(bridge.handle('info',{})['genesis']==GENESIS,'network mismatch')
            for role in PORTS:
                context=pw.chromium.launch_persistent_context(str(run/(role+'-profile')),executable_path=str(args.chrome.resolve(strict=True)),
                    headless=not args.manual,accept_downloads=True,locale='zh-CN',
                    **({'no_viewport':True} if args.manual else {'viewport':{'width':1000,'height':860}}),
                    args=(['--window-size=680,850','--window-position='+('0,0' if role=='seller' else '680,0')] if args.manual else [])+
                         ['--disable-extensions-except='+str(ext),'--load-extension='+str(ext),
                          '--disable-background-networking','--no-first-run','--disable-sync','--no-default-browser-check',
                          '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--disable-component-update'])
                stack.callback(context.close)
                contexts[role]=context
                def route(req):
                    from urllib.parse import urlsplit
                    u=urlsplit(req.request.url)
                    if u.scheme=='http' and u.hostname=='127.0.0.1' and u.port in PORTS.values(): req.continue_()
                    else: req.abort()
                context.route('http**://**/*',route)
                worker=(context.service_workers or [context.wait_for_event('serviceworker',timeout=18000)])[0]
                extid=worker.url.split('/')[2]
                check(re.fullmatch('[a-p]{32}',extid) and extid!='ihpkbjialaeinjjmineoaipgfkjbgall','extension id')
                app.ids[role]=extid
                pages[role]=context.pages[0]
                record('profile',role=role,extensionId=extid,chrome=context.browser.version)
            if manual:
                manual_trial(pages,contexts,app,sample,expected,args.manual_smoke,record)
                report['manualStarted']=True
                return
            cases=['damaged','claim','refund']
            if args.mode=='mock': cases.append('dispute')
            completed={}
            for scenario in cases:
                if args.mode=='mock' and app.orders:
                    # Each fault injection runs on a separate simulated chain.
                    # Never unfreeze a reviewed order just to start the next test.
                    completed.update(app.orders)
                    app.orders={}
                    app.current=None
                    app.bridge=Mock()
                run_case(scenario)
            completed.update(app.orders)
            check(app.counts=={op+'-'+action:n for op in ('prepare','submit') for action,n in (('lock',len(cases)-1),('claim',len(cases)-2),('refund',1))},'duplicate requests')
            check(not app.errors,'unexpected service errors')
            report['proofs']=[dict(order=k,lock=v['receipts']['lock']['txid'],
              outcome='claim' if 'claim' in v['receipts'] else 'refund',
              amount=v['listing']['amount'],payouts=v['listing']['payouts'],
              platform=hashlib.sha256(bytes.fromhex(v['listing']['platformKey'])).hexdigest(),
              sellerIncome=hashlib.sha256(bytes.fromhex(v['listing']['payeeKey'])).hexdigest(),
              sellerClaim=hashlib.sha256(bytes.fromhex(v['listing']['sellerKey'])).hexdigest(),
              buyer=hashlib.sha256(bytes.fromhex(v['buyer']['buyerKey'])).hexdigest())
              for k,v in completed.items() if 'lock' in v['receipts']]
            a,b=report['proofs'][:2]
            check(a['sellerIncome']==b['sellerIncome'] and a['sellerClaim']!=b['sellerClaim'] and
                  all(row['sellerClaim']!=row['sellerIncome'] for row in (a,b)),'seller key isolation')
            if args.mode=='node':
                check(report['daemonSHA256']==digest(args.daemon),'daemon changed during test')
                check(report['bridgeSHA256']==digest(args.node_source/'browser_bridge.py'),'bridge changed during test')
            report['passed']=True
    except KeyboardInterrupt:
        if not manual: raise
        record('manual-interrupted')
        return
    except BaseException as error:
        report['error']=type(error).__name__
        report['where']=[Path(f.filename).name+':'+str(f.lineno) for f in traceback.extract_tb(error.__traceback__)[-4:]]
        print('Stopped',report['error'],report['where'],flush=True)
        if isinstance(error,AssertionError): print(str(error)[:160],flush=True)
        raise SystemExit(1)
    finally:
        if manual:
            report.pop('passed',None)
        if app:
            report.update(counts=app.counts,hostErrors=app.errors)
            if app.errors: print('Host failure locations',app.errors,flush=True)
        (run/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print('PASS',args.mode,flush=True)

if __name__=='__main__':
    main()
