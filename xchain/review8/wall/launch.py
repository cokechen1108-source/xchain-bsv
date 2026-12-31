"""Private local launcher for the existing wallets, seller and R8. No site receives a credential."""
import argparse
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import signal
import sys
import tempfile
from urllib.parse import urlsplit

COMMANDS = {'wallet': 'xchain.round3.field.wallet', 'seller': 'xchain.review1.wallet.seller_console'}
FAST = 'xchain-pq-fast-v4'
FIELD = 'xchain-pq-v4'


def require(condition, text):
    if not condition:
        raise ValueError(text)


def protect():
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if resource.getrlimit(resource.RLIMIT_CORE) != (0, 0):
            raise OSError()
    except (OSError, ValueError, AttributeError):
        raise SystemExit('无法关闭并核实本进程的崩溃转储，未启动。')


def profile_dir(folder, extension, role):
    from xchain.m2 import sdk
    from xchain.round3.field.common import private_folder
    require(folder.is_absolute() and folder.resolve() == folder, '专用目录必须是无软链接的绝对路径')
    folder.mkdir(mode=0o700, exist_ok=True)
    private_folder(folder)
    marker = folder/'.xchain-browser'
    identity = json.dumps([str(extension), role, sdk.network, sdk.genesis])
    if not any(folder.iterdir()):
        with marker.open('x') as out:
            out.write(identity)
    require(marker.is_file() and not marker.is_symlink() and marker.read_text() == identity,
            '请选择空白专用目录或同一用途、网络和扩展的原专用目录')
    return folder


def pair(page, token):
    from xchain.m2 import sdk
    # Runtime arguments cross the private Playwright pipe. Check again inside
    # the same execution context before filling the extension's own form.
    require(page.evaluate("""async ([url, chain, value]) => {
        if (!location.href.startsWith('chrome-extension://') || location.href !== url ||
            location.origin !== chrome.runtime.getURL('').slice(0,-1) ||
            document.querySelector('#chain').textContent !== chain) return false
        const input=document.querySelector('#guardToken')
        input.value=value
        document.querySelector('#pairGuard').requestSubmit()
        return !input.value
    }""", [page.url, sdk.network+' · '+sdk.genesis, token]), '查账配对未通过')
    page.wait_for_selector('#notice:has-text("已保存本次查账令牌")')
    # Wait for the form's asynchronous session write before using it. Fetch
    # exactly once, from the pinned extension, with its own stored credential.
    require(page.evaluate("""async chain => {
        const {guardToken}=await chrome.storage.session.get('guardToken')
        if (!guardToken || document.querySelector('#chain').textContent!==chain) return false
        const nonce=crypto.randomUUID()
        const response=await fetch('http://127.0.0.1:39568/source',{
          method:'POST',credentials:'omit',redirect:'error',cache:'no-store',
          signal:AbortSignal.timeout(6000),referrerPolicy:'no-referrer',
          headers:{'Content-Type':'application/json','Authorization':'Bearer '+guardToken,
                   'X-Wallet':chrome.runtime.id},
          body:JSON.stringify({nonce,txid:'00'.repeat(32),vout:0})
        })
        if(!response.ok) return false
        const data=await response.json()
        return data.nonce===nonce && data.network+' · '+data.genesis===chain
    }""", sdk.network+' · '+sdk.genesis), '查账服务未通过本次只读核对')


def extension_id(path):
    # Unpacked, keyless Chromium extensions on macOS/Linux are identified by
    # their canonical path. Never choose the first/most recent service worker.
    path = Path(path).resolve(strict=True)
    digest = sha256(os.fsencode(path)).hexdigest()[:32]
    return ''.join(chr(97+int(c, 16)) for c in digest)


