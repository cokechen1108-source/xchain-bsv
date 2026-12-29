"""Link only the test main into trusted local release libraries. Never starts a node."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile

from ..m2 import sdk
from ..round7.probe_link import link_command

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = 'b7127c0c26a95a27e66507fe192cf816dad37983'


def build(directory, tmp, previous):
    # Use the matching historical headers too. Consensus structures may have changed layout.
    commands = subprocess.check_output(['ninja','-t','commands','bitcoind'],cwd=directory,
                                       text=True).splitlines()
    flags, = [shlex.split(line) for line in commands if ' -c ' in line and 'src/bitcoind.cpp' in line]
    link = shlex.split(commands[-1])
    assert link[:2]==[':','&&'] and link[-2:]==['&&',':']
    link = link[2:-2]
    old = flags[flags.index('-o')+1]
    assert old.endswith('/bitcoind.cpp.o') and link.count(old)==1 and link[link.index('-o')+1]=='src/bitcoind'
    flags=flags[:flags.index('-MD')]
    if previous:
        with subprocess.Popen(['git','archive',BASE,'src'],cwd=ROOT,stdout=subprocess.PIPE) as arc:
            with tarfile.open(fileobj=arc.stdout,mode='r|') as files:
                for entry in files:
                    parts=Path(entry.name).parts
                    if entry.isfile() and parts[0]=='src' and '..' not in parts and entry.name.endswith(('.h','.hpp','.inc','.ipp')):
                        dest=tmp/entry.name
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        dest.write_bytes(files.extractfile(entry).read())
            assert arc.wait()==0
        flags=[flag.replace(str(ROOT/'src'),str(tmp/'src')) for flag in flags]
        flags.append('-DROUND5_LIBS')
    source=(subprocess.check_output(['git','show',BASE+':src/validation.cpp'],cwd=ROOT)
            if previous else (ROOT/'src/validation.cpp').read_bytes())
    start=source.index(b'static void FinalizeEraCrossing(')
    (tmp/'crossing.inc').write_bytes(source[start:source.index(b'\n}\n',start)+3])
    flags.extend(['-I',str(tmp)])
    obj,exe=tmp/'chronicle.o',tmp/'chronicle'
    link[link.index(old)] = str(obj)
    link[link.index('-o')+1] = str(exe)
    subprocess.run([*flags,'-c',HERE/'chronicle.cpp','-o',obj],cwd=directory,check=True)
    subprocess.run(link_command(link),cwd=directory,check=True)
    return exe


def fixtures():
    # Test-only wallets. Pass signed bytes to the private program via a pipe only.
    a,b=sdk.create_wallet(),sdk.create_wallet()
    try:
        for name,address in [('single',a.address),('joint',sdk.joint_address(a.address,b.address))]:
            source=dict(txid=('11' if name=='single' else '22')*32,vout=0,
                        address=address,value=1_000_000)
            plan=sdk.payment(source,b.address,10000,137) if name=='single' else sdk.split(source,137)
            shares=[sdk.sign_plan(w,plan) for w in ([a] if name=='single' else [a,b])]
            raw=bytes.fromhex(sdk.combine(plan,shares)['hex'])
            lock=sdk.lock_hex(address)
            yield name,lock,raw.hex()
            for i in range(len(shares)):
                start=47+3740*i
                for label,j,mask in [('bad-proof',start,1), ('chronicle-bit',start+2420,0x20)]:
                    changed=bytearray(raw)
                    if label=='chronicle-bit':
                        assert changed[j]==0x41
                    changed[j]^=mask
                    yield f'{name}-{label}-{i}',lock,changed.hex()
    finally:
        sdk.destroy_wallet(a)
        sdk.destroy_wallet(b)


def run(directory,previous,vectors):
    directory=directory.resolve()
    binary=directory/'src/bitcoind'
    fingerprint=sha256(binary.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix='chronicle-') as tmp:
        folder=Path(tmp).resolve()
        executable=build(directory,folder,previous)
        rows=subprocess.check_output([executable],cwd=folder,text=True,timeout=90,
                    input=''.join(' '.join(v)+'\n' for v in vectors)).splitlines()
    assert fingerprint==sha256(binary.read_bytes()).hexdigest()
    result=dict(daemon_sha256=fingerprint,library_version='round5' if previous else 'round6',
                network_startup=False,params=[],ordinary=[],window=[],number=[],pq=[],maturity=[])
    for row in rows:
        kind,*values=row.split('\t')
        if kind=='params':
            name,genesis,chronicle,oldGrace,newGrace,policy=values
            assert (genesis,chronicle,oldGrace,newGrace)==('1','15000' if previous else '1','0','72')
            data=dict(network=name,genesis_height=int(genesis),chronicle_height=int(chronicle),
                      genesis_grace=int(oldGrace),chronicle_grace=int(newGrace),policy_num_bytes=int(policy))
        elif kind=='window':
            name,h,grace,genesis,chronicle,clears=values
            assert int(clears)==int(h=='0')
            assert (grace=='1')==(not previous and int(h)<73)
            assert (genesis=='1')==(h=='0') and (chronicle=='1')==(h=='0' and not previous)
            data=dict(network=name,height=int(h),in_chronicle_window=grace=='1',
                      clear_calls_per_test_counter=int(clears),
                      crossing_on_next_height=dict(genesis=genesis=='1',chronicle=chronicle=='1'))
        elif kind=='ordinary':
            name,h,enabled,limit,substr,mul,div,version,encoding,v1,v2=values
            assert (enabled=='1')!=previous and int(limit)==(750000 if previous else 32000000)
            data=dict(network=name,height=int(h),chronicle=enabled=='1',consensus_num_bytes=int(limit),
                      op_substr=substr,op_2mul=mul,op_2div=div,op_ver=version,
                      ordinary_hash_type_0x61=encoding,nonminimal_push_v1=v1,nonminimal_push_v2=v2)
        elif kind=='number':
            length,status=values
            data=dict(op='OP_BIN2NUM',bytes=int(length),result=status)
        elif kind=='maturity':
            name,depth=values
            data=dict(network=name,coinbase_maturity=int(depth))
        elif kind=='pq':
            case,era,flags,consensus,reason=values
            assert reason==('pq-encoding' if 'chronicle-bit' in case else
                            'pq-signature' if 'bad-proof' in case else 'ok'),(case,reason)
            data=dict(case=case,utxo_after_chronicle=era=='1',global_chronicle=flags=='1',
                      consensus=consensus=='1',result=reason)
        else:
            raise AssertionError(kind)
        result[kind].append(data)
    assert sorted(p['network'] for p in result['params'])==sorted(
        ['xchain-pq-v4','xchain-pq-fast-v4','xchain-pq-load-v4'])
    assert len(result['ordinary'])==9 and len(result['window'])==15 and len(result['number'])==2
    assert len(result['pq'])==8*len(vectors)==64
    if not previous:
        assert sorted(r['coinbase_maturity'] for r in result['maturity'])==[100]*4+[500]*3
    result['ordinary_lock_pq_spend']='pq-key-lock'
    return result


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('enable test assertions')
    parser=argparse.ArgumentParser()
    parser.add_argument('--build',type=Path,required=True)
    parser.add_argument('--previous',type=Path)
    args=parser.parse_args()
    assert sdk.network=='xchain-pq-fast-v4'
    vectors=list(fixtures())
    current=run(args.build,False,vectors)
    old=None
    if args.previous:
        # The round-five libraries require v3 signatures. Use the original
        # cases in their own process so the imported v4 SDK cannot leak in.
        archived = subprocess.check_output(
            [sys.executable, '-B', '-m', 'xchain.round7.regress', 'eras', 'before',
             '--build', str(args.previous.resolve(strict=True))], cwd=ROOT, text=True)
        old=json.loads(archived)['results']
    if old:
        assert current['pq']==old['pq']
    print(json.dumps(dict(previous=old,current=current,matching_pq_rows=len(current['pq']) if old else None,
                          synthetic_era_pairs=True,passed=True),indent=2))
