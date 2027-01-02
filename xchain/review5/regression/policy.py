"""Run the old bounded round6 policy cases against the 1 GB private startup profile."""
import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
from accept import (CHAIN, FIELD, HOST, LOAD, REWARD, Key, check, coinbase, double,
                    keylock, mine, node, ports, report, signed_tx, txid, wait, wait_tip)

BLOCK = 1_000_000_000
TX = 1_000_000


def settings(rpc, role):
    info = rpc('getinfo')
    opts = rpc('getsettings')
    chain = rpc('getblockchaininfo')
    pool = rpc('getmempoolinfo')
    check(pool['maxmempool'] == opts['maxmempool'] == (2_400_000_000 if LOAD == '1' else BLOCK),
          'mempool memory limit')
    check(pool['maxmempoolsizedisk'] == opts['maxmempoolsizedisk'] == 0, 'mempool disk limit')
    check(chain['chain'] == CHAIN and chain['pruned'] is False, 'identity or pruning')
    check(info['maxblocksize'] == opts['excessiveblocksize'] == BLOCK, 'block size')
    check(info['maxminedblocksize'] == opts['blockmaxsize'] == BLOCK, 'mining size')
    check(opts['maxtxsizepolicy'] == TX and info['maxstackmemoryusageconsensus'] == 100_000_000,
          'transaction or stack limit')
    check(len(rpc('getpeerinfo')) == 1 and rpc('getpeerinfo')[0]['addr'].startswith(HOST + ':'),
          'expected a single loopback peer')
    report('policy', role=role, chain=chain['chain'], pruned=chain['pruned'],
           receive=info['maxblocksize'], mining=info['maxminedblocksize'],
           pool_memory=pool['maxmempool'], pool_disk=pool['maxmempoolsizedisk'],
           stack=info['maxstackmemoryusageconsensus'], tx=opts['maxtxsizepolicy'])


def run(daemon, root, key):
    a, b = ports(2)
    lock = keylock(key)
    cap = 9000 if LOAD == '1' else 2048

    def spend(height, outputs, fee):
        prev = [(double(coinbase(height, lock)), 0, REWARD)]
        return signed_tx(key, prev, outputs + [(REWARD - sum(v for v, _ in outputs) - fee, lock)])

    def data(n):
        return 0, b'\x00\x6a' + bytes(n - 2)

    with node(daemon, root/'origin', a) as rpc, node(daemon, root/'peer', b, a) as peer:
        wait(lambda: rpc('getconnectioncount') == peer('getconnectioncount') == 1, 'connect')
        settings(rpc, 'origin')
        settings(peer, 'peer')
        for _ in range(650):
            tip = mine(rpc, lock)
        wait_tip((peer,), tip)

        # Preserve all seven round6 cases on fast; the load profile has a different output cap.
        cases = [
            ('large-tx', [(1000, lock)] * 22000, 2000, 'pq-tx-size-policy'),
            ('zero-memo', [data(65537)], 100, 'pq-nonstandard-output'),
            ('split-memo', [data(32768), data(32769)], 100, 'pq-nonstandard-output'),
            ('tiny-outputs', [(1, lock)] * 2000, 200, 'pq-nonstandard-output'),
            ('threshold', [(10, lock), data(65536)], 100, None),
            ('single', [], 100, None),
            ('excess-count', [(1000, lock)] * cap, 1000 if cap == 9000 else 200,
             'pq-nonstandard-output'),
            ('at-output-limit', [(1000, lock)] * (cap - 1), 1000, None),
        ]
        for h, (name, outputs, fee, expected) in enumerate(cases, 5):
            raw = spend(h, outputs, fee)
            result = rpc([raw.hex()])[0]
            error = result['error']
            check((error is None and result['result'] == txid(raw)) if expected is None
                  else (error and expected in error['message']), name)
            check((txid(raw) in rpc('getrawmempool')) == (expected is None), name + ' pool')
            tip = mine(rpc, lock, [raw])
            wait_tip((peer,), tip)
            check(not rpc('getrawmempool'), name + ' spent')
            report(name, bytes=len(raw), fee_units=fee, outputs=len(outputs) + 1,
                   pool=expected is None, reason=expected, block_accepted=True, peer_agrees=True)

        # Both probes deliberately exceed the memo policy. At exactly TX the size
        # gate passes and the output check rejects; the next byte hits the size gate first.
        for h, (target, reason) in enumerate([(TX, 'pq-nonstandard-output'),
                                                (TX + 1, 'pq-tx-size-policy')], 13):
            overhead = len(spend(h, [data(70000)], 2000)) - 70000
            raw = spend(h, [data(target - overhead)], 2000)
            check(len(raw) == target, 'transaction fixture size')
            reply = rpc([raw.hex()])[0]
            check(reply['error'] and reason in reply['error']['message'] and not rpc('getrawmempool'),
                  'transaction size boundary')
            report('tx-size-boundary', bytes=len(raw), pool=False, reason=reason)

        batch = [spend(h, [data(65000)], 200) for h in range(15, 145)]
        expected = {txid(t): t for t in batch}
        for start in range(0, len(batch), 20):
            result = rpc([t.hex() for t in batch[start:start + 20]])
            check(all(r['error'] is None for r in result), 'bounded batch')
        check(len(expected) == 130 and set(rpc('getrawmempool')) == set(expected), 'admission')
        wait(lambda: len(rpc('getblocktemplate')['transactions']) == len(batch), 'template selection')
        template = rpc('getblocktemplate')
        rows = template['transactions']
        ordered = [bytes.fromhex(row['data']) for row in rows]
        check(len(rows) == len(batch) and {txid(t): t for t in ordered} == expected,
              'incomplete or changed template transactions')
        selected = sum(map(len, ordered))
        check(8_000_000 < selected < BLOCK - 1000, 'must exceed old fast mining limit')
        tip = mine(rpc, lock, ordered)
        wait_tip((peer,), tip)
        block = rpc('getblock', tip, 0)
        check(block == peer('getblock', tip, 0) and not rpc('getrawmempool'), 'stored block')
        for endpoint in (rpc, peer):
            check(endpoint('getblock', endpoint('getblockhash', 1), 0), 'historical block')
        report('block', tx_bytes=sum(map(len, batch)), tx_count=len(batch),
               total_fee_units=200 * len(batch), selected_count=len(rows), selected_bytes=selected,
               template_sizelimit=template['sizelimit'], block_bytes=len(block) // 2, hash=tip,
               height=rpc('getblockcount'), first_block_readable=True, peer_agrees=True)

    report('complete', passed=True, chain=CHAIN, peers_stopped=True,
           daemon_sha256=sha256(daemon.read_bytes()).hexdigest())


if __name__ == '__main__':
    check(not FIELD and HOST == '127.0.0.1', 'loopback only')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--daemon', type=Path, required=True)
    cli.add_argument('--scratch', type=Path, required=True)
    args = cli.parse_args()
    where = Path(tempfile.mkdtemp(prefix='policy-', dir=args.scratch)).resolve()
    with closing(Key()) as owner:
        run(args.daemon.resolve(strict=True), where, owner)
