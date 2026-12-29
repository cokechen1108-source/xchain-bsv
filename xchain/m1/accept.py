"""M1-only node acceptance. Loopback peers, generated test keys, virtual coins."""
import argparse
import base64
import errno
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import socket
from struct import pack
import subprocess
import tempfile
import time

from testkey import Key

HOST = '127.0.0.1'
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'m2'))
from pq_network import (BITS, CHAIN, FIELD, GENESIS, LOAD, FAST_NAME as FAST_CHAIN,
                        FAST_HASH as FAST_GENESIS)
DOMAIN = (CHAIN + '/v1\x00').encode() + bytes.fromhex(GENESIS)[::-1]
FIRST_REWARD = 5
REWARD = 1_000_000_000
EPOCH = int(time.time()) - 120 * 720


def check(value, label):
    if not value:
        raise AssertionError(label)


def report(case, **fields):
    print(json.dumps(dict(case=case, **fields), sort_keys=True), flush=True)


def double(buf):
    return sha256(sha256(buf).digest()).digest()


def keylock(key):
    return b'\x76\xa8\x20' + sha256(key.tagged).digest() + b'\x88\xac'


def count(n):
    if n > 65535:
        return b'\xfe' + pack('<I', n)
    return bytes([n]) if n < 253 else b'\xfd' + pack('<H', n)


def var(buf):
    return count(len(buf)) + buf


def push(buf):
    return b'\x4d' + pack('<H', len(buf)) + buf


