"""Regression for a short identity cooldown. Only talks to a fresh local fixture."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
import tempfile
import time

from ..round4.identity import CHAIN, FAST_HASH, HOST, LOAD_HASH, check, double, node, ports, wait


def local_version(daemon, root):
    with socket.socket() as sink:
        sink.bind((HOST,0))
        sink.listen(1)
        sink.settimeout(12)
        with node(daemon, root/'source', ports(1)[0], sink.getsockname()[1]):
            peer, addr = sink.accept()
            with peer,peer.makefile('rb') as sock:
                peer.settimeout(8)
                head = sock.read(24)
                size = int.from_bytes(head[16:20],'little')
                check(addr[0]==HOST and head[4:16]==b'version'+bytes(5) and 32<size<4096,'version')
                body = sock.read(size)
                check(body[-32:][::-1].hex()==FAST_HASH and double(body)[:4]==head[20:],'identity')
                return head[:16],body


def attempt(port, version, identity):
    header, original = version
    body = original[:-32]+identity
    frame = header+len(body).to_bytes(4,'little')+double(body)[:4]+body
    with socket.create_connection((HOST,port),timeout=4) as peer:
        try:
            peer.sendall(frame)
            return peer.recv(1)==b''
        except (ConnectionResetError,BrokenPipeError):
            return True


def run(daemon, root):
    port,other = ports(2)
    version = local_version(daemon,root)
    wrong = bytes.fromhex(LOAD_HASH)[::-1]
    correct = bytes.fromhex(FAST_HASH)[::-1]
    with node(daemon,root/'target',port,expected_genesis=FAST_HASH) as rpc:
        log = root/'target'/CHAIN/'bitcoind.log'
        check(not rpc('listbanned'),'prior ban')
        for i,identity in enumerate((b'',wrong,wrong,b'\x00',wrong),1):
            check(attempt(port,version,identity),'wrong identity not disconnected')
            if i<5:
                check(not rpc('listbanned'),'early ban')
        wait(lambda: bool(rpc('listbanned')),'no cooldown')
        started = time.monotonic()
        entry, = rpc('listbanned')
        check(entry['address']==HOST+'/32','source not exact')
        check(attempt(port,version,correct),'correct packet from banned IP was not blocked')
        wait(lambda: not rpc('listbanned'),'cooldown expiry',seconds=23)
        elapsed = time.monotonic()-started
        check(12<=elapsed<=22,'cooldown duration')
        with node(daemon,root/'peer',other,port,expected_genesis=FAST_HASH) as peer:
            wait(lambda: all(len(n('getpeerinfo'))==1 and n('getpeerinfo')[0]['version']>0
                             for n in (rpc,peer)), 'same source failed after expiry')
            lines = log.read_text(errors='replace').splitlines()
            messages = [s[s.index('PQ '):] for s in lines if 'PQ 创世指纹' in s or 'PQ identity cooldown' in s]
            check(sum('PQ 创世指纹' in m for m in messages)==2 and
                  sum('cooldown:' in m for m in messages)==1,'unexpected message volume')
            print(json.dumps(dict(daemon=sha256(daemon.read_bytes()).hexdigest(),attempts=5,
                malformed_lengths=[0,1],mismatches=3,ban=entry,correct_during_ban_rejected=True,
                duration_s=elapsed,post_expiry_handshake=True,messages=messages),ensure_ascii=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon',type=Path,required=True)
    with tempfile.TemporaryDirectory() as path:
        run(parser.parse_args().daemon,Path(path).resolve())
