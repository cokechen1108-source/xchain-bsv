"""Round 8. Run pinned history, current regressions and the original application checks separately."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from .wall.run import INCOMPLETE, REQUIRED as WALL_TESTS
else:
    from wall.run import INCOMPLETE, REQUIRED as WALL_TESTS

ROOT = Path(__file__).resolve().parents[2]
DOC = 'doc/xchain/'
D1 = DOC+'PR1-第一轮审查修复-20261230'
D5 = DOC+'PR1-第五轮区块上限1G-20261231'
D6 = DOC+'PR1-第六轮矿池大区块等待-20261231'
D7 = DOC+'PR1-第七轮全链路-20261231'
BASE = 'b7349a80aa8cc09ae92b7c9f6ca0dc099f911c7d'
SIX = '6a306ad56d0fa497d9707ac8505a053ca924a0d6'
ONE = 'fbb1a415a004788fd7bb80fa9aef4b8decfd9376'
FIXTURE = '1'.zfill(64)
PY = ['python3','-B']
DAEMON = 'c155d4bfed7951c7aecbff7a992635a58e754d3143f15be7f4ea38cf01d629f0'
OLD = '2cd254f8bf681171d3590d788db1535995220fcac6f0849b38552a833e97ffd2'
APP = Path.home()/'Downloads'/'xChain-fbb1a41-评审与复现实验'
GROUPS = ('history','self','application','node','start','seller','wall','core','original',
          'probe','single','joint','manual','load','pool6','route','spill')
LARGE = dict(probe=.20,single=.90,joint=1.2,manual=.85,load=1.55,pool6=1.55,route=1.6,spill=7.2)
# Expected events, independent of what a run happened to emit.
REQUIRED = {
    'history': {'verify-1','verify-2','verify-3','verify-4','source-one','source-five-six','source-seven'},
    'self': {'controls'},
    'application': {'app'+str(i) for i in range(1,10)} | {'immutable'},
    'node': {'policy-0','policy-1','comparison','checks','limits-0','limits-1','pressure-1',
             'pressure-2','pressure-3','m1-isolation','m1-accept','m1-budget','m1-policy',
             'm1-authorization','joint_node','check_peer','joint_peer','build-guard','contexts',
             'fees-0','fees-1'},
    'original': {'size-field','size-fast','size-load','capacity-field','capacity-fast','capacity-load',
                 'field','window','channel','field-wait',
                 'gateway-wait','sessions-1','sessions-2','sessions-3','pool-0','pool-1','gateway',
                 'paths','m3','m3js-build','m3js','adapt9-build','adapt9','adapt7','index','longpoll'},
}


def wall_result(log, code, focused):
    """Require a complete, consistent final summary and one success per expected step."""
    try:
        *steps, final = [json.loads(line) for line in log.read_text().splitlines()]
        if final['result']=='partial':
            return 'partial'
        if final['result']!='passed' or code or any(row['status']!=0 for row in steps):
            return 'failed'
        names = {row['test'] for row in steps}
        if names - WALL_TESTS or len(names)!=len(steps) or final['tests']!=len(steps):
            return 'failed'
        if focused or final['scope']!='full' or final['skipped']!=[] or final['omitted']!=[] or names!=WALL_TESTS:
            return 'partial'
        return 'passed'
    except (ValueError,KeyError,TypeError):
        return 'failed'


def group_result(group, events):
    if not events:
        return 'not-run'
    required = REQUIRED.get(group, {group})
    names = {row['test'] for row in events}
    statuses = {row['result'] for row in events}
    incomplete = {'partial','not-run','missing','insufficient-space'}
    if (statuses - incomplete - {'passed','known-difference'} or
            len(names)!=len(events) or names - required):
        return 'failed'
    if names!=required or statuses & incomplete:
        return 'partial'
    return 'differences' if 'known-difference' in statuses else 'passed'


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def files(folder):
    return {str(p.relative_to(folder)):digest(p) for p in folder.rglob('*')
            if p.is_file() and not p.is_symlink()}


def snapshot(rev, folder, docs):
    """Export only selected immutable paths. Include dependencies and local Markdown targets."""
    def read(name):
        return subprocess.check_output(['git','show',rev+':'+name], cwd=ROOT).decode()
    targets = set(docs)
    if D1 in docs:
        targets.update(json.loads(read(D1+'/evidence/limit/build.json'))['source_sha256'])
    for d in docs:
        if d != D1:
            targets.update(r.split('  ',1)[1] for r in read(d+'/SHA256SUMS').splitlines())
    paths = set(subprocess.check_output(['git','ls-tree','-rz','--name-only',rev,'--',*sorted(targets)],
                                        cwd=ROOT).decode().strip('\0').split('\0'))
    for path in paths:
        if path.endswith('.md'):
            for ref in re.findall(r'\]\(([^)#]+)',read(path)):
                if '://' not in ref:
                    targets.add(str((ROOT/path).parent.joinpath(ref).resolve().relative_to(ROOT)))
    folder.mkdir(mode=0o700)
    with subprocess.Popen(['git','archive',rev,'--',*sorted(targets)],cwd=ROOT,stdout=subprocess.PIPE) as proc:
        subprocess.run(['tar','-x','-C',folder],stdin=proc.stdout,check=True)
        if proc.wait():
            raise RuntimeError('archive')


class Run:
    def __init__(self, group, base, only=()):
        self.only = set(only)
        self.group = group
        self.dir = Path(tempfile.mkdtemp(prefix=group+'-', dir=base))
        self.out = self.dir/'summary.json'
        self.events = []
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', LAB=str(self.dir),
                        TMPDIR=str(self.dir), S=str(self.dir), E=str(self.dir))
        for key in ('XCHAIN_BENCH8336','XCHAIN_FIELD_GENESIS','PYTHONOPTIMIZE'):
            self.env.pop(key,None)
        self.env['NODE_PATH'] = self.env.get('NODE_MODULES','')

    def record(self, name, result, **details):
        row=dict(test=name,result=result,**details)
        self.events.append(row)
        self.out.write_text(json.dumps(dict(group=self.group,events=self.events),
                                       ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(row,ensure_ascii=False),flush=True)
        return row

    def command(self, name, argv, *, env=None, stdin=None, cwd=ROOT, known=None, unit=None):
        if self.only and name not in self.only:
            return self.record(name, 'not-run')
        log, err = self.dir/(name+'.jsonl'), self.dir/(name+'.err')
        started = time.monotonic()
        try:
            with log.open('xb') as stdout, err.open('xb') as stderr:
                ret = subprocess.run(argv,env={**self.env,**(env or {})},cwd=cwd,
                                     stdout=stdout,stderr=stderr,input=stdin).returncode
        except FileNotFoundError:
            return self.record(name,'missing')
        failure=err.read_text(errors='replace')
        info=dict(exit=ret,seconds=round(time.monotonic()-started,3),
                  stdout=digest(log),stderr=digest(err))
        result='passed' if ret==0 else 'failed'
        if ret and ('ModuleNotFoundError:' in failure or 'ERR_MODULE_NOT_FOUND' in failure):
            result='missing'
        elif ret==1 and known and known(failure):
            result='known-difference'
        if name=='wall' and ret in (0, INCOMPLETE):
            result=wall_result(log,ret,self.env.get('WALL_FOCUS'))
        if unit is not None and not ret:
            count=re.search(r'^Ran (\d+) tests? in ',failure,re.M)
            info['tests']=int(count[1]) if count else 0
            if 'skipped=' in failure or (count and info['tests']<unit):
                result='partial'
            elif not count or not failure.rstrip().endswith('OK'):
                result='failed'
        return self.record(name,result,**info)

    def history(self):
        for name, rev, docs in [('one',ONE,[D1]), ('five-six',SIX,[D5,D6]), ('seven',BASE,[D5,D6,D7])]:
            dest=self.dir/name
            snapshot(rev,dest,docs)
            before=files(dest)
            for d in docs if name!='seven' else [D7]:
                self.command('verify-'+str([D1,D5,D6,D7].index(d)+1),PY+[d+'/verify.py'],cwd=dest)
            self.record('source-'+name,'passed' if before==files(dest) else 'failed',commit=rev)

    def selfcheck(self):
        # Negative controls use their own output and must actually fail.
        check=Run('negative',self.dir)
        check.command('deliberate-failure',PY+['-c','raise ValueError()'])
        check.command('missing-dependency',PY+['-c','import xchain_intentionally_absent_8'])
        dest=check.dir/'copy'
        snapshot(ONE,dest,[D1])
        with (dest/D1/'README.md').open('ab') as f:
            f.write(b'\nchanged fixture\n')
        check.command('changed-copy',PY+[D1+'/verify.py'],cwd=dest)
        statuses=[event['result'] for event in check.events]
        self.record('controls','passed' if statuses==['failed','missing','failed'] else 'failed',
                    detected=statuses)

    def application(self):
        known=json.loads((ROOT/D7/'evidence/orders/application.json').read_text())
        if not APP.is_dir() or any(not (APP/name).is_file() or (APP/name).is_symlink()
                                  or digest(APP/name)!=h for name,h in known['inputSHA256'].items()):
            return self.record('original-package','missing-or-changed')
        before=files(APP)
        d=self.dir
        def source(exc):
            expected=known['currentFailures']['1']['mismatch']
            sources=json.loads((ROOT/D1/'evidence/limit/build.json').read_text())['source_sha256']
            actual={p:dict(expected=h,actual=digest(ROOT/p)) for p,h in sources.items() if digest(ROOT/p)!=h}
            return actual==expected and exc.rstrip().endswith('AssertionError: src/CMakeLists.txt')
        self.command('app1',PY+[D1+'/verify.py'],known=source)
        self.command('app2',PY+['xchain/tests/cosign-lock-20261230/verify.py',DOC+'PR1-共签锁款核对-20261230/evidence'])
        self.command('app3',PY+['-m','unittest','-v']+['xchain.m3.tests.test_'+x for x in
                     ('envelope','credit','index','incremental','compactsize')],unit=34)
        self.command('app4',PY+['-m','unittest','-v']+['xchain.'+x for x in
                     ('review1.ops.test_start','round4.field_tests','round4.backup_test',
                      'round5.identity_tests','round5.wallet_directory','round6.backup_test')],
                     env={'XCHAIN_FIELD_GENESIS':FIXTURE},unit=28)
        self.command('app5',PY+['-m','xchain.review1.orders.check_sdk'])
        self.command('app6',PY+['xchain/m2/sdk/check_interop.py','--scratch',d])
        def partial_payment(err):
            # Inspect only the failing assertion's booleans in a separate diagnostic run.
            if not ('line 175' in err and "assert [x['paid_accepted'] for x in cases]==[False,True]" in err
                    and err.rstrip().endswith('AssertionError')):
                return False
            observe = """import runpy, sys
