"""Real loopback Stratum sessions. Synthetic templates and injected RPC faults only."""
from contextlib import redirect_stderr
from dataclasses import replace
import errno
import io
import json
import secrets
import socket
from struct import pack
import time
from unittest.mock import patch

from xchain.m2.mining import stratum as pool, standard
from xchain.m2.mining.stratum_miner import Miner
from xchain.round3.field.pool import guarded_mining_rpc

PAY = b'\x76\xa8\x20' + bytes(32) + b'\x88\xac'
OTHER = PAY[:3]+b'\x01'*32+PAY[-2:]
JOINT = PAY[:-1]+b'\xad'+OTHER


def tx(rows):
    return (pack('<IB', 1, 1) + bytes(36) + pool.sized(b'') + bytes(4) + pool.encode_count(len(rows))
            + b''.join(pack('<Q', value) + pool.sized(script) for value, script in rows) + bytes(4))


class Lab:
    def __init__(self, stage=None):
        self.fail = stage
        self.calls = []
        self.transactions = []
        self.block = pool.GENESIS
        self.now = int(time.time())
        self.secret = secrets.token_hex(28)

    def __call__(self, name, *args):
        before = self.calls[-1] if self.calls else None
        self.calls.append(name)
        stage = None
        if name == 'getblocktemplate':
            stage = 'proposal' if args else 'template'
        elif name == 'getblockcount' and before == 'getblocktemplate' and self.proposed:
            stage = 'post_proposal_gate'
        elif name == 'submitblock':
            stage = 'submit'
        elif name == 'getbestblockhash' and before == 'submitblock':
            stage = 'confirm_tip'
        if stage and stage == self.fail:
            self.fail = None
            if stage in ('template', 'post_proposal_gate'):
                ex = OSError(errno.EADDRNOTAVAIL, self.secret)
                ex.sent = False
            else:
                ex = TimeoutError(errno.ETIMEDOUT, self.secret)
                ex.sent = True
            raise ex
        if stage == 'proposal':
            self.proposed = True
            return None
        if stage == 'submit':
            self.block = pool.txid(bytes.fromhex(args[0][:160]))
            return None
        if name == 'getblocktemplate':
            self.proposed = False
            return dict(previousblockhash=self.block, height=5, curtime=self.now,
                        mintime=self.now, bits=f'{pool.BITS:08x}', target=f'{pool.target(pool.BITS):064x}',
                        version=4, coinbasevalue=1000000000, transactions=self.transactions)
        return dict(getblockchaininfo=dict(chain=pool.CHAIN), getblockhash=pool.GENESIS,
                    getbestblockhash=self.block, getblockheader=dict(height=4), getblockcount=4,
                    getmempoolinfo=dict(size=len(self.transactions), bytes=0),
                    getinfo=dict(maxblocksize=10**9, maxminedblocksize=10**9))[name]


def outputs():
    checks = {}
    for label, valid, rows in [
        *[(str(n), n >= 10, [(n, PAY)]) for n in (0, 1, 9, 10)],
        ('joint', True, [(10, JOINT)]), ('reversed', False, [(10, OTHER[:-1]+b'\xad'+PAY)]),
        ('change', False, [(10, PAY), (9, PAY)]), ('nonzero-data', False, [(1, b'\x6a')]),
        ('zero', True, [(0, b'\0\x6a')]), ('unknown', False, [(10, b'\x51')]),
        ('65536', True, [(0,b'\x6a'+bytes(65535))]), ('65537', False, [(0,b'\x6a'+bytes(65536))]),
        ('sum', False, [(0,b'\x6a'+bytes(65535)), (0,b'\x6a')])]:
        lab = Lab()
        raw = tx(rows)
        lab.transactions = [dict(txid=pool.txid(raw), data=raw.hex(), fee=0, depends=[])]
        try:
            work = pool.Work.build(lab, PAY)
            work.validate_body(work.assemble(bytes(8), 1)[1])
        except standard.OutputError as exc:
            checks[label] = str(exc)
            assert not valid and standard.warning(raw)
        else:
            assert valid and not standard.warning(raw)
            checks[label] = 'passed'
        assert 'submitblock' not in lab.calls
    try:
        pool.Work.build(Lab(), b'\x51')
    except standard.OutputError as exc:
        assert str(exc) == 'reward'
    else:
        raise AssertionError('abnormal reward')
    lab = Lab()
    good = tx([(10,PAY)])
    lab.transactions = [dict(txid=pool.txid(good), data=good.hex(), fee=0, depends=[])]
    work = pool.Work.build(lab, PAY)
    cb = work.assemble(bytes(8), 0)[1]
    for job, coinbase in ((replace(work, wires=tx([(9,PAY)])),cb), (work,tx([(1,PAY)]))):
        try:
            job.validate_body(coinbase)
        except standard.OutputError:
            pass
        else:
            raise AssertionError('second inspection failed')
    checks['before_submit'] = 'changed payment and changed reward both rejected'
    return checks


