"""Short-lived loopback nodes with fresh, owner-only test directories."""
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import os
from pathlib import Path
import subprocess
import tempfile

from xchain.review5.blocks import check, lab, log

WARNING = 'WARNING: -maxtipage='
LEAVE = 'Leaving InitialBlockDownload'


def setup(prefix):
    check(__debug__ and lab.HOST == '127.0.0.1' and not lab.FIELD and lab.CHAIN == lab.FAST_CHAIN,
          'isolated fast chain and assertions required')
    os.umask(0o077)
    base = Path(os.environ['LAB'])
    check(base.resolve(strict=True) == base and base.is_dir() and
          base.stat().st_uid == os.getuid() and not base.stat().st_mode & 0o077, 'private LAB required')
    root = Path(tempfile.mkdtemp(dir=base, prefix=prefix))
    binary = Path(os.environ['DAEMON']).resolve(strict=True)
    log('environment', network=lab.CHAIN, genesis=lab.GENESIS, run=root.name,
        binary=sha256(binary.read_bytes()).hexdigest())
    return binary, root


def command(binary, data, port):
    return [str(binary), '-xchainpq=1', '-pqfast=1', '-pqexpected='+lab.FAST_GENESIS,
            '-datadir='+str(data), '-rpcport='+str(port), '-minminingtxfee=0.00000001']


def environment(data):
    return {**{k: os.environ[k] for k in ('LANG', 'PATH', 'TMPDIR', 'LD_LIBRARY_PATH') if k in os.environ},
            'HOME': str(data)}


@contextmanager
def node(binary, data, stage, *, age=None, p2p=None, peer=None):
    data.mkdir(mode=0o700, exist_ok=True)
    port, = lab.ports(1)
    argv = command(binary, data, port)
    if p2p is not None:
        argv.append('-port='+str(p2p))
    if peer is not None:
        argv.append('-connect=127.0.0.1:'+str(peer))
    if age is not None:
        argv.append('-maxtipage='+str(age))
    directory = data/lab.CHAIN
    debug = directory/'bitcoind.log'
    offset = debug.stat().st_size if debug.exists() else 0
    transport = lab.Loopback(HTTPConnection, port, lambda: (directory/'.cookie').read_bytes().strip(), None)
    with (data.parent/(stage+'-'+data.name+'.err')).open('xb') as err:
        proc = subprocess.Popen(argv, cwd=data, env=environment(data), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=err)

    def rpc(method, *args, reject=False):
        check(proc.poll() is None, (stage, data.name, 'node exited', proc.returncode))
        reply = transport.exchange(dict(id=1, method=method, params=args), 20, allow_error=True)
        error = reply.get('error')
        if error and error.get('code') == -28:
            raise BlockingIOError('warming up')
        check(reply.get('id') == 1 and bool(error) == reject, (stage, data.name, method, error))
        return error if reject else reply['result']

    def ready():
        try:
            return rpc('getblockchaininfo')
        except (OSError, HTTPException):
            return False

    try:
        lab.wait(ready, 'startup '+stage)
        check(rpc('getblockchaininfo')['chain'] == lab.CHAIN and
              rpc('getblockhash', 0) == lab.FAST_GENESIS, 'wrong test chain')
        yield rpc
        rpc('stop')
        check(proc.wait(timeout=30) == 0, 'unclean test shutdown')
    finally:
        transport.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    # Examine the new process only. The same data directory survives cold restarts.
    with debug.open('rb') as stream:
        stream.seek(offset)
        lines = stream.read().decode(errors='replace').splitlines()
    warnings = [line for line in lines if WARNING in line]
    exits = [line for line in lines if LEAVE in line]
    changed = age is not None and int(age) != 86400
    check(len(warnings) == int(changed), (stage, data.name, 'warning count', len(warnings)))
    if changed:
        direction = 'relaxed' if int(age) > 86400 else 'tightened'
        check(all(word in warnings[0] for word in (WARNING+str(int(age))+' seconds', direction,
                  'network-wide shutdown', 'Remove -maxtipage and restart')), 'warning text')
    log('shutdown', stage=stage, node=data.name, age=age, warnings=warnings, ibdExit=exits,
        stopped=proc.returncode == 0)
