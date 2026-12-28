"""Two real local daemons, native P2P and a TCP Stratum V1 software worker."""
import json
import os
from pathlib import Path
import secrets
import select
import signal
import subprocess
import sys
import tempfile

from light import Headers, proof, require
import localnet as net
from pq import Key
from stratum import serve, SHARE_LIMIT, SHARE_DIFFICULTY
from stratum_miner import Miner
from tx import Source, Tx, address, escrow, lock, p2pk, sha, txid


def report(**items):
    print(json.dumps(items, sort_keys=True), flush=True)


def headers(node):
    result = Headers()
    for h in range(node('getblockcount') + 1):
        digest = node('getblockhash', h)
        result.add(bytes.fromhex(node('getblockheader', digest, False)))
    require(result.work == int(node('getblockchaininfo')['chainwork'], 16), 'wrong work')
    return result


def exercise(a, b):
    buyer, seller, agent, platform = (Key() for _ in range(4))
    own = p2pk(buyer.public)
    payout = lock(own)
    password = secrets.token_hex(24)
    with serve(a, payout, 'lab.worker', password, ttl=1) as (_, port), Miner(port) as old:
        old.login(password)
        expired = old.solve()
        old.wait_next(expired.args[1])
        old.submit(expired, expect=21)
        report(stale_timeout_rejected=True, renewed_automatically=True)
    with serve(a, payout, 'lab.worker', password) as (host, port):
        require(host == '127.0.0.1', 'unexpected pool interface')
        with Miner(port) as lost:
            lost.request('mining.authorize', [lost.worker, password], expect=25)
            lost.subscribe()
            lost.request('mining.authorize', [lost.worker, 'wrong'], expect=24)
            lost.request('mining.submit', [], expect=24)
            lost.request('mining.authorize', [lost.worker, password])
            lost.wait_next(None)
            orphan = lost.solve()
        with Miner(port) as worker:
            worker.login(password)
            require(worker.share_limit == SHARE_LIMIT, 'different difficulty arithmetic')
            worker.submit(orphan, expect=21)
            worker.request('mining.submit', [worker.worker, worker.job[0], 'invalid', '0', '0'], expect=20)
            worker.request('mining.unsupported', [], expect=20)
            worker.submit(worker.solve('low'), expect=23)
            share = worker.solve('share')
            worker.submit(share)
            worker.submit(share, expect=22)
            bad_time = list(share.args)
            bad_time[3] = '00000000'
            worker.request('mining.submit', bad_time, expect=20)
            require(a('getblockcount') == 0, 'non-block share changed tip')
            report(v1='subscribe/authorize/set_difficulty/notify/submit', accepted_share=True,
                   difficulty=SHARE_DIFFICULTY, share_limit=f'{SHARE_LIMIT:064x}',
                   rejected=['pre-subscribe', 'unauthorized', 'old session', 'low difficulty',
                             'duplicate', 'modified time'])

        def mine(label, transactions):
            expected = {txid(wire) for wire in transactions}
            for wire in transactions:
                require(a('sendrawtransaction', wire.hex()) == txid(wire), 'mempool rejection')
            data = a('getblocktemplate')
            ordered = [t['txid'] for t in data['transactions']]
            require(set(ordered) == expected, 'missing or extra template entries')
            height = data['height']
            require(data['sizelimit'] == (32_000_000 if height < 128 else 33_000_000), 'wrong limit')
            with Miner(port) as worker, Miner(port) as other:
                worker.login(password)
                other.login(password)
                first = worker.solve()
                superseded = other.solve()
                worker.submit(first)
                worker.wait_next(first.args[1])
                other.wait_next(superseded.args[1])
                other.submit(superseded, expect=21)
            digest = txid(first.header)
            require(a('getbestblockhash') == digest, 'pool block not active')
            net.wait_tip(b, digest)
            require(a('getblock', digest, 0) == b('getblock', digest, 0), 'different block')
            ids = [txid(first.coinbase)] + ordered
            require(b('getblock', digest)['tx'] == ids, 'different transaction ordering')
            h = headers(b)
            require(h.work == int(a('getblockchaininfo')['chainwork'], 16), 'work diverged')
            reward = 5_000_000_000 + 1000 * len(transactions)
            receipt = (first.coinbase, height, 0, len(ids), proof(ids, 0), 0, reward, payout)
            require(h.receipt(*receipt) == 1, 'unverified reward')
            output = b('gettxout', ids[0], 0)
            require(output['scriptPubKey']['hex'] == payout.hex(), 'wrong payout')
            require(a('getrawmempool') == [], 'mined transactions remain')
            report(template=label, height=height, job=first.args[1], hash=digest, work=h.work,
                   transaction_count=len(ids), size_limit=data['sizelimit'], reward=reward,
                   target=data['target'], nonce=first.args[-1], p2p_received=True,
                   stale_tip_rejected=True, light_wallet='verified')
            return ids[0], h, receipt

        first_id, _, _ = mine('empty', [])
        for _ in range(125):
            net.mine(a, payout)
        net.wait_tip(b, a('getbestblockhash'))
        funding = Tx([Source(first_id, 0, 5_000_000_000, own)],
                     [(1_000_000, payout)] * 3 + [(4_996_999_000, payout)])
        initial = funding.signed(buyer)
        mine('ordinary', [initial])
        require(b('gettxout', first_id, 0) is None, 'reward not spent')

        def order(index):
            terms = escrow(sha(bytes([index])), buyer.public, agent.public, platform.public,
                           sha(os.urandom(32)), 9701, 300, 1000, sha(b'file'), sha(b'pack'), seller.public)
            return Tx([funding.output(initial, index, own)],
                      [(11001, lock(terms)), (987999, payout)]).signed(buyer)

        mine('escrow', [order(0)])
        parent_tx = Tx([funding.output(initial, 1, own)], [(999000, payout)])
        parent = parent_tx.signed(buyer)
        child = Tx([parent_tx.output(parent, 0, own)],
                   [(998000, lock(p2pk(seller.public)))]).signed(buyer)
        old, wallet, old_receipt = mine('mixed-with-dependent-child', [parent, child, order(2)])
        disconnected = a('getbestblockhash')
        a('invalidateblock', disconnected)
        for _ in range(2):
            net.mine(a, payout, tag=b'new branch')
        net.wait_tip(b, a('getbestblockhash'))
        for node in (a, b):
            require(node('gettxout', old, 0) is None, 'disconnected reward survived')
        replacement = headers(b)
        wallet.prefer(replacement.chain)
        try:
            wallet.receipt(*old_receipt)
        except ValueError as err:
            require(str(err) == 'invalid inclusion', 'unexpected receipt error')
        else:
            raise AssertionError('detached coinbase proof accepted')
        report(disconnected=disconnected, replacement=b('getbestblockhash'),
               revoked_reward=old, removed_from_both=True, old_receipt_rejected=True,
               replacement_work=wallet.work)


