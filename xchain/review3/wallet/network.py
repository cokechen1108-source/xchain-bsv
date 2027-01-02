"""Fail closed before creating extension files, including both network mismatch directions."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def check():
    env = os.environ.copy()
    env.pop('XCHAIN_FIELD_GENESIS', None)
    env.pop('XCHAIN_BENCH8336', None)
    fixture = f'{1:064x}'
    cases = [
        ('missing',None,'xchain-pq-v4'), ('empty','','xchain-pq-v4'),
        ('short','1','xchain-pq-v4'), ('uppercase','0'*63+'A','xchain-pq-v4'),
        ('zero','0'*64,'xchain-pq-v4'), ('high','f'*64,'xchain-pq-v4'),
        ('newline',fixture+'\n','xchain-pq-v4'), ('wrong-network',fixture,'xchain-pq-fast-v4'),
        ('load',None,'xchain-pq-load-v4'), ('mixed',fixture,'xchain-pq-v4')]
    result = {}
    with TemporaryDirectory(dir=env['TMPDIR']) as tmp:
        root = Path(tmp)
        for name in ['m2','m4']:
            result[name] = []
            for label, pin, target in cases:
                selected = env.copy()
                if pin is not None:
                    selected['XCHAIN_FIELD_GENESIS'] = pin
                if label=='mixed':
                    selected['XCHAIN_BENCH8336'] = '1'
                dest = root/(name+label)
                run = subprocess.run(['node',f'xchain/{name}/wallet/build.mjs',env['NODE_MODULES'],
                                      dest,'--network',target],capture_output=True,text=True,env=selected)
                assert run.returncode and 'build-network.mjs' in run.stderr and not dest.exists()
                result[name].append(label)
    return dict(passed=True, rejectedBuilds=result)


if __name__=='__main__':
    print(json.dumps(check(),indent=2))
