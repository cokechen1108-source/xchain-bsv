"""Compare mined, fully pooled independent transactions on two local test nodes."""
import argparse
import base64
from contextlib import closing, contextmanager
from hashlib import sha256
import http.client
import json
import math
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[2]
FIFTH = 'ad31ba262ad5fb703cbe565367b77b1c152d2b50'
UNIT = 100000
FEE = 10000
CLOCK = time.monotonic_ns


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def harness(side, root):
    # Load the actual historical network constants and fixtures in a fresh
    # process. No cross-chain signature reuse or editing of old source files.
    src = ROOT
    if side == 'fifth':
        src = root / 'fixture'
        for name in ('xchain/m1/accept.py', 'xchain/m1/testkey.py', 'xchain/m2/pq_network.py'):
            target = src / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(subprocess.check_output(['git', 'show', FIFTH+':'+name], cwd=ROOT))
    sys.path.insert(0, str(src / 'xchain/m1'))
    import accept
    version = 'v3' if side == 'fifth' else 'v4'
    mode = 'load' if accept.LOAD == '1' else 'fast'
    require(not accept.FIELD and accept.HOST == '127.0.0.1'
            and accept.CHAIN == f'xchain-pq-{mode}-{version}', 'loopback only')
    return accept


@contextmanager
def origin(fx, binary, data, p2p, port):
    """Use a persistent HTTP session so each transaction gets its own RPC."""
    data.mkdir(mode=0o700)
    cmd = [str(binary), '-xchainpq=1', '-pqfast=1', '-debug=bench', f'-port={p2p}',
           f'-rpcport={port}', f'-datadir={data}', '-minminingtxfee=0.00000001']
    if fx.LOAD == '1':
        cmd.append('-pqbench8336=1')
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR', 'LD_LIBRARY_PATH')
           if k in os.environ}
    env['HOME'] = str(data)
    proc = subprocess.Popen(cmd, cwd=data, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL)
    cookie = data / fx.CHAIN / '.cookie'
    conn = http.client.HTTPConnection(fx.HOST, port, timeout=120)

    def rpc(method, *params):
        require(proc.poll() is None, 'origin stopped')
        auth = base64.b64encode(cookie.read_bytes().strip()).decode()
        body = json.dumps(dict(method=method, params=params, id=1))
        conn.request('POST', '/', body, {'Authorization': 'Basic '+auth,
                                         'Content-Type': 'application/json'})
        reply = json.loads(conn.getresponse().read())
        error = reply.get('error')
        if error and error.get('code') == -28:
            raise BlockingIOError('initializing')
        require(reply.get('id') == 1 and not error, (method, error))
        return reply['result']

    def ready():
        try:
            return rpc('getblockchaininfo')
        except (OSError, http.client.HTTPException):
            conn.close()
            return False

    try:
        fx.wait(ready, 'startup')
        require(rpc('getblockchaininfo')['chain'] == fx.CHAIN and
                rpc('getblockhash', 0) == fx.GENESIS, 'wrong chain or genesis')
        yield rpc
        rpc('stop')
        require(proc.wait(timeout=30) == 0, 'origin shutdown')
    finally:
        conn.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def timed_block(fx, rpc, peer, log, tip, height, stamp, lock, txs):
    n = len(txs)
    ids = {fx.txid(t) for t in txs}
    require(len(ids) == n and not rpc('getrawmempool'), 'duplicate or nonempty starting pool')
    start = CLOCK()
    for tx in txs:
        require(rpc('sendrawtransaction', tx.hex()) == fx.txid(tx), 'admission')
    admission = CLOCK()-start
    pooled = rpc('getrawmempool')
    require(len(pooled) == n and set(pooled) == ids, 'incomplete mempool')
    template = rpc('getblocktemplate')
    if len(template['transactions']) != n:
        # Allow the node to refresh a cached template. Never resubmit transactions.
        time.sleep(6)
        template = rpc('getblocktemplate')
    chosen = [bytes.fromhex(row['data']) for row in template['transactions']]
    require(template['height'] == height and template['previousblockhash'] == tip and
            len(chosen) == n and {fx.txid(t) for t in chosen} == ids and
            {row['txid'] for row in template['transactions']} == ids, 'template mismatch')
    blockid, wire = fx.block(height, tip, lock, chosen, bits=int(template['bits'],16), stamp=stamp)
    encoded = wire.hex()
    offset = log.stat().st_size
    start = CLOCK()
    verdict = rpc('submitblock', encoded)
    submit = CLOCK()-start
    require(verdict is None and rpc('getbestblockhash') == blockid, 'submission failed')
    with log.open('rb') as stream:
        stream.seek(offset)
        segment = stream.read()
    connect = list(re.finditer(rb'- Connect total: ([0-9.]+)ms', segment))
    validate = re.findall(rb'- Validate (\d+) transactions: ([0-9.]+)ms', segment)
    require(len(connect) == len(validate) == 1 and int(validate[0][0]) == n+1,
            ('missing or ambiguous timing', connect, validate))
    fx.wait_tip([peer], blockid)
    fx.wait(lambda: not rpc('getrawmempool') and not peer('getrawmempool'), 'post-block pool')
    return dict(block=blockid, height=height, bytes=len(wire), single_inputs=n,
                tx_version=1, pooled=len(pooled), selected=len(chosen), confirmed_peer=True,
                pool_and_template_identical=True, txid_set_sha256=sha256(''.join(sorted(ids)).encode()).hexdigest(),
                log_offset=offset, log_bytes=len(segment), connect_samples=len(connect),
                validated_including_coinbase=int(validate[0][0]), validate_ms=float(validate[0][1]),
                send_rpc_ms=round(admission/1e6,3), submit_rpc_ms=round(submit/1e6,3),
                native_connect=connect[0][0].decode('ascii'), connect_total_ms=float(connect[0][1]))


