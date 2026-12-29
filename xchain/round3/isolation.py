"""Replay the real v2/other loopback version packets into an isolated v3 node."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'m1'))
from accept import HOST, LOAD, Key, check, double, keylock, mine, node, ports, report, wait
from ..pr1.chain.check_chain import joint_lock, policy, spend
from ..m2.mining import stratum
from .genesis import header, hash256


def foreign_peer(old, path, port, rpc, magic, flags):
    # Relay the old binary's actual first message byte-for-byte to the new peer.
    path.mkdir(mode=0o700)
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.settimeout(25)
        listener.listen(1)
        rpcport, p2p = ports(2)
        args = [str(old.resolve()), '-xchainpq=1', '-datadir=' + str(path),
                f'-rpcport={rpcport}', f'-port={p2p}', f'-connect={HOST}:{listener.getsockname()[1]}']
        proc = subprocess.Popen(args + flags, cwd=path, env={'HOME': str(path), 'PATH': os.environ['PATH']},
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        try:
            source, _ = listener.accept()
            with source, socket.create_connection((HOST, port), timeout=8) as target:
                source.settimeout(8)
                with source.makefile('rb') as buf:
                    header = buf.read(24)
                    check(header[:4].hex() == magic and header[4:11] == b'version', 'foreign wire')
                    size = int.from_bytes(header[16:20], 'little')
                    check(0 < size < 4096, 'version size')
                    payload = buf.read(size)
                    check(double(payload)[:4] == header[20:24], 'version checksum')
                    target.sendall(header + payload)
                    try:
                        check(target.recv(1) == b'', 'new node replied to old version')
                    except ConnectionResetError:
                        pass
                wait(lambda: not rpc('getpeerinfo'), 'old peer disconnected')
                report('foreign-peer', binary_sha256=sha256(old.read_bytes()).hexdigest(),
                       old_magic=header[:4].hex(), old_message='version',
                       via='loopback relay', disconnected=True, peers=0)
        finally:
            proc.terminate()
            proc.wait(timeout=30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--v2', type=Path, required=True)
    args = parser.parse_args()
    check(LOAD == '0', 'target must be fast-v3')
    for spec in ('10.0.0.0/24','10.0.0.255/24','192.168.50.8/30','192.168.50.11/30'):
        try:
            stratum.interface(spec)
        except ValueError:
            continue
        raise AssertionError('reserved address')
    check(str(stratum.interface('192.168.50.10/28'))=='192.168.50.10/28','LAN parser')
    try:
        stratum.PoolServer(None, None, None, None, pqlan='192.168.50.10/28')
    except ValueError as exc:
        check('只允许回环' in str(exc), 'closed-only bind')
    else:
        raise AssertionError('unexpected pool bind')
    report('pool-interface', denied_reserved=4, allowed_private_parser=True, fast_lan=False)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        wrong = '0'*32 + hash256(header(0, 0, bytes(8)))[::-1].hex()
        data = root/'unsealed'
        data.mkdir()
        result = subprocess.run([str(args.daemon.resolve()), '-xchainpq=1',
                                 '-datadir='+str(data), '-pqgenesis='+wrong, '-pqexpected='+wrong[32:]],
                                env={'HOME':str(root),'PATH':os.environ['PATH']},
                                cwd=root, timeout=6, capture_output=True, text=True)
        check(result.returncode == 1 and 'Invalid PQ genesis hash or proof' in result.stderr
              and not any(data.iterdir()),'invalid work')
        report('correct-digest-insufficient-work', rejected=True, untouched=True)
        port, = ports(1)
        with node(args.daemon,root/'target',port) as rpc:
            foreign_peer(args.v2,root/'v2',port,rpc,'c3b8da62',[])
            foreign_peer(args.v2,root/'v2fast',port,rpc,'b6c2a375',['-pqfast=1'])
            foreign_peer(args.daemon,root/'v3load',port,rpc,'835cb1f3',
                         ['-pqfast=1','-pqbench8336=1'])
            with closing(Key()) as k1, closing(Key()) as k2:
                a,b = sorted((k1,k2), key=keylock)
                for _ in range(106):
                    mine(rpc,keylock(a))
                funding, _ = policy(rpc,a,b)
                mine(rpc,keylock(a),[funding])
                pair = spend(rpc,funding,a,b)
                mine(rpc,keylock(a),pair)
                report('pool-outputs',single=len(keylock(a)),dual=len(joint_lock(a,b)),memo_value=0,
                       spend_confirmed=rpc('getblockcount')==108)
            report('network-isolation', passed=True)


if __name__ == '__main__':
    main()
