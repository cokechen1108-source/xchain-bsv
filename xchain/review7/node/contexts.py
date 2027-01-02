"""Native verification probe. Temporary keys and test payloads stay in memory."""
import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
import accept as lab
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from xchain.round7.probe_link import link_command


def build_probe(build, scratch):
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'bitcoind'],
                                       text=True, cwd=build).splitlines()
    compiler, = [shlex.split(c) for c in commands if ' -c ' in c and '/src/bitcoind.cpp' in c]
    link = shlex.split(commands[-1])
    lab.check(link[:2] == [':', '&&'] and link[-2:] == ['&&', ':'], 'link rule')
    link = link[2:-2]
    entry, = [word for word in link if word.endswith('/bitcoind.cpp.o')]
    lab.check(link[link.index('-o') + 1] == 'src/bitcoind', 'binary')
    path = Path(tempfile.mkdtemp(dir=scratch, prefix='contexts-')).resolve()
    obj, binary = path/'contexts.o', path/'contexts'
    subprocess.run([*compiler[:compiler.index('-MD')], '-c',
                    Path(__file__).resolve().with_suffix('.cpp'), '-o', obj], cwd=build, check=True)
    link[link.index(entry)] = obj
    link[link.index('-o') + 1] = binary
    subprocess.run(link_command(link), cwd=build, check=True)
    return binary


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    lab.check(not lab.FIELD and lab.LOAD == '0', 'fast fixture only')
    daemon = args.build/'src/bitcoind'
    digest = sha256(daemon.read_bytes()).hexdigest()
    binary = build_probe(args.build.resolve(), args.scratch.resolve())
    payload = [lab.CHAIN, lab.GENESIS]
    for index in range(3):
        with closing(lab.Key()) as key:
            lock = lab.keylock(key)
            raw = lab.signed_tx(key, [(bytes(32), index, 100000)], [(90000, lock)])
            payload.extend([lock.hex(), raw.hex()])
    checked = int(subprocess.check_output([binary], input=' '.join(payload).encode(), timeout=15))
    lab.check(checked == 96 and digest == sha256(daemon.read_bytes()).hexdigest(), 'native test')
    lab.report('contexts', threads=4, distinct_public_keys=3, alternating_pairs_per_thread=12,
               valid=48, invalid=48, queue_empty=checked, cache_store=False,
               daemon_sha256=digest, passed=True)
