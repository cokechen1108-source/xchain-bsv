"""Loopback only. Use an isolated pre-PR-fix M2 binary for --old-daemon."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

from ...m2.mining import light, stratum
from ...m2.mining.stratum_miner import Miner
from ...m2.tests.joint_node import Signers, joint_lock
from accept import (BITS, CHAIN, FAST_CHAIN, FAST_GENESIS, GENESIS, HOST, Key, REWARD, block,
                    check, coinbase, double, keylock, node, ports, report, signed_tx, txid, wait,
                    wait_tip)

LAN = '127.0.0.1/24'


def old_peer(old, path, port, rpc):
    # Relay the old binary's actual first message byte-for-byte to the new peer.
    path.mkdir(mode=0o700)
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.settimeout(25)
        listener.listen(1)
        rpcport, p2p = ports(2)
        args = [str(old.resolve()), '-xchainpq=1', '-datadir=' + str(path),
                f'-rpcport={rpcport}', f'-port={p2p}', f'-connect={HOST}:{listener.getsockname()[1]}']
        proc = subprocess.Popen(args, cwd=path, env={'HOME': str(path), 'PATH': os.environ['PATH']},
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        try:
            source, _ = listener.accept()
            with source, socket.create_connection((HOST, port), timeout=8) as target:
                source.settimeout(8)
                with source.makefile('rb') as buf:
                    header = buf.read(24)
                    check(header[:4].hex() == '58de9474' and header[4:11] == b'version', 'old wire')
                    size = int.from_bytes(header[16:20], 'little')
                    check(0 < size < 4096, 'version size')
                    payload = buf.read(size)
                    check(double(payload)[:4] == header[20:24], 'version checksum')
                    target.sendall(header + payload)
                    try:
                        check(target.recv(1) == b'', 'new node replied to old version')
                    except ConnectionResetError:
                        pass
                wait(lambda: not rpc('getpeerinfo'), 'old peer disconnected')
                report('old-peer', old_binary_sha256=sha256(old.read_bytes()).hexdigest(),
                       old_magic=header[:4].hex(), old_message='version',
                       via='loopback relay', disconnected=True, peers=0)
        finally:
            proc.terminate()
            proc.wait(timeout=30)


def policy(rpc, a, b):
    plain, dual = keylock(a), joint_lock(a, b)
    prev = [(double(coinbase(5, plain)), 0, REWARD)]
    for label, amount, lock in (
        ('legacy', 1, bytes.fromhex('76a914') + bytes(20) + bytes.fromhex('88ac')),
        ('reversed', 1, joint_lock(b, a)), ('duplicate', 1, joint_lock(a, a)),
        ('truncated', 1, plain[:-1]), ('nonzero-memo', 1, b'\x00\x6a\x01X'),
        ('zero-unknown', 0, b'\x51')
    ):
        raw = signed_tx(a, prev, [(amount, lock), (REWARD-10000-amount, plain)])
        error = rpc('sendrawtransaction', raw.hex(), reject=True)
        check('pq-nonstandard-output' in error['message'] and not rpc('getrawmempool'), label)
        report(label, pool=error, accepted=False)
    # Negative fixture built directly into a block. Only the pool policy should reject it.
    fixture = signed_tx(a, [(double(coinbase(6, plain)), 0, REWARD)],
                        [(1, b'\x51'), (REWARD-10001, plain)])
    refusal = rpc('sendrawtransaction', fixture.hex(), reject=True)
    check('pq-nonstandard-output' in refusal['message'], 'fixture not rejected')
    fund = signed_tx(a, prev, [(400000000, plain), (599990000, dual), (0, b'\0\x6a\x01x')])
    check(rpc('sendrawtransaction', fund.hex()) == txid(fund), 'valid funding')
    return fund, fixture


def spend(rpc, fund, a, b):
    plain = signed_tx(a, [(double(fund), 0, 400000000)], [(399990000, keylock(b))])
    dual = signed_tx(Signers(a, b), [(double(fund), 1, 599990000)], [(599980000, keylock(b))],
                     source_lock=joint_lock(a, b), edit=lambda parts, _: b''.join(parts))
    for raw in (plain, dual):
        check(rpc('sendrawtransaction', raw.hex()) == txid(raw), 're-spend')
    return plain, dual


def exercise(rpc, peer, a, b):
    plain = keylock(a)
    epoch = int(time.time()) - 60000
    headers = light.Headers()
    headers.add(bytes.fromhex(rpc('getblockheader', GENESIS, False)))
    samples = {}
    tip = GENESIS
    for h in range(1, 311):
        stamp = epoch + min(h, 147)*60 + max(0, h-147)*240
        bits = BITS if h == 1 else int(rpc('getblocktemplate')['bits'], 16)
        batch = []
        if h == 107:
            fund, fixture = policy(rpc, a, b)
            batch = [fund, fixture]
        elif h == 108:
            batch = spend(rpc, fund, a, b)
        if h == 148:
            for v in (3, 0xffffffff):
                header = v.to_bytes(4, 'little') + bytes.fromhex(tip)[::-1] + bytes(44)
                try:
                    headers.add(header)
                except ValueError as exc:
                    check(str(exc) == 'obsolete version', 'version guard')
                else:
                    raise AssertionError('obsolete header')
            report('header-version', rejected=2)
        if h == 148:
            _, wrong = block(h, tip, plain, bits=BITS, stamp=stamp)
            why = rpc('submitblock', wrong.hex())
            check(why == 'bad-diffbits' and rpc('getbestblockhash') == tip, ('target', why))
            try:
                headers.add(wrong[:80])
            except ValueError as exc:
                check(str(exc) == 'wrong target', str(exc))
            else:
                raise AssertionError('light client accepted stale target')
            report('stale-target', node=why, light='wrong target')
        tip, raw = block(h, tip, plain, batch, bits=bits, stamp=stamp)
        verdict = rpc('submitblock', raw.hex())
        check(verdict is None and rpc('getbestblockhash') == tip, (h, verdict))
        headers.add(raw[:80])
        samples[h] = light.target(bits)
        report('header', height=h, stamp=stamp, bits=f'{bits:08x}', chainwork=headers.work)
        if h in (1, 108, 147, 148, 220, 310):
            wait_tip([peer], tip)
        if h == 108:
            for n in [rpc, peer]:
                check(n('gettxout', txid(fixture), 0, False) is not None, 'policy became consensus')
                for tx in batch:
                    check(n('gettxout', txid(tx), 0, False)['confirmations'] == 1, 'receipt')
            report('outputs', signed_spends=[txid(v) for v in batch], policy_only=True, peers=2)
        if h == 148:
            # Check a non-initial target with Stratum without changing the test clock.
            job = stratum.Work.build(rpc, plain)
            check(int(job.notify()[6], 16) != BITS, 'static pool target')
    check(samples[148] < samples[147] and samples[310] > samples[148], 'DAA movement')
    password = secrets.token_hex(24)
    with stratum.serve(rpc, plain, 'lab.worker', password, pqlan=LAN) as (host, port):
        check(host == HOST, 'wrong pool binding')
        with Miner(port) as miner:
            miner.login(password)
            solution = miner.solve()
            miner.submit(solution)
            wait_tip([rpc, peer], txid(solution.header))
            headers.add(solution.header)
    check(headers.work == int(peer('getblockchaininfo')['chainwork'], 16), 'chainwork')
    report('daa', height=311, light_headers=len(headers.chain), tip=txid(headers.chain[-1]),
           peers=2, target_seconds=120, first_daa=148, controlled_intervals_seconds=[60, 240],
           simulated_cidr=LAN, pool_mined=True, work=headers.work)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', required=True, type=Path)
    parser.add_argument('--old-daemon', required=True, type=Path)
    parser.add_argument('--scratch', required=True, type=Path)
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(dir=args.scratch, prefix='chain-'))
    for value in ('0.0.0.0/24', '192.0.2.1/24', '127.0.0.1/8', '10.1.2.0/24', '10.1.2.1/31'):
        try:
            stratum.interface(value)
        except ValueError:
            continue
        raise AssertionError(value)
    report('pool-bind', invalid=5, default=str(stratum.interface(None)))
    with closing(Key()) as k1, closing(Key()) as k2:
        a, b = sorted((k1, k2), key=keylock)
        one, two = ports(2)
        with node(args.daemon, root/'A', one, lan=LAN) as rpc:
            with node(args.daemon, root/'B', two, one, lan=LAN) as peer:
                exercise(rpc, peer, a, b)
            wait(lambda: not rpc('getpeerinfo'), 'disconnect new peer')
            old_peer(args.old_daemon, root/'legacy-test', one, rpc)
            check(rpc('getblockcount') == 311, 'unexpected tip after old peer')
        with node(args.daemon, root/'fast', fast=True) as rpc:
            tip = FAST_GENESIS
            for h in range(1, 151):
                tip, raw = block(h, tip, keylock(a), stamp=int(time.time())-10000+h*60)
                check(rpc('submitblock', raw.hex()) is None, 'fast submit')
            check(rpc('getbestblockhash') == tip and rpc('getconnectioncount') == 0, 'fast')
            report('fast', chain=FAST_CHAIN, genesis=FAST_GENESIS, height=150, bits=hex(BITS))
    report('complete', chain=CHAIN, genesis=GENESIS,
           binary_sha256=sha256(args.daemon.read_bytes()).hexdigest(), passed=True)


if __name__ == '__main__':
    main()
