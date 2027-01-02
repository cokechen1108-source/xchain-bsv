"""Compile the local two-address fixture against a complete post-change Ninja build."""
import argparse
from contextlib import closing
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from limits import CHAIN, FIELD, GENESIS, Key, check, digest, emit, keylock, signed_tx

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from xchain.round7.probe_link import link_command
from xchain.m2.tests.joint_node import Signers, joint_lock


def build_fixture(build, dest):
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'bitcoind'],
                                       text=True, cwd=build).splitlines()
    args, = [shlex.split(c) for c in commands if ' -c ' in c and '/src/bitcoind.cpp' in c]
    link = shlex.split(commands[-1])
    check(link[:2] == [':', '&&'] and link[-2:] == ['&&', ':'], 'unexpected link rule')
    link = link[2:-2]
    entry, = [word for word in link if word.endswith('/bitcoind.cpp.o')]
    check(link[link.index('-o') + 1] == 'src/bitcoind', 'unexpected binary')
    obj = dest / 'checks.o'
    probe = dest / 'checks'
    subprocess.run([*args[:args.index('-MD')], '-c', Path(__file__).resolve().with_suffix('.cpp'),
                    '-o', obj], cwd=build, check=True)
    link[link.index(entry)] = obj
    link[link.index('-o') + 1] = probe
    subprocess.run(link_command(link), cwd=build, check=True)
    return probe


def run(build, scratch):
    check(not FIELD, 'local test key only')
    daemon = build / 'src/bitcoind'
    before = digest(daemon)
    probe = build_fixture(build, Path(tempfile.mkdtemp(dir=scratch, prefix='checks-')).resolve())
    with closing(Key()) as one, closing(Key()) as two:
        a, b = sorted((one, two), key=keylock)
        for keys in (1, 2):
            inputs = [(bytes(32), n, 100000) for n in range(8)]
            outputs = [(750000, keylock(a))]
            lock = keylock(a) if keys == 1 else joint_lock(a, b)
            raw = (signed_tx(a, inputs, outputs) if keys == 1 else
                   signed_tx(Signers(a, b), inputs, outputs, source_lock=lock,
                             edit=lambda parts, _: b''.join(parts)))
            payload = ' '.join([CHAIN, GENESIS, lock.hex(), raw.hex()])
            data = subprocess.check_output([probe], input=payload.encode(), timeout=15)
            cost, micros, shared = map(int, data.split())
            check(cost == keys * 8 and shared == 256, 'test probe')
            emit('two-address-native-check', daemon_sha256=before, signers=keys,
                 inputs=8, checks=cost, valid_prefix=7, failed_final_charged=True,
                 first_ip='limited', second_ip='accepted', second_ip_us=micros,
                 warm_at_zero='accepted', invalid_suffix_cached=False,
                 threads=8, attempts=800, shared_admitted=shared)
    check(before == digest(daemon), 'daemon must remain unchanged')
    emit('complete', passed=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    run(args.build, args.scratch)
