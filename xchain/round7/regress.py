"""Run the original assertions with native signatures on each side of the fork."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = 'f0a33d0613256e688f3005f8f5ed41aafcba2e51'


def before_fixtures(tmp):
    # Round six supplied both measurements. Read its unmodified v3 test code;
    # the actual libraries and daemon for "before" are from round five.
    files = subprocess.check_output(['git','ls-tree','-r','--name-only',PREVIOUS,'--',
                                     'xchain/m1','xchain/m2','xchain/round6'],cwd=ROOT,text=True)
    for name in files.splitlines():
        if name.endswith(('.py','.cpp')) and '..' not in Path(name).parts:
            dest = tmp/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(subprocess.check_output(['git','show',PREVIOUS+':'+name],cwd=ROOT))
    sys.path.insert(0,str(tmp))


def direct(directory, lab, old):
    from xchain.round6 import verify_bench as test, verify_probe
    verify_probe.ROOT = ROOT
    side = 'before' if old else 'after'
    binary = directory/'src/bitcoind'
    original = test.digest(binary)
    assert not test.FIELD and test.CHAIN.endswith('-v3' if old else '-v4')
    with closing(test.Key()) as key:
        lock = test.keylock(key)
        cases = test.signed_cases(key,lock)
        probe = test.prepare(directory,lab/side,old)
        test.output('build',side=side,daemon=original,counted=test.digest(probe))
        if not old:
            test.cache_fixture(probe.parent/'cache',key,lock)
        test.run_node(binary,lab,side,False,lock,cases)
        test.run_node(probe,lab,side,True,lock,cases)
        assert original==test.digest(binary)
    test.output('complete',side=side,passed=True)


class _BeforeCommands:
    """Local adapter for the frozen chronicle.py, which runs compile then link."""
    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, argv, **options):
        if '-c' not in argv:
            if __package__:
                from .probe_link import link_command
            else:
                from probe_link import link_command
            argv = link_command(argv)
        return subprocess.run(argv, **options)


def exercise(args, folder):
    old = args.side=='before'
    if old:
        before_fixtures(folder)
    if args.case=='direct':
        direct(args.build,folder,old)
    elif args.case=='eras':
        from xchain.round6 import chronicle
        chronicle.ROOT = ROOT
        if old:
            # Change only this temporary module's binding, not subprocess.run.
            chronicle.subprocess = _BeforeCommands()
        result = chronicle.run(args.build,old,list(chronicle.fixtures()))
        print(json.dumps(dict(network=chronicle.sdk.network, results=result),indent=2))
    else:
        from xchain.round6 import policy
        with closing(policy.Key()) as key:
            policy.run(args.build/'src/bitcoind',folder,key,old)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('test assertions required')
    cli=argparse.ArgumentParser()
    cli.add_argument('case',choices=['eras','direct','policy'])
    cli.add_argument('side',choices=['before','after'])
    cli.add_argument('--build',required=True,type=lambda p:Path(p).resolve(strict=True))
    args=cli.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(args,Path(tmp).resolve())