def cli_smoke(daemon, root):
    # Exercise actual process boundaries, including a graceful shutdown and restart.
    own = p2pk(Key().public)
    env = dict(os.environ, XCHAIN_STRATUM_PASSWORD=secrets.token_hex(24))
    here = Path(__file__).resolve().parent
    server = [sys.executable, '-Bu', str(here/'stratum.py'), '--daemon', daemon,
              '--data', str(root), '--address', address(own)]
    with subprocess.Popen(server, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          text=True) as pool:
        try:
            require(select.select([pool.stdout], [], [], 15)[0], 'CLI startup timeout')
            message = pool.stdout.readline().strip().split()
            require(message[:-1] == ['Stratum', 'V1', 'local', 'test', 'server', '127.0.0.1'],
                    'unexpected pool startup')
            result = subprocess.run([sys.executable, '-Bu', str(here/'stratum_miner.py'),
                                     '--port', message[-1], '--blocks', '2'], env=env,
                                    stdout=subprocess.PIPE, text=True, timeout=30, check=True)
            accepted = [json.loads(line)['hash'] for line in result.stdout.splitlines()]
        finally:
            if pool.poll() is None:
                pool.send_signal(signal.SIGINT)
            require(pool.wait(timeout=20) == 0, 'CLI unclean shutdown')
    with net.running(daemon, root) as node:
        require(node('getblockcount') == 2 and accepted == [node('getblockhash', i) for i in (1, 2)],
                'CLI blocks not persisted')
        for digest in accepted:
            reward = node('getblock', digest)['tx'][0]
            require(node('gettxout', reward, 0)['scriptPubKey']['hex'] == lock(own).hex(),
                    'CLI wrong payout')
        report(cli_processes=['pool', 'miner', 'node'], persisted_after_restart=len(accepted))


def main():
    daemon = os.environ['XCHAIN_DAEMON']
    root = Path(tempfile.mkdtemp(prefix='stratum-'))
    first, second = net.free_ports(2)
    with net.running(daemon, root/'A', p2p=first) as a, \
         net.running(daemon, root/'B', serial=True, p2p=second, peers=[first]) as b:
        net.wait_for(lambda: a('getconnectioncount') == b('getconnectioncount') == 1, 'native peer')
        exercise(a, b)
    cli_smoke(daemon, root/'CLI')
    print('PASS Stratum V1 software worker, GBT, 2-node P2P, reward, reorg and light wallet')


if __name__ == '__main__':
    main()
