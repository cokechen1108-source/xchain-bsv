"""Crash and rejoin only a child created here, in a new fast-chain directory."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException
from hashlib import sha256
import signal
import subprocess

from xchain.recovery.fixture import check, command, environment, lab, log, node, setup
from xchain.recovery.cold_restart import agree, produce


@contextmanager
def verified_child(binary, data, upstream, expected, *, crash):
    if crash:
        data.mkdir(mode=0o700)
    else:
        check(data.is_dir() and not data.is_symlink(), 'same directory required')
    port, p2p = lab.ports(2)
    argv = command(binary, data, port) + [f'-port={p2p}', f'-connect=127.0.0.1:{upstream}']
    folder = data/lab.FAST_CHAIN
    debug = folder/'bitcoind.log'
    offset = 0 if crash else debug.stat().st_size
    transport = lab.Loopback(HTTPConnection, port,
                             lambda: (folder/'.cookie').read_bytes().strip(), None)

    def read(method, *args):
        reply = transport.exchange(dict(method=method, params=args, id=1), 10, allow_error=True)
        if reply.get('error', None) and reply['error'].get('code') == -28:
            raise BlockingIOError('warming up')
        check(reply['id'] == 1 and not reply.get('error'), 'test child query failed')
        return reply['result']

    with (data.parent/('child.err' if crash else 'recovered.err')).open('xb') as err:
        child = subprocess.Popen(argv, cwd=data, env=environment(data), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=err)
    try:
        def fresh():
            check(child.poll() is None, 'child ended during startup')
            try:
                with debug.open('rb') as stream:
                    stream.seek(offset)
                    if b'Generated RPC authentication cookie ' not in stream.read():
                        return False
                return (folder/'bitcoind.pid').read_text().strip() == str(child.pid)
            except FileNotFoundError:
                return False
        # The last process was deliberately killed. Never pin its stale cookie.
        lab.wait(fresh, 'new credential generation and matching child PID')

        def joined():
            check(child.poll() is None, 'child exited')
            try:
                return read('getbestblockhash') == expected
            except (OSError, HTTPException):
                return False
        lab.wait(joined, 'own child initial sync')
        check(read('getblockhash', 0) == lab.FAST_GENESIS and
              read('getblockchaininfo')['chain'] == lab.FAST_CHAIN and
              read('getconnectioncount') == 1 and not read('getrawmempool'), 'wrong test network')
        check(int((folder/'bitcoind.pid').read_text().strip()) == child.pid and
              child.poll() is None, 'child identity mismatch')
        yield read
        if crash:
            transport.close()
            child.kill()
            check(child.wait(timeout=20) == -signal.SIGKILL, 'fault not exercised')
        else:
            read('stop')
            check(child.wait(timeout=30) == 0, 'recovered node shutdown')
    finally:
        transport.close()
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def run():
    binary, root = setup('interruption-')
    pa, pb = lab.ports(2)
    with closing(lab.Key()) as key, node(binary, root/'A', 'source', p2p=pa) as a:
        lock = lab.keylock(key)
        for _ in range(16):
            tip = lab.mine(a, lock)
        with verified_child(binary, root/'B', pa, tip, crash=True) as b:
            agree((a, b), 'before-crash', 16, tip)
        lab.wait(lambda: a('getconnectioncount') == 0, 'disconnect')
        log('interrupted', at=16, ownChild=True, pending=0, sameHost=True)
        for _ in range(3):
            tip = lab.mine(a, lock)
        with verified_child(binary, root/'B', pa, tip, crash=False) as b:
            agree((a, b), 'rejoin', 19, tip)
            tip = produce((a, b), 'post-crash', lock, 20, tip)
        with node(binary, root/'B', 'normal', p2p=pb, peer=pa) as b:
            agree((a, b), 'normal', 20, tip)
            chain = sha256()
            for h in range(1, 21):
                block = a('getblockhash', h)
                raw = bytes.fromhex(a('getblock', block, 0))
                check(block == b('getblockhash', h) and
                      bytes.fromhex(b('getblock', block, 0)) == raw, 'body mismatch')
                chain.update(sha256(raw).digest())
    log('interruption', sameDirectory=True, compared=20, digest=chain.hexdigest(),
        newBlockSynchronized=True, cleanRestart=True, stopped=True, powerLoss=False)


if __name__ == '__main__':
    run()
