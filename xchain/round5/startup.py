"""Compile the private startup test in a temporary directory using a trusted Ninja tree."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
from struct import pack
import subprocess
import tempfile

from ..round3.genesis import coinbase_parts, hash256, target

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BITS = 0x207fffff
FUTURE = '创世时间在未来，请等本机时钟自然追上，不要改系统时间或证明'
PIN = '请用 -pqexpected 显式指定经独立核对的预期创世指纹（64 位小写十六进制）'
WORK = 'Invalid PQ genesis hash or proof of work'


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def section(text, start, end):
    require(text.count(start) == 1, 'inspect the changed node source before regenerating fixtures')
    pos = text.index(start)
    return text[pos:text.index(end, pos) + len(end)]


def fragments(tmp):
    src = ROOT/'src'
    node = (src/'bitcoind.cpp').read_text()
    params = (src/'chainparams.cpp').read_text()
    check = section(node, '    if (!fast && gArgs.GetArg("-pqgenesis", "").empty())',
                    'throw std::runtime_error("'+FUTURE+'");\n    }\n')
    require('if (!fast && genesis.GetBlockTime() > GetTime())' in check, 'time condition changed')
    original = (section(params, 'static CBlock CreateGenesisBlock(const char *pszTimestamp,', '\n}\n')
                + section(params, 'static CBlock ClosedGenesis() {', '\n}\n'))
    require(original.count('0x1a0290ef') == 1, 'unexpected startup target')
    (tmp/'genesis.inc').write_text(original.replace('0x1a0290ef', hex(BITS)))
    (tmp/'startup.inc').write_text(check)
    require((tmp/'startup.inc').read_bytes() in (src/'bitcoind.cpp').read_bytes(), 'not byte exact')
    return dict(startup_sha256=digest(tmp/'startup.inc'), startup_byte_exact=True,
                source_sha256={s:digest(src/s) for s in ('bitcoind.cpp','chainparams.cpp')},
                private_target_change=['0x1a0290ef', hex(BITS)])


def build(directory, tmp):
    commands = subprocess.check_output(['ninja','-t','commands','bitcoind'], cwd=directory,
                                       text=True).splitlines()
    flags, = [shlex.split(line) for line in commands if ' -c ' in line and 'src/bitcoind.cpp' in line]
    link = shlex.split(commands[-1])
    require(flags[-2]=='-c' and Path(flags[-1]).resolve()==ROOT/'src/bitcoind.cpp' and
            link[:2]==[':','&&'] and link[-2:]==['&&',':'], 'check local Ninja build')
    link = link[2:-2]
    old = flags[flags.index('-o')+1]
    require(old.endswith('/bitcoind.cpp.o') and link.count(old)==1 and
            link[link.index('-o')+1]=='src/bitcoind', 'unexpected link command')
    obj, exe = tmp/'startup.o', tmp/'startup'
    link[link.index(old)] = str(obj)
    link[link.index('-o')+1] = str(exe)
    subprocess.run([*flags[:flags.index('-MD')],'-I',tmp,'-c',HERE/'startup.cpp','-o',obj],
                   cwd=directory,check=True)
    subprocess.run(link,cwd=directory,check=True)
    return exe


def validate_fixture(seal, stamp, meets_target):
    require(len(seal)==96 and int(seal[:8],16)==stamp, 'bad fixture format')
    left,right = coinbase_parts()
    root = hash256(left+bytes.fromhex(seal[16:32])+right)
    header = pack('<I32s32sIII',1,bytes(32),root,stamp,BITS,int(seal[8:16],16))
    actual = hash256(header)[::-1].hex()
    require(actual==seal[32:] and (int(actual,16)<=target(BITS))==meets_target,'fixture work')
    return dict(hash=actual,nonce=int(seal[8:16],16),meets_test_target=meets_target)


def run(directory, tmp):
    daemon = directory/'src/bitcoind'
    before = digest(daemon)
    evidence = fragments(tmp)
    exe = build(directory, tmp)
    lines = subprocess.check_output([exe],cwd=tmp,text=True,timeout=20).splitlines()
    first,*rows = lines
    label,stamp,valid,invalid = first.split('\t')
    stamp = int(stamp)
    require(label=='fixture','missing fixture')
    fixtures = [validate_fixture(valid,stamp,True),validate_fixture(invalid,stamp,False)]
    errors = {'future':FUTURE, 'equal':'accepted','past':'accepted',
              'missing-proof':'Closed PQ v4 requires a mined -pqgenesis seal',
              'malformed-proof':'Invalid PQ genesis seal','wrong-hash':WORK,
              'insufficient-work':WORK,'missing-pin':PIN,'invalid-pin':PIN,
              'different-pin':f'创世指纹不一致，拒绝启动。本机={valid[32:]} 预期={invalid[32:]}'}
    results = []
    for row in rows:
        case,now,value = row.split('\t')
        offset = stamp-int(now)
        require(errors.pop(case)==value and offset=={'equal':0,'past':-300}.get(case,1),case)
        results.append(dict(case=case,genesis_minus_clock_s=offset,output=value))
    require(not errors,'missing cases')
    # The production executable must reject unknown options and the low-work fixture.
    denied = []
    for case, opts, reason in [
        ('unknown-option',['-pqtestfixture=1'],'Unsupported -xchainpq argument'),
        ('private-proof',['-pqgenesis='+valid,'-pqexpected='+valid[32:]],WORK)]:
        data = tmp/case
        data.mkdir(mode=0o700)
        result = subprocess.run([daemon,'-xchainpq=1','-datadir='+str(data),*opts],
                                env={'PATH':os.environ['PATH'],'HOME':str(tmp)},
                                cwd=data,timeout=8,capture_output=True,text=True)
        require(result.returncode==1 and reason in result.stderr and not any(data.iterdir()),case)
        denied.append(dict(case=case,exit_code=result.returncode,message=result.stderr.strip(),
                           untouched=True))
    require(before==digest(daemon),'production binary changed')
    return dict(**evidence, daemon_sha256=before,stamp=stamp,fixtures=fixtures,
                test_process=results,production_rejections=denied,
                production_genesis_solved=False,passed=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--build',required=True,type=Path)
    args=cli.parse_args()
    with tempfile.TemporaryDirectory(prefix='round5-clock-') as work:
        print(json.dumps(run(args.build.resolve(),Path(work).resolve()),ensure_ascii=False,indent=2))
