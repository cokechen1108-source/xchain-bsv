"""Two real node processes through an authenticated P2P relay on loopback."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import localnet as net
from test_localnet import LOCK


def identity(label):
    # Short-lived, one-run identities. Only public certificates are exchanged.
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,label)])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(minutes=10))
            .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
            .sign(key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    return (cert.public_bytes(pem).decode(),key.private_bytes(pem, serialization.PrivateFormat.PKCS8,
                                                            serialization.NoEncryption()).decode())


@contextmanager
def link(local, remote, mode, port, target, service='p2p'):
    env = dict(PATH=os.environ['PATH'], XCHAIN_LINK_SERVICE=service, XCHAIN_TLS_KEY_PEM=local[1],
               XCHAIN_TLS_CERT_PEM=local[0], XCHAIN_PEER_CERT_PEM=remote[0])
    proc = subprocess.Popen(['node', str(Path(__file__).with_name('peer_link.mjs')),
                             mode,str(port),str(target)], env=env, stdout=subprocess.PIPE,
                            stdin=subprocess.DEVNULL)
    try:
        if not select.select([proc.stdout],[],[],10)[0] or proc.stdout.readline()!=b'ready\n':
            raise RuntimeError('relay not ready')
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)
        proc.stdout.close()


def main():
    d = os.environ['XCHAIN_DAEMON']
    root = Path(tempfile.mkdtemp(prefix='link-'))
    one,two,listen,dial = net.free_ports(4)
    alice,bob,other = map(identity,['test-A','test-B','test-other'])
    with net.running(d,root/'A',p2p=one) as a, link(alice,bob,'listen',listen,one):
        for local, expected in [(other,alice),(bob,other)]:
            with link(local,expected,'dial',dial,listen):
                with socket.create_connection((net.HOST,dial),5) as s:
                    try:
                        s.sendall(b'test')
                        net.check(s.recv(1)==b'', 'unpaired link')
                    except ConnectionResetError:
                        pass
                net.check(a('getconnectioncount')==0, 'unexpected peer')
        print('PASS rejected unknown client and wrong server certificate')
        with link(bob,alice,'dial',dial,listen):
            with net.running(d,root/'B',p2p=two,peers=[dial]) as b:
                net.wait_for(lambda:a('getconnectioncount')==b('getconnectioncount')==1,'TLS pairing')
                for _ in range(12):
                    net.mine(a,LOCK)
                net.wait_tip(b,a('getbestblockhash'))
                net.mine(b,LOCK)
                net.wait_tip(a,b('getbestblockhash'))
                print(json.dumps(dict(transport='mutual TLS 1.3',height=a('getblockcount'),
                                      tip=a('getbestblockhash'),bidirectional=True)))
        net.wait_for(lambda:a('getconnectioncount')==0,'shutdown')
        net.mine(a,LOCK)
        with link(bob,alice,'dial',dial,listen), net.running(d,root/'B',p2p=two,peers=[dial]) as b:
            net.wait_tip(b,a('getbestblockhash'))
            print('PASS paired link restart and missed block recovery')
            import secrets
            from pq import Key
            from tx import lock, p2pk
            from stratum import serve
            from stratum_miner import Miner
            host, worker = identity('pool'), identity('miner')
            secret = secrets.token_hex(20)
            incoming, outgoing = net.free_ports(2)
            with serve(a,lock(p2pk(Key().public)),'lab.worker',secret) as (_,poolport), \
                 link(host,worker,'listen',incoming,poolport,'stratum'):
                with link(worker,host,'dial',outgoing,incoming,'p2p'):
                    with socket.create_connection((net.HOST,outgoing),5) as sock:
                        try:
                            sock.sendall(b'test')
                            net.check(sock.recv(1)==b'', 'cross-service link allowed')
                        except ConnectionResetError:
                            pass
                with link(worker,host,'dial',outgoing,incoming,'stratum'), Miner(outgoing) as miner:
                    miner.login(secret)
                    miner.submit(miner.solve())
                    net.wait_tip(b,a('getbestblockhash'))
                    net.check(a('getblockcount')==15, 'Stratum encrypted link')
                    print('PASS distinct Stratum and P2P links, software block at height 15')


if __name__=='__main__':
    main()
