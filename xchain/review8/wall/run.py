"""F-50 serial wallet group. Requires the private, empty scratch area and local dependencies."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

PY = [sys.executable, '-B']
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = 'b7349a80aa8cc09ae92b7c9f6ca0dc099f911c7d'
CONTROL = '6a306ad56d0fa497d9707ac8505a053ca924a0d6'
INCOMPLETE = 3
BROWSER_CASES = {v+'-'+chain+'-'+case for v in ('m2','m4') for chain in ('field','fast')
                 for case in ('r7','launch')}
# Keep an independent list so dropping a call cannot turn a shorter run green.
REQUIRED = BROWSER_CASES | {
    'core-limits','controls','network','interop','bundle-base','bundle-previous','bundle-check',
    'bundle-faults','bundle-interruption','bundle-test_worker','bundle-measure','check','faults',
    'interruption','measure','worker','build-demo','m2-extension','m4-extension',
    *('build-'+v+s for v in ('m2','m4') for s in ('','-field','-other'))
}


def report(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or os.getenv('XCHAIN_BENCH8336') or 'XCHAIN_FIELD_GENESIS' in os.environ:
        raise SystemExit('仅支持本机快测环境，禁用优化。')
    lab = args.scratch.resolve(strict=True)
    if lab != args.scratch or lab.stat().st_uid != os.getuid() or lab.stat().st_mode & 0o077:
        raise SystemExit('请选择本人独占的绝对目录。')
    os.umask(0o077)
    modules = Path(os.environ['NODE_MODULES']).resolve(strict=True)
    esbuild = modules/'esbuild/bin/esbuild'
    env = dict(os.environ, LAB=str(lab), TMPDIR=str(lab), NODE_PATH=str(modules))
    # Installation with Playwright may be separate from the command-line tool's interpreter.
    browser_py = [os.getenv('WALL_PYTHON',sys.executable), '-B']
    env.pop('VARIANT',None)
    passed, skipped = [], []
    focus = set(env.get('WALL_FOCUS','').split(',')) if env.get('WALL_FOCUS') else set()
    if focus - BROWSER_CASES:
        raise SystemExit('未知浏览器复验项')

    def run(name, argv, *, cwd=ROOT, stdin=None, admit=False, **extra):
        if focus and name not in focus and not name.startswith('build-'):
            skipped.append(name)
            return
        t = time.monotonic()
        p = subprocess.run(argv, cwd=cwd, capture_output=True, input=stdin, env=dict(env, **extra))
        info = dict(test=name, status=p.returncode, seconds=round(time.monotonic()-t, 2))
        if p.returncode:
            # Never forward browser logs or the text of an exception.
            frames = re.findall(rb'File "([^"]+)", line ([0-9]+)', p.stderr)
            trace = [Path(f.decode()).name+':'+n.decode() for f,n in frames[-8:]]
            lines = re.findall(rb'\.mjs:([0-9]+):([0-9]+)', p.stderr)
            if b'ModuleNotFoundError:' in p.stderr:
                report(error='missing dependency',test=name)
                raise SystemExit('ModuleNotFoundError: see wall prerequisites')
            report(**info, trace=trace, js=[(int(a),int(b)) for a,b in lines[:6]],
                   sandboxAbort=b'SIGABRT' in p.stderr, timeout=b'Timeout' in p.stderr)
            raise SystemExit(1)
        if admit:
            info['details'] = json.loads(p.stdout)
            if info['details'].get('passed') is not True:
                raise SystemExit('未明确通过')
        else:
            info['stdout_sha256'] = sha256(p.stdout).hexdigest()
        report(**info)
        passed.append(name)

    def module(name, path, **options):
        interpreter = browser_py if 'VARIANT' in options else PY
        run(name, interpreter+['-m', 'xchain.'+path], **options)

    def bundle(name, path=None, commit=None):
        flags = ['--bundle','--format=esm','--platform=node','--log-level=error',
                 '--outfile='+str(lab/(name+'.mjs'))]
        if commit:
            data = subprocess.check_output(['git','show',commit+':xchain/pr1/wallet/journal.mjs'],cwd=ROOT)
            run('bundle-'+name, [esbuild,*flags], cwd=ROOT/'xchain/pr1/wallet', stdin=data)
        else:
            run('bundle-'+name, [esbuild,'xchain/'+path+'.mjs',*flags])

    module('core-limits', 'review8.wall.accept', admit=True)
    module('controls', 'review7.browser.controls', admit=True)
    module('network', 'review3.wallet.network', admit=True)
    run('interop', PY+['xchain/m2/sdk/check_interop.py','--scratch',lab/'sdk'])
    bundle('base', commit=CONTROL)
    bundle('previous', commit=PREVIOUS)
    for path in ('review7/browser/check','review1/wallet/faults','review2/buyer/interruption',
                 'm4/wallet/test_worker','review8/wall/measure'):
        bundle(Path(path).name, path)
    for name, extra in [('check',['base.mjs']),('faults',[]),('interruption',[]),('measure',['previous.mjs'])]:
        run(name, ['node',lab/(name+'.mjs'),*[lab/x for x in extra]], admit=name in ('check','measure'))
    for variant in ('m2','m4'):
        for suffix, pin in [('',None),('-field',1),('-other',2)]:
            params = [] if pin is None else ['--network','xchain-pq-v4']
            fields = {} if pin is None else {'XCHAIN_FIELD_GENESIS':f'{pin:064x}'}
            run('build-'+variant+suffix, ['node',f'xchain/{variant}/wallet/build.mjs',modules,
                                         lab/(variant+suffix),*params], **fields)
    run('worker',['node',lab/'test_worker.mjs',lab/'m4'])
    run('build-demo',['node','xchain/m4/r8/build.mjs',modules,lab/'web'])
    for variant in ('m2','m4'):
        module(variant+'-extension','review7.browser.extension',VARIANT=variant,admit=True)
        for simulated in (True,False):
            opts = dict(VARIANT=variant,admit=True)
            if simulated:
                opts.update(XCHAIN_FIELD_GENESIS=f'{1:064x}')
            group = variant+('-field' if simulated else '-fast')
            module(group+'-launch','review8.wall.accept',**opts)
            module(group+'-r7','review3.wallet.browser',**opts)
    if len(set(passed)) != len(passed) or set(passed) - REQUIRED:
        raise SystemExit('测试记录重复或项目不明')
    if not focus.issubset(passed):
        raise SystemExit('指定测试未全部执行')
    omitted = sorted(REQUIRED - set(passed) - set(skipped))
    partial = bool(focus or skipped or omitted)
    report(scope='focused' if focus else 'full', result='partial' if partial else 'passed',
           tests=len(passed), skipped=skipped, omitted=omitted,
           actualField='没有数据', offlineMedia='没有数据')
    if partial:
        raise SystemExit(INCOMPLETE)


if __name__ == '__main__':
    main()
