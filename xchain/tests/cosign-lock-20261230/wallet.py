"""Submit two different release requests to the unmodified M2 extension on a live test lock."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile

for key in ('XCHAIN_FIELD_GENESIS', 'XCHAIN_BENCH8336'):
    os.environ.pop(key, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from xchain.m2.wallet import browser_qa as qa
from accept import CHAIN, GENESIS, FAST_GENESIS, FAST_CHAIN, check, mine, node, txid, coinbase


def test(args, root, log):
    check(CHAIN == FAST_CHAIN == qa.sdk.network == 'xchain-pq-fast-v4'
          and GENESIS == FAST_GENESIS == qa.sdk.genesis, 'only v4 fast')
    ext = str(args.extension.resolve(strict=True))
    seller = qa.sdk.create_wallet()
    try:
        with qa.sync_playwright() as browser:
            ctx = browser.chromium.launch_persistent_context(
                str(root/'profile'), executable_path=str(args.chrome.resolve(strict=True)),
                headless=True, args=['--disable-extensions-except='+ext, '--load-extension='+ext,
                                    '--disable-background-networking', '--disable-component-update',
                                    '--disable-sync', '--no-first-run',
                                    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            try:
                ctx.set_default_timeout(15000)
                ctx.route(re.compile(r'^https?://'), lambda route: (
                    route.continue_() if route.request.url == 'http://127.0.0.1:39568/source'
                    else route.fulfill(status=200, content_type='text/html', body='<body>Local QA</body>')))
                buyer = qa.Profile(ctx, root)
                pwd = secrets.token_hex(20)
                address = buyer.setup(pwd)
                lock = bytes.fromhex(qa.sdk.lock_hex(address))
                joint = qa.sdk.joint_address(address, seller.address)
                with node(args.daemon, root/'node') as rpc, qa.guard(rpc, buyer.ext):
                    log('startup', network=rpc('getblockchaininfo')['chain'], genesis=rpc('getblockhash', 0),
                        peers=rpc('getconnectioncount'), daemon=sha256(args.daemon.read_bytes()).hexdigest(),
                        browser=ctx.browser.version, worker=sha256((Path(ext)/'worker.js').read_bytes()).hexdigest())
                    check(rpc('getblockcount') == 0 and not rpc('getconnectioncount'), 'fresh isolated node')
                    for _ in range(qa.FIRST_REWARD+499):
                        mine(rpc, lock)
                    reward = dict(txid=txid(coinbase(qa.FIRST_REWARD, lock)), vout=0,
                                  address=address, value=qa.REWARD)
                    funded = buyer.approve(dict(op='pay', source=reward, to=joint, amount=10000000, rate=1000))
                    src = qa.submit(rpc, lock, 'wallet-lock', funded)
                    h = rpc('getblockcount')
                    for _ in range(5):
                        mine(rpc, lock)
                    def depth():
                        return rpc('gettxout', src['txid'], 0, False)['confirmations']
                    check(depth() == 6, 'six confirmed')
                    log('funding', source=src, buyer=address, seller=seller.address, H=h,
                        confirmations=depth(), tip=rpc('getblockcount'), details=qa.events[-1])
                    # This release is immediate. The existing SDK has no delayed refund action.
                    q = dict(op='release', source=src, to=address, rate=1000)
                    first = buyer.approve(q)
                    check(first['transaction'] is None and
                          qa.sdk.verify_share(first['plan'], first['share']), 'first half signature')
                    log('first', action='release to buyer, not delayed', verified_half=True,
                        complete=False, approval_popup=True)
                    for phase in ('next', 'after-relock'):
                        if phase == 'after-relock':
                            buyer.page.click('#lock')
                            buyer.page.wait_for_selector('#login')
                            check(buyer.setup(pwd, unlock=True) == address, 'reopened original account')
                        pages = []
                        def opened(page):
                            pages.append(page)
                        ctx.on('page', opened)
                        try:
                            answer = buyer.site.evaluate('q=>request(q)', dict(q, to=seller.address))
                            buyer.site.wait_for_timeout(150)
                        finally:
                            ctx.remove_listener('page', opened)
                        # Never log a returned signature, backup or password.
                        log(phase, action='release to seller', error=answer.get('code'),
                            ok=answer.get('ok'), popup_count=len(pages),
                            still_confirmed=depth(), normal=rpc('getrawmempool'),
                            nonfinal=rpc('getrawnonfinalmempool'))
                        check(answer == dict(ok=False, code='ALREADY_SIGNED') and not pages,
                              'unexpected wallet decision')
            finally:
                ctx.close()
    finally:
        qa.sdk.destroy_wallet(seller)


def main():
    parser = argparse.ArgumentParser()
    for option in ('daemon', 'extension', 'scratch', 'chrome', 'out'):
        parser.add_argument('--'+option, type=Path, required=True)
    args = parser.parse_args()
    with args.out.open('x') as stream:
        def log(event, **row):
            print(json.dumps(dict(event=event, **row), sort_keys=True), file=stream, flush=True)
        with tempfile.TemporaryDirectory(dir=args.scratch, prefix='wallet-') as tmp:
            test(args, Path(tmp), log)
        log('complete', stopped=True)


if __name__ == '__main__':
    main()