def disconnect(stage, broken_log=False):
    lab = Lab(stage)
    captured = io.StringIO()
    worker = 'test.lab'
    original = pool.Session.send
    def send(session, packet):
        if lab.fail == 'reply' and 'submitblock' in lab.calls:
            lab.fail = None
            session.step('reply', True)
            raise BrokenPipeError(errno.EPIPE, lab.secret)
        return original(session, packet)

    def sink(*args, **kw):
        if broken_log:
            raise OSError()
        print(*args, **kw)

    rpc = guarded_mining_rpc(lab, lab.now)
    with redirect_stderr(captured), patch.object(pool.Session, 'send', send), \
            patch.object(pool, 'print', sink, create=True), \
            pool.serve(rpc, PAY, worker, lab.secret) as (_, port):
        with Miner(port, worker) as miner:
            miner.socket.settimeout(4)
            if stage == 'miner_disconnect':
                miner.socket.shutdown(socket.SHUT_WR)
            elif stage == 'malformed':
                miner.socket.sendall((lab.secret+'!\n').encode())
            else:
                miner.subscribe()
                assert miner.request('mining.authorize', [worker, lab.secret])
                assert miner.receive()['method'] == 'mining.set_difficulty'
                if stage != 'template':
                    miner.wait_next(None)
                    payload = json.dumps(dict(id=3, method='mining.submit', params=miner.solve().args))
                    miner.socket.sendall(payload.encode()+b'\n')
            assert miner.reader.readline(8192) == b''
        with Miner(port, worker) as other:
            other.login(lab.secret)
            assert other.job
    assert lab.secret not in captured.getvalue()
    submitted = lab.calls.count('submitblock')
    assert submitted == int(stage in ('submit', 'confirm_tip', 'reply'))
    if broken_log:
        return dict(logFailed=True, closed=True, submitted=submitted)
    row = json.loads(captured.getvalue().splitlines()[0])
    assert row['stage'] == stage and row['elapsed_ms'] >= 0 and row['unix_ns'] > 0, row
    assert type(row['started_sending']) is bool
    if stage not in ('template','malformed','miner_disconnect'):
        assert len(row['block']) == 64
    if stage in ('template','post_proposal_gate'):
        assert row['errno'] == errno.EADDRNOTAVAIL and not row['started_sending']
    elif stage in ('proposal','submit','confirm_tip'):
        assert row['errno'] == errno.ETIMEDOUT and row['started_sending']
    return dict(event=row, submitted=submitted, closed=True, reconnected=True, sensitive=False)


def run():
    assert not pool.FIELD
    print(json.dumps(dict(outputs=outputs(), abnormalReward='rejected')), flush=True)
    for stage in ('template', 'proposal', 'post_proposal_gate', 'submit', 'confirm_tip',
                  'reply', 'miner_disconnect', 'malformed'):
        print(json.dumps(disconnect(stage)), flush=True)
    print(json.dumps(disconnect('submit', True)), flush=True)
