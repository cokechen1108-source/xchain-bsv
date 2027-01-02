"""Reproduce the magic registry and cross-check v4 with the release libraries."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory

from .derive import derive
from .probe_link import link_command
from ..round3.genesis import header
from ..m2 import pq_network

ROOT = Path(__file__).resolve().parents[2]


def reference(ref):
    commit = subprocess.check_output(['git','rev-parse',ref+'^{commit}'], cwd=ROOT, text=True).strip()
    return commit, subprocess.check_output(['git','show',commit+':src/chainparams.cpp'],cwd=ROOT,text=True)


def registry():
    old = []
    revision, code = reference('0b0bc2eb0554f953aaade611cb7e0c1820b8785a')
    def octets(s):
        value = ''.join(re.findall(r'0x([0-9a-fA-F]{2})\b',s)).lower()
        assert len(value)==8
        return value
    def group(field):
        values = re.findall(field+r'Magic\[\d\]\s*=\s*(0x\w+);',code)
        assert len(values)==16
        return [octets(' '.join(values[i:i+4])) for i in range(0,16,4)]
    for n,net,disk in zip(('main','stn','test','regtest'),group('net'),group('disk')):
        old.append(dict(revision=revision,network=n,net=net,disk=disk))
    revisions = [
        ('60ec8bf13ca12a1a9045217dd76c14254dc1374e',['xchain-lab-v1','xchain-local-v2'],(0,1,2,3)),
        ('91d69a8eded55805dd82f173aeeb2d5f4bc71b68',['xchain-pq-m1'],(0,1)),
        ('9301b8b2d6f5252bb212c96d5463fe62bf59b1fa',['xchain-pq-v2','xchain-pq-fast-v2'],(1,3,0,2)),
        ('f0a33d0613256e688f3005f8f5ed41aafcba2e51',
         ['xchain-pq-v3','xchain-pq-fast-v3','xchain-pq-load-v3'],(2,5,1,4,0,3))]
    for ref,names,ordering in revisions:
        revision, code = reference(ref)
        # Ignore the four-byte extended address prefixes in the same constructors.
        fields = re.findall(r'(?:net|disk)Magic\s*=\s*([^;]+);',code)
        values = [octets(raw) for field in fields for raw in
                  re.findall(r'\{((?:\s*0x\w\w,){3}\s*0x\w\w)\}',field)]
        assert len(values)==len(ordering), (revision,values)
        for index,network in enumerate(names):
            net,disk = [values[i] for i in ordering[2*index:2*index+2]]
            old.append(dict(revision=revision,network=network,net=net,disk=disk))
    return old


def inspect(build, folder):
    lines = subprocess.check_output(['ninja','-t','commands','bitcoind'],cwd=build,text=True).splitlines()
    flags, = [shlex.split(c) for c in lines if ' -c ' in c and 'src/bitcoind.cpp' in c]
    link = shlex.split(lines[-1])
    assert link[:2]==[':','&&'] and link[-2:]==['&&',':']
    link = link[2:-2]
    old = flags[flags.index('-o')+1]
    assert old.endswith('/bitcoind.cpp.o') and link.count(old)==1
    assert link[link.index('-o')+1]=='src/bitcoind'
    obj,exe = folder/'identity.o',folder/'identity'
    link[link.index(old)] = obj
    link[link.index('-o')+1] = exe
    subprocess.run([*flags[:flags.index('-MD')],'-c',Path(__file__).with_suffix('.cpp').resolve(),
                    '-o',obj],cwd=build,check=True)
    subprocess.run(link_command(link),cwd=build,check=True)
    return subprocess.check_output([exe],cwd=folder,text=True).splitlines()


def run(build):
    before = sha256((build/'src/bitcoind').read_bytes()).hexdigest()
    current, old = derive(), registry()
    historical = {v[k] for v in old for k in ('net','disk')}
    values = [v[k] for v in current.values() for k in ('net','disk')]
    assert len(values)==len(set(values))==6 and historical.isdisjoint(values)
    assert header(0,0,bytes(8)).hex()==current['closed']['unsealed_header']
    assert [(current[n]['network'],current[n]['genesis']) for n in ('fast','load')]==[
        (pq_network.FAST_NAME,pq_network.FAST_HASH),(pq_network.LOAD_NAME,pq_network.LOAD_HASH)]
    with TemporaryDirectory() as tmp:
        rows = inspect(build, Path(tmp).resolve())
    assert len(rows)==3
    for kind,line,port in zip(('closed','fast','load'),rows,(39663,39673,39683)):
        name,folder,p2p,rpc,net,disk,raw,digest,*rules = line.split('\t')
        spec=current[kind]
        assert name==folder==spec['network'] and net==spec['net'] and disk==spec['disk']
        assert (int(p2p),int(rpc))==(port,port-1)
        assert rules==['1','500','120','147']
        assert raw == spec.get('header',spec.get('unsealed_header'))
        assert digest==(spec['genesis'] or 'unsealed')
        spec.update(default_directory=folder,p2p=int(p2p),rpc=int(rpc),node_header=raw,
                    node_hash=None if kind=='closed' else digest,matched=True,
                    chronicle=1,maturity=500,spacing=120,daa_height=147)
    assert before==sha256((build/'src/bitcoind').read_bytes()).hexdigest()
    print(json.dumps(dict(daemon=before,networks=current,history=old,
                          disjoint=True,unique=6,real_closed_genesis=None),indent=2))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('requires assertions')
    parser=argparse.ArgumentParser()
    parser.add_argument('--build',type=Path,required=True)
    run(parser.parse_args().build.resolve())
