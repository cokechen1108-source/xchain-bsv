"""Build a bounded selection of unmodified upstream tests.

Run in a configured local checkout after building the daemon:
  python3 -B run-selected.py BUILD_DIRECTORY PRIVATE_SCRATCH [--objects]
Only reads the build graph via 'ninja -t commands'; writes tests to PRIVATE_SCRATCH.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shlex
import subprocess as sp
import sys
import tempfile

cli=argparse.ArgumentParser(description=__doc__)
cli.add_argument('build',type=Path)
cli.add_argument('scratch',type=Path)
cli.add_argument('--objects', action='store_true')
args=cli.parse_args()
build=args.build.resolve(strict=True)
work=args.scratch.resolve()
assert work != build and build not in work.parents and work not in build.parents
work.mkdir(parents=True,exist_ok=True)
for name in ('obj','data','tmp','home','modules'):
    (work/name).mkdir(exist_ok=True)
os.environ.update(HOME=str(work/'home'), TMPDIR=str(work/'tmp'),
                  CLANG_MODULE_CACHE_PATH=str(work/'modules'),
                  PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0')
cache=(build/'CMakeCache.txt').read_text()
def option(name):
    return next(row.split('=',1)[1] for row in cache.splitlines() if row.startswith(name+':'))
repo=Path(option('CMAKE_HOME_DIRECTORY'))
ninja=option('CMAKE_MAKE_PROGRAM')
sp.run(['git','diff','--exit-code','0b0bc2e','--','src/test'],check=True,cwd=repo)
support='test_bitcoin_main test_bitcoin testutil dummy_config jsonutil sigutil scriptflags'.split()
original="""array_parser cmpct_size fixed_len_parser fixed_len_multi_parser single_seg_parser
tx_parser txs_parser block_parser blocktxn_parser cmpctblock_parser prefilled_tx_parser
prefilled_txs_parser msg_parser_buffer pow arith_uint256 uint256 amount serialize
sighashtype merkle transaction blockencodings""".split()
extra="""script script_P2SH configscriptpolicy verify_script_flags sigopcount
sighash multisig key validation blockcheck txvalidationcache time_locked_mempool
bitcoinconsensus miner""".split()
suites=original+extra
print('Upstream suite files:',len(suites),', '.join(suites),flush=True)
graph=sp.check_output([ninja,'-C',str(build),'-t','commands','test_bitcoin'],text=True).splitlines()
link=shlex.split(graph[-1])
assert link[:2]==[':', '&&'] and link[-2:]==['&&',':'] and link[link.index('-o')+1]=='src/test/test_bitcoin'
files=support+[s+'_tests' for s in suites]
objects={'src/test/CMakeFiles/test_bitcoin.dir/'+f+'.cpp.o':work/'obj'/(f+'.cpp.o') for f in files}
assert all(o in link for o in objects)
for source in sorted((repo/'src/test/data').glob('*.json')):
    out=work/'data'/(source.name+'.h')
    content=sp.check_output([sys.executable,'-B',str(source.parent/'generate_header.py'),source.stem,str(source)])
    if not out.exists() or out.read_bytes()!=content:
        out.write_bytes(content)

def digest(data):
    return hashlib.sha256(data).hexdigest()
def current(obj,fingerprint):
    dep=Path(str(obj)+'.d')
    stamp=Path(str(obj)+'.id')
    if not (obj.exists() and dep.exists() and stamp.exists() and stamp.read_text()==fingerprint):
        return False
    inputs=shlex.split(dep.read_text().replace('\\\n',' ').split(':',1)[1])
    stamp_ns=obj.stat().st_mtime_ns-5_000_000_000
    return all((build/f).exists() and (build/f).stat().st_mtime_ns<=stamp_ns for f in inputs)

for old,obj in objects.items():
    command=next(line for line in graph if ' -o '+old+' -c ' in line)
    parts=shlex.split(command)
    assert parts[parts.index('-c')+1]==str(repo/'src/test'/obj.stem)
    parts[parts.index('-MT')+1]=parts[parts.index('-o')+1]=str(obj)
    parts[parts.index('-MF')+1]=str(obj)+'.d'
    parts.insert(1,'-I'+str(work))
    fingerprint=digest(json.dumps(parts).encode())
    if current(obj,fingerprint):
        continue
    print('Compiling',obj.stem,flush=True)
    sp.run(parts,check=True,cwd=build)
    Path(str(obj)+'.id').write_text(fingerprint)
if args.objects:
    print('Objects ready',len(objects),flush=True)
    sys.exit(0)

cmd=[str(objects.get(a,a)) for a in link[2:-2] if not a.endswith('.cpp.o') or a in objects]
binary=work/'test_selected'
cmd[cmd.index('-o')+1]=str(binary)
libhash={a:digest((build/a).read_bytes()) for a in cmd if a.startswith('src/') and a.endswith('.a')}
sp.run(cmd,check=True,cwd=build)
print('Libraries:',json.dumps(libhash,sort_keys=True),flush=True)
print('Test binary SHA256',digest(binary.read_bytes()),flush=True)
with tempfile.TemporaryDirectory(dir=work/'tmp') as run:
    result=sp.run([str(binary),'--color_output=no','--report_level=short','--log_level=test_suite'],cwd=run,timeout=600)
for a,h in libhash.items():
    assert digest((build/a).read_bytes())==h, a+' changed during run'
sys.exit(result.returncode)
