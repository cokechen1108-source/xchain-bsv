"""Run five upstream libbitcoinconsensus tests omitted by the default CMake macro.
Use after run-selected.py, with the same build and scratch arguments. The extra
macro is defined only when compiling the upstream test translation unit.
"""
import hashlib
import json
from pathlib import Path
import shlex
import os
import subprocess as sp
import sys
import tempfile

b,c=map(lambda arg:Path(arg).resolve(strict=True),sys.argv[1:])
assert b!=c and b not in c.parents and c not in b.parents
cache=(b/'CMakeCache.txt').read_text()
def option(name):
    return next(line.split('=',1)[1] for line in cache.splitlines() if line.startswith(name+':'))
repo=Path(option('CMAKE_HOME_DIRECTORY'))
sp.run(['git','diff','--exit-code','0b0bc2e','--','src/test'],cwd=repo,check=True)
os.environ.update(HOME=str(c/'home'),TMPDIR=str(c/'tmp'),CLANG_MODULE_CACHE_PATH=str(c/'modules'))
cmds=sp.check_output([option('CMAKE_MAKE_PROGRAM'),'-C',str(b),'-t','commands','test_bitcoin'],text=True).splitlines()
prefix='src/test/CMakeFiles/test_bitcoin.dir/'
unit='bitcoinconsensus_tests.cpp'
old=prefix+unit+'.o'
obj=c/'obj'/(unit+'.enabled.o')
cc=shlex.split(next(s for s in cmds if ' -o '+old+' -c ' in s))
assert cc[cc.index('-c')+1]==str(repo/'src/test'/unit)
cc[cc.index('-MT')+1]=cc[cc.index('-o')+1]=str(obj)
cc[cc.index('-MF')+1]=str(obj)+'.d'
cc[1:1]=['-DHAVE_CONSENSUS_LIB=1','-I'+str(c)]
sp.run(cc,cwd=b,check=True)
support='test_bitcoin_main test_bitcoin testutil dummy_config jsonutil sigutil scriptflags'.split()
selected={prefix+s+'.cpp.o':c/'obj'/(s+'.cpp.o') for s in support}
selected[old]=obj
spec=shlex.split(cmds[-1])
assert spec[:2]==[':', '&&'] and spec[-2:]==['&&',':'] and all(key in spec for key in selected)
link=[str(selected.get(a,a)) for a in spec[2:-2] if not a.endswith('.cpp.o') or a in selected]
out=c/'test_consensus_extra'
link[link.index('-o')+1]=str(out)
def hashes():
    return {f:hashlib.sha256((b/f).read_bytes()).hexdigest() for f in link if f.startswith('src/') and f.endswith('.a')}
libs=hashes()
print('Libraries:',json.dumps(libs,sort_keys=True),flush=True)
sp.run(link,cwd=b,check=True)
print('Extra binary SHA256',hashlib.sha256(out.read_bytes()).hexdigest(),flush=True)
with tempfile.TemporaryDirectory(dir=c/'tmp') as run:
    sp.run([str(out),'--log_level=test_suite','--color_output=no','--report_level=short'],cwd=run,timeout=90,check=True)
assert hashes()==libs
