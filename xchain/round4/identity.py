"""Local startup and version-handshake checks. No sealed genesis or P2P outside loopback."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'m1'))
from accept import CHAIN, GENESIS, HOST, check, double, node, ports, report, wait
from ..m2.pq_network import FAST_HASH, LOAD_HASH
from ..round3.isolation import foreign_peer


def failed_start(daemon, root, case, flags, reasons):
    path = root/case
    path.mkdir(mode=0o700)
    result = subprocess.run([str(daemon), '-xchainpq=1', '-datadir='+str(path), *flags],
                            cwd=path, env={'PATH':os.environ['PATH'], 'HOME':str(path)},
                            text=True, capture_output=True, timeout=8)
    line = result.stderr.strip()
    check(result.returncode == 1 and all(reason in line for reason in reasons)
          and not any(path.iterdir()), (case, result.returncode, line[:240]))
    report(case, exit_code=result.returncode, rejected=True, diagnostic=line, untouched=True)


def fixture(daemon, root, target, rpc, kind):
    # Capture the current fast network version on loopback. Change only its
    # advertised identity for the negative fixture; both nodes keep their
    # real genesis, compiled magic, script domain, and unmodified PoW rules.
    with socket.socket() as listener:
        listener.bind((HOST,0))
        listener.listen(1)
        listener.settimeout(15)
        with node(daemon, root/kind, ports(1)[0], listener.getsockname()[1],
                  expected_genesis=FAST_HASH):
            peer, addr = listener.accept()
            with peer, peer.makefile('rb') as file:
                peer.settimeout(10)
                head = file.read(24)
                count = int.from_bytes(head[16:20],'little')
                check(addr[0]==HOST and head[:4].hex()=='87b28d6c' and 32<count<4096 and
                      head[4:16]==b'version'+bytes(5),'version frame')
                payload = file.read(count)
                check(len(payload)==count and double(payload)[:4]==head[20:] and
                      payload[-32:][::-1].hex()==FAST_HASH,'actual outgoing genesis')
                field = bytes.fromhex(LOAD_HASH)[::-1] if kind=='different' else b''
                body = payload[:-32]+field
                packet = head[:16]+len(body).to_bytes(4,'little')+double(body)[:4]+body
                log = root/'a'/CHAIN/'bitcoind.log'
                offset = log.stat().st_size
                with socket.create_connection((HOST,target),timeout=8) as target_link:
                    target_link.sendall(packet)
                    try:
                        check(target_link.recv(1)==b'', 'unexpected reply before rejection')
                    except ConnectionResetError:
                        pass
                def diagnostic():
                    with log.open('rb') as stream:
                        stream.seek(offset)
                        return next((line for line in stream.read().decode(errors='replace').splitlines()
                                     if 'PQ 创世指纹' in line), '')
                wait(lambda: bool(diagnostic()), 'missing identity log', seconds=8)
                line = diagnostic()
                check(FAST_HASH in line and '断开连接' in line and
                      (LOAD_HASH in line if field else '对端字节数=0' in line), line)
                wait(lambda: not rpc('getpeerinfo'), 'peer still active')
                report(kind, fixture='loopback version identity field only', disconnected=True,
                       peers=0, diagnostic=line[line.index('PQ 创世指纹'):])


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--daemon',type=Path,required=True)
    cli.add_argument('--previous',type=Path,help='optional previous v3 loopback binary')
    args=cli.parse_args()
    daemon=args.daemon.resolve(strict=True)
    check(GENESIS==FAST_HASH,'use fast-v4 without other test environment flags')
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp).resolve()
        failed_start(daemon,root,'missing-expected',['-pqgenesis='+'0'*96],['-pqexpected','预期创世指纹'])
        failed_start(daemon,root,'mismatched-expected',['-pqfast=1','-pqexpected='+LOAD_HASH],
                     ['创世指纹不一致',FAST_HASH,LOAD_HASH])
        a,b=ports(2)
        with node(daemon,root/'a',a,expected_genesis=FAST_HASH) as rpc:
            for kind in ('different','absent'):
                fixture(daemon,root,a,rpc,kind)
            if args.previous:
                # A v3 frame now has foreign magic. Its native IP ban must
                # stay on a separate fixture from the same-IP v4 positive test.
                other, = ports(1)
                with node(daemon,root/'v4-target',other,expected_genesis=FAST_HASH) as isolated:
                    foreign_peer(args.previous,root/'v3-before',other,isolated,'91b44d63',['-pqfast=1'])
                report('previous-v3',disconnected=True,reason='v3 wire magic is not v4')
            with node(daemon,root/'b',b,a,expected_genesis=FAST_HASH) as peer:
                wait(lambda: all(len(f('getpeerinfo'))==1 and
                                 f('getpeerinfo')[0]['version']>0 for f in (rpc,peer)),
                     'valid peers not connected')
                check(rpc('getblockhash',0)==peer('getblockhash',0)==FAST_HASH,'positive identity')
                report('same-expected', connected=True, genesis=FAST_HASH, chain=CHAIN)
    report('complete', passed=True, sealed_chain=False, daemon=sha256(daemon.read_bytes()).hexdigest())


if __name__=='__main__':
    main()