try:
    runpy.run_path(sys.argv[2], run_name='__main__')
except AssertionError as exc:
    trace = exc.__traceback__
    while trace.tb_next:
        trace = trace.tb_next
    assert trace.tb_lineno == 175
    rows = trace.tb_frame.f_locals['cases']
    assert len(rows)==2 and all(row['paid_accepted'] is True for row in rows)
    print('partial-and-full')
"""
            proc=subprocess.run(PY+['-c',observe,ROOT,APP/'review_v4.py'],cwd=ROOT,env=self.env,
                                capture_output=True)
            return proc.returncode==0 and proc.stdout.strip()==b'partial-and-full'

        self.command('app7',PY+[APP/'review_v4.py',ROOT],known=partial_payment)
        bundle=d/'wallet-test.mjs'
        self.command('app8',[Path(self.env['NODE_PATH'])/'esbuild/bin/esbuild','--bundle','--platform=node',
                     '--format=esm','--log-level=error','--outfile='+str(bundle)],stdin=(APP/'wallet_window.mjs').read_bytes())
        def unpaired(err):
            if not ('\nError: NODE\n' in err and 'at verifyNode (' in err and 'at verifyOrder (' in err):
                return False
            # Reveal only a yes/no result from the innermost cause. No credentials injected.
            old='} catch {\n    throw Error("NODE");'
            cause="""} catch (error) {
              if (error instanceof TypeError && !chrome.storage &&
                  error.message === "Cannot read properties of undefined (reading 'session')")
                process.exit(73)
              process.exit(74)"""
            code=bundle.read_text()
            if code.count(old)!=1:
                return False
            proc=subprocess.run(['node','--input-type=module'],env=self.env,cwd=ROOT,
                                input=code.replace(old,cause).encode(),capture_output=True)
            return proc.returncode==73

        self.command('app9',['node',bundle],known=unpaired)
        self.record('immutable','passed' if before==files(APP) else 'failed',files=len(before),
                    sha256=sha256(json.dumps(before,sort_keys=True).encode()).hexdigest())

    def node(self):
        build=self.env['BUILD']
        base=['--daemon',self.env['DAEMON'],'--scratch',self.dir]
        compile_args=['--build',build,'--scratch',self.dir]
        compare=['--before',self.env['BEFORE'],'--after',self.env['DAEMON'],'--scratch',self.dir]
        if digest(Path(self.env['BEFORE']))!=OLD:
            return self.record('reference-binary','missing-or-changed')
        for n in ('0','1'):
            self.command('policy-'+n,PY+['xchain/review5/regression/policy.py']+base,env={'XCHAIN_BENCH8336':n})
        self.command('comparison',PY+['xchain/review5/regression/compare.py',self.dir])
        self.command('checks',PY+['xchain/review1/limit/checks.py']+compile_args)
        for n in ('0','1'):
            self.command('limits-'+n,PY+['xchain/review1/limit/limits.py']+compare,env={'XCHAIN_BENCH8336':n})
        for n in ('1','2','3'):
            self.command('pressure-'+n,PY+['xchain/review1/limit/pressure.py']+compare)
        for name in ('isolation','accept','budget','policy','authorization'):
            self.command('m1-'+name,PY+['xchain/m1/'+name+'.py']+base)
        self.command('joint_node',PY+['xchain/m2/tests/joint_node.py']+base)
        for name in ('check_peer','joint_peer'):
            self.command(name,PY+['xchain/review2/peer/'+name+'.py']+compile_args)
        self.command('build-guard',PY+['xchain/review7/node/build_guard.py'])
        self.command('contexts',PY+['xchain/review7/node/contexts.py']+compile_args)
        for n in ('0','1'):
            self.command('fees-'+n,PY+['xchain/review7/node/policy.py']+base,env={'XCHAIN_BENCH8336':n})

    def original(self):
        base=['--daemon',self.env['DAEMON'],'--scratch',self.dir]
        field={'XCHAIN_FIELD_GENESIS':FIXTURE}
        modules=['review1.ops.test_start','round3.test_genesis','round4.field_tests','round5.clock_tests',
                 'round5.identity_tests','round6.time_tests','round3.field.test_field','review3.ops.test_field']
        def unit(name,count,*mods,env=None):
            self.command(name,PY+['-m','unittest','-v']+['xchain.'+m for m in mods],env=env,unit=count)
        for mode,env in [('field',field),('fast',{}),('load',{'XCHAIN_BENCH8336':'1'})]:
            unit('size-'+mode,5,'review5.pool.test_limits',env=env)
            unit('capacity-'+mode,8,'review8.core.test_capacity',env=env)
        unit('field',55,*modules,env=field)
        self.command('window',PY+['-m','xchain.round6.pool_window'],env=field)
        self.command('channel',[self.env.get('CHANNEL_PYTHON',sys.executable),'-B','-m','xchain.review1.ops.test_channel'],unit=1)
        unit('field-wait',5,'review6.test_routes.FieldWaits',env=field)
        unit('gateway-wait',1,'review6.test_routes.GatewayWaits')
        for i in range(3):
            unit('sessions-'+str(i+1),3,'review6.test_sessions')
        for n in ('0','1'):
            self.command('pool-'+n,PY+['xchain/m2/mining/check_pool.py']+base,env={'XCHAIN_BENCH8336':n})
        self.command('gateway',PY+['-m','xchain.review1.ops.exercise']+base)
        unit('paths',7,'review7.core.test_path')
        unit('m3',34,*['m3.tests.test_'+x for x in ('envelope','index','credit','incremental','compactsize')])
        for name,path in [('m3js','m3/tests/test_js'),('adapt9','review7/orders/window')]:
            out=self.dir/(name+'.mjs')
            self.command(name+'-build',[Path(self.env['NODE_PATH'])/'esbuild/bin/esbuild','--bundle','--format=esm',
                         '--platform=node','--log-level=error','xchain/'+path+'.mjs','--outfile='+str(out)])
            self.command(name,['node',out])
        self.command('adapt7',PY+['xchain/review4/offline/review_v4.py'])
        self.command('index',PY+['-m','xchain.m3.tests.acceptance']+base)
        self.command('longpoll',PY+['-m','xchain.review7.core.longpoll'])

    def execute(self):
        name=self.group
        try:
            if name in ('history','self','application'):
                return getattr(self, 'selfcheck' if name=='self' else name)()
            if digest(Path(self.env['DAEMON']))!=DAEMON:
                return self.record('daemon','missing-or-changed')
            if name in LARGE:
                reserve = max(20+LARGE[name], 22 if name not in ('spill','route') else 0)
                if shutil.disk_usage(self.dir).free <= reserve*2**30:
                    return self.record(name,'insufficient-space')
                env={'XCHAIN_BENCH8336':str(int(name not in ('single','joint','manual')))}
                if name in ('route','spill'):
                    command=['xchain.review7.core.full_route']+(['--spill'] if name=='spill' else [])
                else:
                    command=(['xchain.review6.large_pool'] if name=='pool6' else
                             ['xchain.review5.blocks',name])+['--daemon',self.env['DAEMON'],'--scratch',self.dir]
                return self.command(name,PY+['-m']+command,env=env)
            if name in ('start','seller','wall','core'):
                return self.command(name,PY+['-m','xchain.review8.'+name+'.run','--scratch',self.dir])
            return getattr(self,name)()
        except (OSError,KeyError,subprocess.SubprocessError,ValueError) as exc:
            self.record(name,'failed',error=type(exc).__name__)


def main():
    if not __debug__:
        raise SystemExit('assertions required')
    cli=argparse.ArgumentParser()
    cli.add_argument('--scratch',type=Path,required=True)
    cli.add_argument('--groups',nargs='+',choices=GROUPS,default=GROUPS)
    cli.add_argument('--only', nargs='+', help='Focused rerun in original, node or application. Other entries stay not-run.')
    args=cli.parse_args()
    if len(args.groups)!=len(set(args.groups)):
        cli.error('duplicate groups')
    if args.only and (len(args.groups)!=1 or args.groups[0] not in ('application','original','node')):
        cli.error('select one of original, node, application')
    os.umask(0o077)
    root=args.scratch.resolve(strict=True)
    if root!=args.scratch or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:
        raise SystemExit('use a private absolute scratch directory')
    job=Path(tempfile.mkdtemp(prefix='r8-',dir=root))
    print('run',job.name,flush=True)
    report={}
    for group in args.groups:
        run=Run(group,job,args.only or ())
        run.execute()
        if args.only and set(args.only)-{row['test'] for row in run.events}:
            run.record('unknown-test','failed')
        report[group]=run.events
        (job/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    results={g:group_result(g,report.get(g)) for g in GROUPS}
    wall_focus=bool('wall' in args.groups and os.getenv('WALL_FOCUS'))
    if wall_focus and results['wall']=='passed':
        results['wall']='partial'
    focused=bool(set(args.groups)!=set(GROUPS) or args.only or wall_focus)
    passed=[g for g in GROUPS if results[g]=='passed']
    code=INCOMPLETE if focused or len(passed)!=len(GROUPS) else 0
    if 'failed' in results.values():
        code=1
    breakdown = {
        'scope': 'focused' if focused else 'full', 'groups': args.groups, 'only': args.only or [],
        'wallFocus': wall_focus, 'passedGroups': passed, 'exit': code,
        'result': {0:'passed',1:'failed',INCOMPLETE:'incomplete'}[code],
        '历史校验': {'history': results['history']},
        '现行测试': {g:v for g,v in results.items() if g not in ('history','application')},
        '同事原命令': {'application': results['application'],
                     'tests': {row['test']:row['result'] for row in report.get('application',[])}}
    }
    (job/'categories.json').write_text(json.dumps(breakdown,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(breakdown, ensure_ascii=False),flush=True)
    if code:
        raise SystemExit(code)


if __name__=='__main__':
    main()
