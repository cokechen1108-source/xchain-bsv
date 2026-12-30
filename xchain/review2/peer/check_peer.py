"""Offline command guards and native socket admission. No field seal or field traffic."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from xchain.round7.probe_link import link_command


def check(ok, case):
    if not ok:
        raise AssertionError(case)


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), sort_keys=True), flush=True)


def build_probe(build, work):
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'bitcoind'],
                                       cwd=build, text=True).splitlines()
    entry, = [shlex.split(c) for c in commands if ' -c ' in c and '/src/bitcoind.cpp' in c]
    link = shlex.split(commands[-1])
    check(link[:2] == [':', '&&'] and link[-2:] == ['&&', ':'], 'unexpected linker')
    link = link[2:-2]
    obj, = [word for word in link if word.endswith('/bitcoind.cpp.o')]
    check(link[link.index('-o') + 1] == 'src/bitcoind', 'unexpected binary')
    output = work/'admission'
    probe = Path(__file__).with_name('admission.cpp').resolve()
    subprocess.run([*entry[:entry.index('-MD')], '-c', probe, '-o', work/'admission.o'],
                   cwd=build, check=True)
    link[link.index(obj)] = work/'admission.o'
    link[link.index('-o') + 1] = output
    subprocess.run(link_command(link), cwd=build, check=True)
    return output


def command_checks(daemon, work):
    data = work/'empty'
    data.mkdir(mode=0o700)
    with socket.socket() as one, socket.socket() as two:
        for sock in (one, two):
            sock.bind(('127.0.0.1', 0))
        port, rpc = one.getsockname()[1], two.getsockname()[1]
    lan = ['-pqlan=192.168.50.10/28']
    peer = '-pqpeer=192.168.50.11'
    seal = 'requires a mined -pqgenesis seal'
    cases = [
        ('missing-list', lan, 'requires at least one explicit -pqpeer'),
        ('no-lan', [peer], '-pqpeer requires -pqlan'),
        ('fast', ['-pqfast=1', peer], '-pqpeer requires -pqlan'),
        ('load', ['-pqfast=1', '-pqbench8336=1', peer], '-pqpeer requires -pqlan'),
        ('duplicate', [*lan, peer, peer], 'Invalid -pqpeer'),
        ('unlisted-outbound', [*lan, peer, f'-connect=192.168.50.12:{port}'],
         'target must be listed'),
        ('valid-list-before-seal', [*lan, peer], seal),
        ('valid-multiple-before-seal', [*lan, peer, '-pqpeer=192.168.50.13',
                                         f'-connect=192.168.50.13:{port}'], seal),
    ]
    for value in ('', '192.168.50.0', '192.168.50.15', '192.168.50.10',
                  '192.168.50.16', '192.168.50.11:1234', '192.168.50.11/32',
                  '192.168.50.011', '127.0.0.1', '::1', 'localhost', '*'):
        cases.append(('invalid-'+value, [*lan, peer, '-pqpeer='+value], 'Invalid -pqpeer'))
    for case, flags, reason in cases:
        # No genesis proof and no configuration file. Even valid peer lists
        # must stop at the subsequent seal check, before opening a listener.
        result = subprocess.run([daemon, '-xchainpq=1', f'-datadir={data}', f'-port={port}',
                                 f'-rpcport={rpc}', *flags], env={'HOME': str(work)}, cwd=work,
                                capture_output=True, text=True, timeout=5)
        check(result.returncode == 1 and 'PQ startup rejected:' in result.stderr
              and reason in result.stderr and not any(data.iterdir()), case)
        emit('startup', case=case, stopped_at=reason, data_untouched=True)


def admitted(probe, conn, peers):
    result = subprocess.check_output(
        [probe, '-pqlan=127.0.0.1/24', *['-pqpeer='+ip for ip in peers]],
        stdin=conn, timeout=5)
    check(result in (b'admit\n', b'deny\n'), 'native admission result')
    return result == b'admit\n'


def socket_checks(probe):
    # This host needs no second interface. Keep the same actual TCP source,
    # and test two different lists for the same subnet. No spoofed packets.
    for case, peers, expected in [('named', ['127.0.0.1'], b'ok'),
                                  ('same-subnet-unlisted', ['127.0.0.2'], b''),
                                  ('empty', [], b'')]:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(5)
            with socket.create_connection(listener.getsockname(), timeout=5) as client:
                conn, address = listener.accept()
                with conn:
                    check(address[0] == '127.0.0.1', 'loopback source')
                    if admitted(probe, conn, peers):
                        conn.sendall(b'ok')
                with client.makefile('rb') as stream:
                    check(stream.read(3) == expected, case)
                emit('native-admission', case=case, accepted=bool(expected),
                     source=address[0], peers=peers, real_loopback_socket=True)
    emit('native-in-memory', listed=2, unlisted_same_subnet='denied',
         outside='denied', changed_source_port='same decision', fast_only='127.0.0.1')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    binary = (args.build/'src/bitcoind').resolve(strict=True)
    before = hashlib.sha256(binary.read_bytes()).hexdigest()
    lab = Path(tempfile.mkdtemp(prefix='peer-', dir=args.scratch)).resolve()
    command_checks(binary, lab)
    socket_checks(build_probe(args.build, lab))
    check(before == hashlib.sha256(binary.read_bytes()).hexdigest(), 'daemon changed')
    emit('complete', passed=True, daemon_sha256=before, field_daemon=False)
