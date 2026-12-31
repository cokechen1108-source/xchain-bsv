"""Local macOS acceptance only. Fresh scratch folder, in-memory test key, no SSH or deployment."""
import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import time

from ...pr1.wallet import guard
from ...round3.field.common import check, loopback
from .gateway import BUDGET, FAST_HASH, FAST_NAME, HOST, NOTICE, P2P, PORT, RPC, gateway

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'m1'))
import accept as lab


def report(case, **values):
    print(json.dumps(dict(case=case, **values), ensure_ascii=False), flush=True)


def request(path, body, token=None, *, expected, port=PORT, **headers):
    client = HTTPConnection(HOST, port, timeout=12)
    if token:
        headers['Authorization'] = 'Bearer ' + token
    try:
        client.request('POST', path, json.dumps(body), {'Content-Type': 'application/json', **headers})
        reply = client.getresponse()
        result = json.loads(reply.read())
        check(reply.status == expected, f'{path} expected {expected}, actual {reply.status}')
        if port == PORT:
            check(result['notice'] == NOTICE and result['network'] == FAST_NAME, 'test warning')
        return result
    finally:
        client.close()


def listen(ports, pid):
    rows = subprocess.check_output(['lsof', '-nP', '-a', '-p', str(pid), '-iTCP', '-sTCP:LISTEN', '-Fn'],
                                   text=True)
    endpoints = sorted(line[1:] for line in rows.splitlines() if line.startswith('n'))
    check(endpoints == sorted(f'{HOST}:{port}' for port in ports), 'unexpected listener')
    report('loopback', endpoints=endpoints)


def exercise(rpc, data, node):
    key = secrets.token_hex(32)
    extension = 'a'*32
    with closing(lab.Key()) as payer, closing(lab.Key()) as receiver:
        lock = lab.keylock(payer)
        for _ in range(504):
            lab.mine(rpc, lock)
        reward = lab.coinbase(5, lock)
        source = dict(txid=lab.txid(reward), vout=0)
        wire = lab.signed_tx(payer, [(lab.double(reward), 0, lab.REWARD)],
                             [(lab.REWARD-10000, lab.keylock(receiver))])
        check(rpc('getconnectioncount') == 0, 'unexpected peer')
        with guard.guard(rpc, extension) as guard_token, gateway(rpc, key) as server:
            listen((RPC, P2P), node.pid)
            listen((guard.PORT, PORT), os.getpid())
            info = request('/source', dict(**source, nonce=secrets.token_hex(18)), guard_token, expected=200,
                           port=guard.PORT, Origin='chrome-extension://'+extension,
                           **{'X-Wallet':extension})['source']
            check(info['confirmations'] == 500 and info['value'] == lab.REWARD, 'guard amount')
            for route, body in [('/source', source), ('/broadcast', {'raw':wire.hex()})]:
                request(route, body, expected=401)
                request(route, body, secrets.token_hex(32), expected=401)
            request('/stop', {}, key, expected=404)
            request('/', {'method':'stop'}, key, expected=404)
            request('/source', dict(**source, method='stop'), key, expected=400)
            request('/broadcast', {'raw':'00'}, key, expected=400)
            request('/source', source, key, expected=400, **{'X-Forwarded-For':'192.0.2.41'})
            check(not server.verify_request(None, ('192.0.2.41', 4444)), 'foreign source')
            report('filters', anonymous=401, wrong_token=401, management=404, override=400,
                   malformed_wire=400, forged_forward=400, simulated_remote_rejected=True,
                   real_ssh='没有数据')
            item = request('/source', source, key, expected=200)['source']
            check(item == info and item['tip'] == 504, 'guard mismatch')
            sent = request('/broadcast', dict(raw=wire.hex()), key, expected=200)
            check(sent['txid'] == lab.txid(wire) and sent['txid'] in rpc('getrawmempool'), 'broadcast')
            lab.mine(rpc, lock, [wire])
            received = request('/source', dict(txid=sent['txid'], vout=0), key, expected=200)['source']
            check(received['confirmations'] == 1 and received['value'] == lab.REWARD-10000, 'receipt')
            report('real_fast_v4', mempool=True, included=rpc('getblockcount'),
                   confirmations=received['confirmations'], tip=received['tip'], peers=rpc('getconnectioncount'))
            for _ in range(BUDGET['/source']-4):
                request('/source', source, key, expected=200)
            request('/source', source, key, expected=429)
            for _ in range(BUDGET['/broadcast']-2):
                request('/broadcast', {}, key, expected=400)
            request('/broadcast', {}, key, expected=429)
            check(rpc('getblockcount') == 505, 'node interrupted')
            report('limited', status=429, per_minute=BUDGET)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    check(lab.CHAIN == FAST_NAME and lab.GENESIS == FAST_HASH and lab.HOST == HOST, 'fast v4 only')
    ports = [P2P, RPC, guard.PORT, PORT]
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((HOST, port))
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        data = Path(tmp).resolve()
        cmd = [str(args.daemon.resolve(strict=True)), '-xchainpq=1', '-pqfast=1',
               f'-pqexpected={FAST_HASH}', f'-datadir={data}', f'-port={P2P}', f'-rpcport={RPC}']
        report('binary', sha256=sha256(args.daemon.read_bytes()).hexdigest())
        node = subprocess.Popen(cmd, cwd=data, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                env={'HOME':str(data), 'PATH':os.environ['PATH']})
        try:
            start = time.monotonic()
            while True:
                check(node.poll() is None, 'node startup failed')
                try:
                    rpc = loopback(data, RPC, FAST_NAME, FAST_HASH)
                    break
                except (OSError, ValueError, HTTPException) as exc:
                    if time.monotonic()-start > 30:
                        raise RuntimeError('node not ready') from exc
                    time.sleep(.1)
            chain = data / FAST_NAME
            report('permissions', modes=[oct(stat.S_IMODE(p.stat().st_mode))
                   for p in (data, chain, chain/'.cookie')])
            exercise(rpc, data, node)
            rpc('stop')
            check(node.wait(timeout=30) == 0, 'unclean shutdown')
        finally:
            if node.poll() is None:
                node.terminate()
                node.wait(timeout=30)
        check(not (chain/'.cookie').exists(), 'stale cookie')
        for port in ports:
            with socket.socket() as probe:
                probe.settimeout(.5)
                check(probe.connect_ex((HOST,port)) != 0, 'listener left behind')
        report('shutdown', exited=node.returncode, cookie_removed=True, closed=ports)


if __name__ == '__main__':
    main()