def subsidy(height):
    if height < FIRST_REWARD:
        return 5_000_000_000 if height == 0 else 0
    value = 5_000_000_000 >> (height // 1_050_000)
    return value // 5 + int(height % 5 < value % 5)


def coinbase(height, lock, tag=b''):
    first = (bytes([0x50 + height]) if height <= 16 else
             var(height.to_bytes((height.bit_length() + 8) // 8, 'little')))
    script = first + b'\x20' + double(tag)
    return (pack('<IB', 1, 1) + bytes(32) + b'\xff'*4 + var(script) +
            pack('<IBQ', 0xffffffff, 1, subsidy(height)) + var(lock) + bytes(4))


def signed_tx(key, inputs, outputs, *, domain=DOMAIN, edit=None, source_lock=None,
              version=1, sequence=0xffffffff, locktime=0):
    """Independent BIP143 ALL|FORKID encoder. Inputs are (raw digest, index, value)."""
    source = keylock(key) if source_lock is None else source_lock
    prev = [digest + pack('<I', index) for digest, index, _ in inputs]
    pay = b''.join(pack('<Q', value) + var(lock) for value, lock in outputs)
    version, seq, locktime = (pack('<I', n) for n in (version, sequence, locktime))
    common = version + double(b''.join(prev)) + double(seq*len(inputs))
    tail = seq + double(pay) + locktime + pack('<I', 0x41)
    unlocks = []
    for outpoint, (_, _, value) in zip(prev, inputs):
        preimage = common + outpoint + var(source) + pack('<Q', value) + tail
        signature = key.sign(domain + double(preimage))
        script = push(signature) + push(key.tagged) if edit is None else edit(signature, key.tagged)
        unlocks.append(outpoint + var(script) + seq)
    return version + count(len(inputs)) + b''.join(unlocks) + count(len(outputs)) + pay + locktime


def block(height, prevhex, lock, txs=(), tag=b'', *, bits=BITS, stamp=None):
    items = [coinbase(height, lock, tag), *txs]
    hashes = [double(tx) for tx in items]
    while len(hashes) > 1:
        if len(hashes) % 2:
            hashes.append(hashes[-1])
        hashes = [double(a+b) for a, b in zip(hashes[::2], hashes[1::2])]
    header = pack('<I32s32sII', 0x20000000, bytes.fromhex(prevhex)[::-1],
                  hashes[0], EPOCH + 120 * height if stamp is None else stamp, bits)
    limit = (bits & 0x7fffff) << (8 * ((bits >> 24) - 3))
    for nonce in range(1_000_000):
        candidate = header + pack('<I', nonce)
        digest = double(candidate)
        if int.from_bytes(digest, 'little') <= limit:
            return digest[::-1].hex(), candidate + count(len(items)) + b''.join(items)
    raise AssertionError('isolated proof-of-work search exhausted')


def mine(rpc, lock, txs=(), tag=b''):
    h = rpc('getblockcount') + 1
    bits = BITS
    tip = rpc('getbestblockhash')
    stamp = max(EPOCH + 120 * h, rpc('getblockheader', tip)['mediantime'] + 1)
    blockid, raw = block(h, tip, lock, txs, tag, bits=bits, stamp=stamp)
    result = rpc('submitblock', raw.hex())
    check(result is None and rpc('getbestblockhash') == blockid, (h, 'mine', result))
    return blockid


def ports(n):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(n)]
        for sock in sockets:
            sock.bind((HOST, 0))
        return [sock.getsockname()[1] for sock in sockets]


def wait(test, label, seconds=45):
    end = time.monotonic() + seconds
    while not test():
        if time.monotonic() > end:
            raise TimeoutError(label)
        time.sleep(.12)


@contextmanager
def node(daemon, data, p2p=None, peer=None, *, minfee='0.00000001', lan=None, fast=True, profile=None, benchlog=False, expected_genesis=None):
    data = Path(data).absolute()
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    port = ports(1)[0]
    cmd = [str(Path(daemon).resolve(strict=True)), '-xchainpq=1', f'-datadir={data}',
           f'-rpcport={port}', f'-minminingtxfee={minfee}']
    if lan:
        cmd.append('-pqlan=' + lan)
    check(not FIELD and fast and not lan, 'test harness only runs on loopback regression chains')
    cmd.append('-pqfast=1')
    if expected_genesis is not None:
        cmd.append('-pqexpected=' + expected_genesis)
    if benchlog:
        cmd.append('-debug=bench')
    if LOAD == '1':
        cmd.append('-pqbench8336=1')
    chain, genesis = CHAIN, GENESIS
    if p2p:
        cmd.append(f'-port={p2p}')
    if peer:
        cmd.append(f'-connect={HOST}:{peer}')
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR', 'LD_LIBRARY_PATH')
           if k in os.environ}
    env['HOME'] = str(data)
    proc = subprocess.Popen(cmd, cwd=data, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=profile)

    def rpc(method, *params, reject=False):
        check(proc.poll() is None, (data.name, 'daemon exited', proc.returncode))
        auth = base64.b64encode((data / chain / '.cookie').read_bytes().strip()).decode()
        headers = {'Authorization': 'Basic ' + auth, 'Content-Type': 'application/json'}
        batch = isinstance(method, list)
        if batch:
            check(0 < len(method) <= 128 and not params, 'batch size')
            body = [dict(method='sendrawtransaction', params=[wire], id=i) for i,wire in enumerate(method)]
        else:
            body = dict(method=method, params=params, id=1)
        conn = http.client.HTTPConnection(HOST, port, timeout=120)
        try:
            # Long 500-block fixtures can exhaust macOS ephemeral ports.
            # Retry connect only, strictly before the first RPC byte is sent.
            deadline = time.monotonic() + 75
            while True:
                try:
                    conn.connect()
                    break
                except OSError as exc:
                    if exc.errno != errno.EADDRNOTAVAIL or time.monotonic() >= deadline:
                        raise
                    time.sleep(.25)
            conn.request('POST', '/', json.dumps(body), headers)
            reply = json.loads(conn.getresponse().read())
        finally:
            conn.close()
        if batch:
            check(sorted(r['id'] for r in reply) == list(range(len(body))), 'batch identifiers')
            return sorted(reply, key=lambda r:r['id'])
        error = reply.get('error')
        if error and error.get('code') == -28:
            raise BlockingIOError('node warming up')
        check(reply.get('id') == 1 and bool(error) == reject, (method, error))
        return error if reject else reply['result']

    def ready():
        try:
            return rpc('getblockchaininfo')
        except (OSError, http.client.HTTPException):
            return False

    try:
        wait(ready, 'startup ' + data.name)
        check(rpc('getblockchaininfo')['chain'] == chain and rpc('getblockhash', 0) == genesis,
              'chain identity')
        yield rpc
        rpc('stop')
        check(proc.wait(timeout=30) == 0, 'unclean shutdown')
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def txid(raw):
    return double(raw)[::-1].hex()


def reject(rpc, lock, raw, case, reason, *, check_pool=True):
    before = rpc('getbestblockhash')
    height = rpc('getblockcount') + 1
    error = rpc('sendrawtransaction', raw.hex(), reject=True) if check_pool else {}
    stamp = max(EPOCH + 120 * height, rpc('getblockheader', before)['mediantime'] + 1)
    bits = BITS
    candidate, body = block(height, before, lock, [raw], tag=case.encode(), bits=bits, stamp=stamp)
    verdict = rpc('submitblock', body.hex())
    report(case, txid=txid(raw), candidate=candidate, height=height,
           pool=error, block=verdict)
    check(not check_pool or reason in error['message'], (case, 'pool', error))
    check(verdict == reason, (case, 'block', verdict))
    check(rpc('getbestblockhash') == before, case + ': tip changed')
    check(txid(raw) not in rpc('getrawmempool'), case + ': accepted')


def wait_tip(peers, tip):
    wait(lambda: all(n('getbestblockhash') == tip for n in peers), 'tip ' + tip)


def pack_from_template(peers, lock, cases):
    a, b, c = peers
    expected = {txid(raw): raw for raw in cases.values()}
    for tid, raw in expected.items():
        check(a('sendrawtransaction', raw.hex()) == tid, 'origin receipt')
    wait(lambda: all(set(n('getrawmempool')) == set(expected) for n in peers),
         'signed transactions relayed across A-B-C')

    def complete():
        return {t['txid'] for t in a('getblocktemplate')['transactions']} == set(expected)

    wait(complete, 'template inclusion')
    template = a('getblocktemplate')
    ordered = [bytes.fromhex(t['data']) for t in template['transactions']]
    check({txid(raw): raw for raw in ordered} == expected, 'template bytes')
    check(template['previousblockhash'] == a('getbestblockhash') and
          int(template['bits'], 16) == BITS, 'wrong template')
    tip = mine(a, lock, ordered)
    wait_tip((b, c), tip)
    wire = a('getblock', tip, 0)
    for peer in peers:
        check(peer('getblock', tip, 0) == wire and not peer('getrawmempool'),
              'mined bytes or pool disagreement')
        for name, raw in cases.items():
            # OP_FALSE OP_RETURN at index 0 is deliberately not in the UTXO set.
            index = 1 if name == 'short-memo-first-v1' else 0
            if index:
                check(peer('gettxout', txid(raw), 0, False) is None, 'memo became spendable')
            check(raw.hex() in wire and peer('gettxout', txid(raw), index, False),
                  (name, 'missing confirmed transaction or payment output'))
    report('packed', cases={k: txid(v) for k, v in cases.items()},
           tx_bytes=[len(raw) for raw in ordered], template_height=template['height'],
           peers_with_tx=3, peers_with_block=3, tip=tip)


def exercise(peers, key, other):
    a = peers[0]
    own, dest = keylock(key), keylock(other)

    def source(height):
        return [(double(coinbase(height + FIRST_REWARD - 1, own)), 0, REWARD)]

    pay = [(REWARD - 1000, dest)]
    valid = signed_tx(key, source(1), pay)
    # Use the exact signed bytes, then change just one field, leaving the signature untouched.
    check(valid[-41:-4] == dest and valid[-50:-42] == pack('<Q', REWARD - 1000),
          'standard payment layout')
    forged = bytearray(valid)
    forged[47] ^= 1  # first signature byte, following CompactSize and OP_PUSHDATA2
    for label, wire in [
        ('forged-signature', bytes(forged)),
        ('amount-after-signing', valid[:-50] + pack('<Q', REWARD - 1001) + valid[-42:]),
        ('recipient-after-signing', valid[:-41] + own + valid[-4:]),
        # Change only the genesis component to the upstream genesis, without
        # contacting any external network. Separately replace only the label.
        ('other-genesis', signed_tx(key, source(1), pay, domain=DOMAIN[:-32] + bytes.fromhex(
            '000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f')[::-1])),
        ('other-domain', signed_tx(key, source(1), pay,
                                   domain=b'xchain-pq-alt/v1\x00' + DOMAIN[-32:])),
        ('wrong-public-key', signed_tx(other, source(1), pay, source_lock=own)),
        ('wrong-input-value', signed_tx(key, [(source(1)[0][0], 0, REWARD-1)], pay)),
    ]:
        reject(a, own, wire, label, 'pq-signature')
    for label, edit in [
        ('unsigned', lambda s, k: b''),
        ('bad-sighash', lambda s, k: push(s[:-1]+b'\x01') + push(k)),
        ('chronicle-sighash', lambda s, k: push(s[:-1]+b'\x61') + push(k)),
        ('unknown-key-algorithm', lambda s, k: push(s) + push(b'\x02'+k[1:])),
        ('trailing-data', lambda s, k: push(s) + push(k) + b'\x00'),
    ]:
        reject(a, own, signed_tx(key, source(1), pay, edit=edit), label, 'pq-encoding')
    # Upstream nLockTime is still enforced for block acceptance.
    future = signed_tx(key, source(1), pay, locktime=a("getblockcount")+400, sequence=0xfffffffe)
    reject(a, own, future, 'upstream-locktime', 'bad-txns-nonfinal', check_pool=False)

    # First four bytes of a former expiry memo equal 1, far below this spend height.
    # A sequence of 65,535 is also deliberately larger than this coin's age.
    fanout = [(2_000_000, own)] * 129 + [(REWARD - 258_001_000, own)]
    funding = signed_tx(key, source(5), fanout)
    pack_from_template(peers, own, {
        'no-memo': valid,
        'short-memo-first-v1': signed_tx(key, source(2), [(0, b'\x00\x6a\x03M1!')] + pay, version=1),
        'memo-not-expiry': signed_tx(key, source(3), pay + [(0, b'\x00\x6a\x04\x01\x00\x00\x00')]),
        'post-genesis-sequence': signed_tx(key, source(4), pay, sequence=65535),
        '130-outputs': funding,
    })
    check(len(push(bytes(2421)) + push(bytes(1313))) == 3740, 'unlock size')
    check(valid[41:44] == count(3740), 'actual script length')

    def spend(n):
        sources = [(double(funding), i, 2_000_000) for i in range(n)]
        return signed_tx(key, sources, [(n*2_000_000 - 100_000, dest)])

    reject(a, own, spend(129), 'over-transaction-budget', 'pq-tx-budget')
    pack_from_template(peers, own, {'128-inputs': spend(128)})
    # Spend the newly created no-memo output with its recipient key.
    back = signed_tx(other, [(double(valid), 0, REWARD-1000)], [(REWARD-2000, own)])
    pack_from_template(peers, own, {'respend': back})
    report('receipt', unlock_bytes=3740, redeemed=txid(valid), output=txid(back))


def run(daemon, root, key, other):
    one, two, three = ports(3)
    own = keylock(key)
    with node(daemon, root/'A', one) as a:
        with node(daemon, root/'B', two, one) as b, node(daemon, root/'C', three, two) as c:
            peers = (a, b, c)
            limits = {}
            for h in range(1, 511):
                if h in (127, 128, 129):
                    template = a('getblocktemplate')
                    check(template['height'] == h and int(template['bits'], 16) == BITS,
                          'height or target mismatch')
                    limits[h] = template['sizelimit']
                common = mine(a, own)
            check(len(limits) == 3 and len(set(limits.values())) == 1, 'template size changed at height 128')
            report('upstream-template', heights=limits, bits=hex(BITS))
            wait_tip(peers, common)
            topology = [n('getconnectioncount') for n in peers]
            check(topology == [1, 2, 1], 'unexpected topology')
            check(all(p['addr'].startswith(HOST + ':') and p['version'] > 0
                      for n in peers for p in n('getpeerinfo')), 'nonlocal peer')
            report('isolated', genesis=GENESIS, topology=topology, chain=CHAIN)
            exercise(peers, key, other)
            fork = a('getblockcount')
        loser = mine(a, own, tag=b'loser')

    # C is offline from A/B while producing a branch with higher cumulative work.
    with node(daemon, root/'C', three) as c:
        payment = signed_tx(key, [(double(coinbase(6 + FIRST_REWARD - 1, own)), 0, REWARD)],
                            [(REWARD-1000, keylock(other))])
        mine(c, own, [payment], tag=b'winner')
        best = mine(c, own)
        with node(daemon, root/'B', two, three) as b:
            wait_tip((b,), best)
            with node(daemon, root/'A', one, two) as a:
                peers = (a, b, c)
                wait_tip(peers, best)
                old_reward = txid(coinbase(fork+1, own, b'loser'))
                for n in peers:
                    check(n('getblockhash', fork+1) != loser, 'losing block retained')
                    check(n('gettxout', old_reward, 0, False) is None, 'orphan reward retained')
                    check(n('gettxout', txid(payment), 0, False)['confirmations'] == 2,
                          'winning branch spend not recovered')
                report('reorg', fork=fork, old=loser, new=best, new_tx=txid(payment))
                tip = best
    with node(daemon, root/'A') as a:
        check(a('getbestblockhash') == tip, 'tip not persisted')
        check(a('gettxout', txid(payment), 0, False), 'reorg state lost on restart')
        report('restart', height=a('getblockcount'), tip=tip)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', required=True, type=Path)
    parser.add_argument('--scratch', required=True, type=Path)
    args = parser.parse_args()
    args.scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    where = Path(tempfile.mkdtemp(dir=args.scratch, prefix='m1-'))
    with ExitStack() as stack:
        payer, recipient = Key(), Key()
        stack.callback(payer.close)
        stack.callback(recipient.close)
        run(args.daemon, where, payer, recipient)
    report('complete', network=CHAIN, status='passed')