def measure(args, lab):
    fx = harness(args.side, lab)
    n = 8336 if fx.LOAD == '1' else 1024
    a, b, port = fx.ports(3)
    binary = args.daemon.resolve(strict=True)
    fingerprint = sha256(binary.read_bytes()).hexdigest()
    with closing(fx.Key()) as key, origin(fx,binary,lab/'a',a,port) as rpc, \
            fx.node(binary,lab/'b',b,a) as peer:
        def emit(event, **values):
            print(json.dumps(dict(event=event, side=args.side, network=fx.CHAIN, checks=n,
                                  daemon=fingerprint, **values)), flush=True)
        fx.wait(lambda: rpc('getconnectioncount') == peer('getconnectioncount') == 1, 'local peer')
        lock = fx.keylock(key)
        epoch = max(int(time.time()) - 570*120, rpc('getblockheader',fx.GENESIS)['time'])
        tip = fx.GENESIS
        for height in range(1,511):
            tip, raw = fx.block(height,tip,lock,stamp=epoch+height*120)
            require(rpc('submitblock',raw.hex()) is None, 'warmup')
        require(rpc('getbestblockhash') == tip, 'warmup tip')
        # One confirmed parent per sample. Both versions use version 1 at
        # the same heights and depths, even where the old default was 2.
        funding = []
        for i in range(args.blocks):
            source = (fx.double(fx.coinbase(6+i,lock)),0,fx.REWARD)
            outputs = [(UNIT,lock)]*n + [(fx.REWARD-UNIT*n-100000,lock)]
            funding.append(fx.signed_tx(key,[source],outputs,version=1))
        tip, raw = fx.block(511,tip,lock,funding,stamp=epoch+511*120)
        require(rpc('submitblock',raw.hex()) is None and rpc('getbestblockhash') == tip,'funding')
        fx.wait_tip([peer], tip)
        emit('start', genesis=fx.GENESIS, funding_block=tip, repetitions=args.blocks,
             funding_height=511, value_units=UNIT, fee_units=FEE, request_batch_size=1)
        times = []
        for i, fund in enumerate(funding):
            require(shutil.disk_usage(lab).free > 20_200_000_000, 'disk reserve')
            parent = fx.double(fund)
            txs = [fx.signed_tx(key,[(parent,j,UNIT)],[(UNIT-FEE,lock)],version=1)
                   for j in range(n)]
            height = 512+i
            row = timed_block(fx,rpc,peer,lab/'a'/fx.CHAIN/'bitcoind.log',tip,height,
                              epoch+height*120,lock,txs)
            tip = row['block']
            times.append(row['connect_total_ms'])
            emit('sample', repetition=i+1, **row)
        ordered = sorted(times)
        require(sha256(binary.read_bytes()).hexdigest() == fingerprint, 'binary changed')
        emit('summary', connect_total_ms=times, median_ms=median(times),
             p95_nearest_rank_ms=ordered[math.ceil(.95*len(times))-1], passed=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', required=True, type=Path)
    parser.add_argument('--scratch', required=True, type=Path)
    parser.add_argument('--side', choices=('fifth','v4'), required=True)
    parser.add_argument('--blocks', type=int, default=5, choices=range(1,6))
    args = parser.parse_args()
    require('XCHAIN_FIELD_GENESIS' not in os.environ, 'no field credentials')
    with TemporaryDirectory(dir=args.scratch.resolve(strict=True)) as tmp:
        measure(args, Path(tmp))
