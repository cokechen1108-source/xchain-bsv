"""Probe two fresh loopback nodes, a software pool and the miner's last reply."""
import argparse
from contextlib import closing, redirect_stderr
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile

from xchain.m2.mining import stratum
from xchain.m2.mining.stratum_miner import Miner
from xchain.review5.blocks import lab
from xchain.round3.field.pool import guarded_mining_rpc


def check_limits(rpc, name, height):
    info = rpc('getinfo')
    template = rpc('getblocktemplate')
    receive, mine = info['maxblocksize'], info['maxminedblocksize']
    advertised = template['sizelimit']
    budget = stratum.block_limit(rpc)
    lab.report('template', node=name, height=template['height'], receive=receive,
               mine=mine, advertised=advertised, pool=budget)
    lab.check(template['height'] == height and type(advertised) is int
              and advertised == receive == mine == 1_000_000_000, 'template mismatch')
    lab.check(budget == 999_999_000, 'pool headroom changed')


def exchange(rpc, lock):
    secret = secrets.token_hex(24)
    log = io.StringIO()
    stages = []

    def measured(method, *args):
        if method == 'submitblock':
            stages.append('submit')
        elif method == 'getblocktemplate' and args:
            lab.check(args[0].get('mode') == 'proposal', 'unexpected mode')
            stages.append('proposal')
        return rpc(method, *args)

    stamp = rpc('getblockheader', lab.GENESIS)['time']
    guarded = guarded_mining_rpc(measured, stamp)
    with redirect_stderr(log), stratum.serve(guarded, lock, 'lab.worker', secret) as (host, port):
        lab.check(host == lab.HOST, 'loopback only')
        with Miner(port) as miner:
            miner.login(secret)
            block = miner.solve()
            miner.submit(block)
            miner.wait_next(block.args[1])
            # Read the next job before deliberately ending our write side.
            miner.socket.shutdown(socket.SHUT_WR)
            lab.check(miner.reader.read(1) == b'', 'unexpected server response')
    lab.check(stages == ['proposal', 'submit'], 'missing or duplicate submission')
    lab.check(secret not in log.getvalue() and 'lab.worker' not in log.getvalue(), 'private data')
    event = json.loads(log.getvalue())
    lab.check(event['kind'] == 'disconnect' and event['stage'] == 'miner_disconnect'
              and event['error'] == 'EOFError' and event['started_sending'] is False
              and event.get('eof_context') == 'block_reply_and_next_job_sent', 'unclassified EOF')
    lab.report('software-miner', submissions=1, receivedNext=True, clientEndedWrite=True,
               stage=event['stage'], context=event['eof_context'], error=event['error'])
    return lab.txid(block.header)


def run(daemon, scratch):
    ports = lab.ports(2)
    root = Path(tempfile.mkdtemp(prefix='template-', dir=scratch))
    with closing(lab.Key()) as key, lab.node(daemon, root/'A', ports[0]) as a, \
            lab.node(daemon, root/'B', ports[1], ports[0]) as b:
        lab.wait(lambda: a('getconnectioncount') == b('getconnectioncount') == 1, 'loopback pair')
        lock = lab.keylock(key)
        for _ in range(6):
            tip = lab.mine(a, lock)
        lab.wait_tip((b,), tip)
        for height in (7, 8):
            for name, rpc in [('A', a), ('B', b)]:
                lab.check(all(p['addr'].startswith(lab.HOST + ':') for p in rpc('getpeerinfo')),
                          'unexpected peer')
                check_limits(rpc, name, height)
            if height == 7:
                tip = exchange(a, lock)
                lab.wait_tip((a, b), tip)
                lab.check(a('getblock', tip, 0) == b('getblock', tip, 0), 'block mismatch')
    lab.report('complete', chain=lab.CHAIN, height=7, stopped=True, passed=True,
               sameBlock=True, daemon=sha256(daemon.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    lab.check(__debug__ and not lab.FIELD and not stratum.FIELD and lab.HOST == '127.0.0.1',
              'isolated quick or load chain required')
    lab.check(sha256(args.daemon.read_bytes()).hexdigest() == args.sha256, 'unexpected daemon')
    run(args.daemon.resolve(strict=True), args.scratch.resolve(strict=True))
