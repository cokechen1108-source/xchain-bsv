"""Optional two-profile test UI. Never loads a personal Chrome directory or signs."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from local_host import PORTS, GENESIS, NETWORK
from order_store import session, require

HERE = Path(__file__).resolve().parent
MANIFEST = 'xchain-test-workspace.json'


def files(extension):
    return {p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(extension.iterdir())
            if p.is_file() and not p.is_symlink()}


def ui(args, root, test=None):
    # The external storage key never enters the browser or the extension build.
    require(root.is_absolute() and root.resolve()==root and root!=Path('/'))
    ext=root/'extension'
    marker=root/MANIFEST
    build_env = {k:os.environ[k] for k in ('PATH','TMPDIR','LANG') if k in os.environ}
    if not root.exists():
        root.mkdir(mode=0o700)
        subprocess.run(['node',str(HERE/'build.mjs'),str(args.modules.resolve(strict=True)),
                        str(ext),GENESIS,'node'],env=build_env,check=True)
        with marker.open('x') as f:
            json.dump(dict(network=NETWORK,genesis=GENESIS,extension=files(ext)),f,sort_keys=True)
    require(root.is_dir() and root.stat().st_uid==os.getuid() and not root.stat().st_mode&0o077)
    allowed = {MANIFEST,'extension','orders','buyer-profile','seller-profile'}
    require(all(p.name in allowed and not p.is_symlink() for p in root.iterdir()))
    require(marker.is_file() and ext.is_dir() and all(p.is_file() and not p.is_symlink() for p in ext.iterdir()))
    require(json.loads(marker.read_bytes())==dict(network=NETWORK,genesis=GENESIS,extension=files(ext)))
    sample=bytes(range(256))*4096
    digest=sha256()
    for _ in range(33):
        digest.update(sample)
    pages={}
    with session(args.daemon,root/'orders') as app, sync_playwright() as pw, ExitStack() as stack:
        app.sample=dict(name='synthetic-33MiB.bin',bytes=33*1024**2,sha256=digest.hexdigest())
        app.extension=ext
        def restrict(route):
            u=urlsplit(route.request.url)
            if u.scheme=='http' and u.hostname=='127.0.0.1' and u.port in PORTS.values():
                route.continue_()
            else:
                route.abort()
        for role in PORTS:
            profile=root/(role+'-profile')
            context=pw.chromium.launch_persistent_context(str(profile),
                executable_path=str(args.chrome.resolve(strict=True)),locale='zh-CN',
                headless=args.smoke,no_viewport=True,accept_downloads=True,
                args=['--window-size=680,850','--window-position='+('0,0' if role=='seller' else '680,0'),
                      '--disable-extensions-except='+str(ext),'--load-extension='+str(ext),
                      '--disable-background-networking','--no-first-run','--disable-sync',
                      '--no-default-browser-check','--disable-component-update',
                      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            stack.callback(context.close)
            context.route('http**://**/*',restrict)
            worker=(context.service_workers or [context.wait_for_event('serviceworker',timeout=18000)])[0]
            eid=urlsplit(worker.url).hostname
            require(re.fullmatch('[a-p]{32}',eid) and eid!='ihpkbjialaeinjjmineoaipgfkjbgall')
            app.ids[role]=eid
            pages[role]=context.pages[0]
        with app.serve():
            before=dict(app.counts)
            for role,port in PORTS.items():
                page=pages[role]
                page.goto('http://127.0.0.1:%d/'%port)
                page.wait_for_function('g=>document.body.dataset.state===g',
                                       arg='sell' if role=='seller' else 'buy',timeout=30000)
                require(not page.locator('input[type=file]').count())
            require(before==app.counts)
            print(json.dumps(dict(ready=True,roles=list(pages),orders=len(app.orders),
                                  new_payment_requests=0,identical_extension=len(set(app.ids.values()))==1)),
                  flush=True)
            if test is not None:
                require(args.smoke)
                test(app,pages)
            if not args.smoke:
                print('先在买卖双方各自的测试钱包启用加密保存。重开后先解锁原测试钱包，再选择原订单。',flush=True)
                print('关闭任一交易页即可退出。若签字结果不确定，先核对原单，请勿重新付款。',flush=True)
                while not any(p.is_closed() for p in pages.values()):
                    try:
                        pages['seller'].wait_for_timeout(250)
                    except Exception:
                        if any(p.is_closed() for p in pages.values()):
                            break
                        raise
            return app.ids.copy()


def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ('chrome','modules','daemon'):
        ap.add_argument('--'+name,required=True,type=Path)
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--root',type=Path,help='private test workspace, new on first launch')
    mode.add_argument('--smoke',action='store_true',help='two consecutive fresh startup checks')
    args=ap.parse_args()
    if args.smoke:
        os.environ['XCHAIN_R8_STORE_KEY']=secrets.token_hex(32)
        root=Path(tempfile.mkdtemp(prefix='durable-')).resolve()/'trial'
        ids=ui(args,root)
        require(ids==ui(args,root))
        print('PASS same extension and isolated profiles after service restart, zero payment requests')
    else:
        if not re.fullmatch('[0-9a-f]{64}',os.environ.get('XCHAIN_R8_STORE_KEY','')):
            ap.error('set a dedicated XCHAIN_R8_STORE_KEY via a private environment first')
        ui(args,args.root)


if __name__=='__main__':
    main()
