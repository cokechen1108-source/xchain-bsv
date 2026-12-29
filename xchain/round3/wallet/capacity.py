"""Measure a production journal under a temporary, isolated Chrome extension."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent


def run(args):
    # Disposable extension and synthetic Chrome profile only. Release this
    # run's own large temporary data even when a test fails.
    with tempfile.TemporaryDirectory(dir=args.scratch.resolve(), prefix='capacity-') as tmp:
        measure(args, Path(tmp))


def measure(args, root):
    extension = root/'test-only'
    packages = Path(os.environ['NODE_MODULES']).resolve(strict=True)
    subprocess.run(['node', HERE.parents[1]/'m2/wallet/build.mjs', packages, extension], check=True)
    subprocess.run([packages/'esbuild/bin/esbuild', HERE/'capacity.mjs', '--bundle',
                    '--platform=browser', '--format=esm', '--target=chrome120', '--log-level=error',
                    '--outfile='+str(extension/'capacity.js')],
                   env=dict(os.environ, NODE_PATH=str(packages)), check=True)
    page_name = 'wallet.html' if args.restore_form else 'capacity.html'
    html = (extension/page_name).read_text() if args.restore_form else '<body></body>'
    if args.smoke:
        html = html.replace('<body>', '<body data-smoke>')
    (extension/page_name).write_text(html.replace('</body>', '<script type="module" src="capacity.js"></script></body>'))
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            str(root/'test-profile'), executable_path=str(args.chrome.resolve()), headless=True,
            args=['--disable-extensions-except='+str(extension), '--load-extension='+str(extension),
                  '--disable-component-update', '--disable-sync', '--disable-background-networking',
                  '--no-first-run', '--host-resolver-rules=MAP * ~NOTFOUND'])
        try:
            worker = (context.service_workers or [context.wait_for_event('serviceworker')])[0]
            page = context.new_page()
            page.goto('chrome-extension://'+worker.url.split('/')[2]+'/'+page_name)
            page.wait_for_selector('body[data-result],body[data-error]',
                                   state='attached', timeout=600_000)
            report = json.loads(page.get_attribute('body', 'data-result') or '{}')
            count = 10 if args.smoke else 5001
            if not report:
                raise AssertionError('Failed stage: ' + str(page.get_attribute('body', 'data-stage')))
            assert report.get('passed') and report['verifiedAfterRestore'] == report['duplicateBlocked'] \
                == report['signed'] == count
            if args.restore_form:
                assert report['workerRefused'] == count
            report['chrome'] = context.browser.version
            print(json.dumps(report, sort_keys=True))
        finally:
            context.close()


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--scratch', type=Path, required=True)
    cli.add_argument('--chrome', type=Path, required=True)
    cli.add_argument('--restore-form', action='store_true')
    cli.add_argument('--smoke', action='store_true', help='Only ten synthetic inputs, no capacity claim')
    run(cli.parse_args())