@contextmanager
def dedicated(play, args, role='wallet'):
    from xchain.m2 import sdk
    ext = args.extension.resolve(strict=True)
    manifest = json.loads((ext/'manifest.json').read_text())
    require(',' not in str(ext) and 'key' not in manifest and
            manifest['background']['service_worker'] == 'worker.js' and
            set(manifest['permissions']) == {'storage', 'unlimitedStorage'} and
            not manifest.get('host_permissions'), '请核对本地构建的测试钱包目录')
    ident = extension_id(ext)
    origin = 'chrome-extension://'+ident
    folder = args.profile if role == 'wallet' else args.profile/role
    profile_dir(folder, ext, role)
    ctx = play.chromium.launch_persistent_context(
        str(folder), executable_path=str(args.chrome.resolve(strict=True)), headless=args.check,
        handle_sigint=False, handle_sigterm=False, handle_sighup=False,
        args=['--disable-extensions-except='+str(ext), '--load-extension='+str(ext),
              '--disable-sync', '--disable-background-networking', '--disable-component-update',
              '--disable-crash-reporter', '--disable-breakpad', '--no-first-run',
              '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
    try:
        ctx.set_default_timeout(15000)
        def restrict(route):
            url = urlsplit(route.request.url)
            if url.scheme == 'http' and url.netloc in ('127.0.0.1:39566','127.0.0.1:39567'):
                return route.continue_()
            route.abort()
        # Keep the read adapter's bearer header out of interception callbacks.
        ctx.route(re.compile(r'^(?!http://127\.0\.0\.1:39568/source$)https?://'), restrict)
        # Opening the extension document also wakes a dormant service worker.
        page = ctx.new_page()
        page.goto(origin+'/wallet.html')
        page.wait_for_selector('#enter:enabled',timeout=45000)
        require(page.url == origin+'/wallet.html' and page.evaluate('chrome.runtime.id') == ident and
                page.inner_text('#chain') == sdk.network+' · '+sdk.genesis,
                '请核对扩展路径、网络和创世身份')
        if not args.check:
            # Keep normal browser downloads after closing Playwright. In
            # particular a receipt must never be an ephemeral test artifact.
            cdp = ctx.new_cdp_session(page)
            cdp.send('Browser.setDownloadBehavior', {'behavior': 'default'})
            cdp.detach()
        yield page, ident
    finally:
        try:
            for wallet in ctx.pages:
                if wallet.url == origin+'/wallet.html':
                    wallet.evaluate("""async () => {
                      await chrome.storage.session.remove('guardToken')
                      document.querySelectorAll('input[type=password]').forEach(i=>{i.value=''})
                      await chrome.runtime.sendMessage({op:'lock'})
                    }""")
                    break
        finally:
            ctx.close()


@contextmanager
def connected(play, args, rpc):
    from xchain.pr1.wallet.guard import guard
    from xchain.review1.orders.network import check_domain, node_identity
    check_domain(args.network)
    node_identity(rpc)
    with dedicated(play, args) as (page, extension):
        with guard(rpc, extension, network=args.network) as token:
            pair(page, token)
            del token
            yield [page]


@contextmanager
def demo(play, args):
    from xchain.m4.r8.session import start, PORTS, RATE
    from xchain.review1.orders.network import check_domain
    from xchain.round3.field.common import private_folder
    check_domain(FAST)
    args.profile.mkdir(mode=0o700, exist_ok=True)
    private_folder(args.profile)
    root = Path(tempfile.mkdtemp(prefix='market-', dir=args.scratch.resolve(strict=True)))
    with ExitStack() as stack:
        pages = [stack.enter_context(dedicated(play, args, role)) for role in PORTS]
        require(len({ident for _, ident in pages}) == 1, '两端请使用同一个演示扩展')
        def deliver(token):
            for page, _ in pages:
                pair(page, token)
        stack.enter_context(start(args.daemon.resolve(strict=True), root,
                                  args.web.resolve(strict=True), pages[0][1], pair=deliver))
        for (page, _), port in zip(pages, PORTS.values()):
            site = page.context.new_page()
            require(site.goto(f'http://127.0.0.1:{port}/').ok, '未加载本机演示')
            page.bring_to_front()
        print(f'演示每千字节 {RATE}，低于默认 1000，可能一直没人打包。', flush=True)
        yield [p for p, _ in pages]


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest='mode', required=True)
    for name in COMMANDS:
        modes.add_parser(name, help='继续使用原工具参数，在子命令后加 --help 查看')
    for mode in ('browser', 'demo'):
        sub = modes.add_parser(mode)
        for path in ('chrome', 'extension', 'profile'):
            sub.add_argument('--'+path, required=True, type=Path)
        sub.add_argument('--check', action='store_true', help='无界面配对自检后退出')
        if mode == 'browser':
            sub.add_argument('--network', choices=(FAST, FIELD), required=True)
            sub.add_argument('--data', type=Path, required=True)
            sub.add_argument('--port', type=int, required=True)
        else:
            for path in ('web', 'daemon', 'scratch'):
                sub.add_argument('--'+path, type=Path, required=True)
    return p


def main():
    protect()
    os.umask(0o077)
    if sys.argv[1:2] and sys.argv[1] in COMMANDS:
        os.execv(sys.executable, [sys.executable, '-B', '-m', COMMANDS[sys.argv[1]], *sys.argv[2:]])
    args = parser().parse_args()
    # The driver must not trace private calls or store debug protocol logs.
    for key in ('DEBUG','PWDEBUG','PWDEBUGIMPL','PLAYWRIGHT_DEBUG','NODE_DEBUG','NODE_OPTIONS'):
        os.environ.pop(key, None)
    from playwright.sync_api import sync_playwright
    from xchain.m2 import sdk
    from xchain.review1.orders.network import check_domain
    from xchain.round3.field.common import loopback
    def stop(*_):
        raise KeyboardInterrupt
    for signum in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(signum, stop)
    with ExitStack() as stack:
        if args.mode == 'browser':
            check_domain(args.network)
            rpc = loopback(args.data, args.port, sdk.network, sdk.genesis)
            if hasattr(rpc, 'close'):
                stack.callback(rpc.close)
            session = connected(stack.enter_context(sync_playwright()), args, rpc)
        else:
            session = demo(stack.enter_context(sync_playwright()), args)
        pages = stack.enter_context(session)
        print('已核对网络、创世身份和本次查账配对。按 Ctrl+C 退出。', flush=True)
        while not args.check and all(p.context.pages for p in pages):
            for p in pages:
                if p.context.pages:
                    p.context.pages[0].wait_for_timeout(250)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        # Never display a Playwright transcript, argument or node reply.
        raise SystemExit('启动或配对未完成。请核对本机节点、凭据、扩展、网络、专用目录及端口。')
