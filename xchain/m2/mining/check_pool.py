"""Isolated software pool, native P2P and inclusion/reorg acceptance. No live funds."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import secrets
import sys
import tempfile

from light import BITS, CHAIN, GENESIS, Headers, outputs, proof, txid
from stratum import serve
from stratum_miner import Miner

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sdk'))
from accept import HOST, REWARD, check, coinbase, mine, node, ports, reject, report, wait, wait_tip
import sdk


WORKER = 'lab.worker'
AMOUNT = 1_000_000


def signing(owner, source, destination, value):
    coin = dict(txid=txid(source), vout=0, value=REWARD, address=owner.address)
    plan = sdk.payment(coin, destination.address, value, rate=1000)
    signed = sdk.combine(plan, [sdk.sign_plan(owner, plan)])
    raw = bytes.fromhex(signed['hex'])
    check(txid(raw) == signed['txid'] and len(raw) == signed['bytes'], 'SDK serialization')
    return raw, signed['fee']


def denied(reason, operation, *args):
    try:
        operation(*args)
    except ValueError as error:
        check(str(error) == reason, (reason, str(error)))
        return
    raise AssertionError('failed to reject: ' + reason)


def headers(rpc):
    return [bytes.fromhex(rpc('getblockheader', rpc('getblockhash', h), False))
            for h in range(rpc('getblockcount') + 1)]


def inspect_chain(rpc, chain):
    check(int(rpc('getblockchaininfo')['chainwork'], 16) == chain.work, 'work mismatch')
    check(txid(chain.chain[-1]) == rpc('getbestblockhash'), 'tip mismatch')


def exercises(port, password, batch):
    with Miner(port) as client:
        client.request('mining.authorize', [WORKER, password], 25)
        client.subscribe()
        client.request('mining.authorize', [WORKER, secrets.token_hex(16)], 24)
    with Miner(port) as worker:
        worker.login(password)
        check(int(worker.job[6], 16) == BITS, 'unexpected nBits')
        low = worker.solve('low')
        worker.submit(low, 23)
        denied('proof of work', Headers().prefer, batch + [low.header])
        share = worker.solve('share')
        worker.submit(share)
        worker.submit(share, 22)
        solved = worker.solve()
        worker.submit(solved)
        worker.wait_next(solved.args[1])
        worker.submit(solved, 21)
    report('stratum-v1', subscription=True, authorized=True, difficulty=True, notify=True,
           accepted_share=True, invalid_header_rejected=True, rejected={'unsubscribed': 25, 'wrong_auth': 24,
                                          'low': 23, 'duplicate': 22, 'stale': 21})
    return solved


def issue_rewards(peers, payout, owner, dest, password):
    a, b, c = peers
    wait_tip(peers, a('getbestblockhash'))
    topology = [n('getconnectioncount') for n in peers]
    check(topology == [1, 2, 1], 'topology')
    check(all(p['addr'].startswith(HOST + ':') and p['version'] > 0
              for n in peers for p in n('getpeerinfo')), 'peer address')
    report('p2p', chain=CHAIN, genesis=GENESIS, topology=topology, loopback_only=True)
    with serve(a, payout, WORKER, password) as (host, port):
        check(host == HOST, 'pool on loopback')
        first = exercises(port, password, headers(c))
        check(outputs(first.coinbase) == [(REWARD, payout)], 'reward amount and lock')
        wait_tip(peers, txid(first.header))
        check(a('getblockcount') == 6, 'first pool reward height')
        payment, fee = signing(owner, first.coinbase, dest, AMOUNT)
        with Miner(port) as worker:
            worker.login(password)
            for h in range(7, 506):
                if h == 505:
                    check(a('gettxout', txid(first.coinbase), 0)['confirmations'] == 499, 'immature')
                    reject(a, payout, payment, 'immature-reward', 'bad-txns-premature-spend-of-coinbase')
                solved = worker.solve()
                worker.submit(solved)
                worker.wait_next(solved.args[1])
                check(a('getblockhash', h) == txid(solved.header), 'submitted block')
    common = txid(solved.header)
    wait_tip(peers, common)
    for peer in peers:
        reward = peer('gettxout', txid(first.coinbase), 0)
        check(reward['confirmations'] == 500 and reward['coinbase'], 'mature reward')
    report('pool-rewards', blocks=500, height=505, first=txid(first.header),
           mature_reward=txid(first.coinbase), confirmations=500, tip=common)
    return first.coinbase, payment, fee, common


def check_proofs(rpc, ids, payment, destination, cases):
    chain = Headers()
    batch = headers(rpc)
    denied('wrong genesis', chain.add, batch[1])
    denied('foreign parent', chain.prefer, [batch[0], batch[2]])
    denied('wrong target', chain.prefer, [batch[0], batch[1][:72] + bytes(4) + batch[1][76:]])
    chain.prefer(batch)
    denied('insufficient work', chain.prefer, batch)
    inspect_chain(rpc, chain)
    h = len(batch) - 1
    index = ids.index(txid(payment))
    path = proof(ids, index)
    receipt = (payment, h, index, len(ids), path, 0, AMOUNT, destination)
    check(chain.receipt(*receipt) == 1, 'missing receipt')
    denied('wrong payment', chain.receipt, *receipt[:6], AMOUNT + 1, destination)
    denied('wrong payment', chain.receipt, *receipt[:7], b'')
    denied('invalid inclusion', chain.receipt, *receipt[:4], path[:-1], *receipt[5:])
    denied('invalid inclusion', chain.receipt, *receipt[:4], path[:-1] + [bytes(32)], *receipt[5:])
    # Three leaves require duplication of the last leaf only at the first level.
    odd = proof(ids, 2)
    last = cases[ids[2]]
    amount = AMOUNT if last == payment else AMOUNT + 1
    check(chain.receipt(last, h, 2, 3, odd, 0, amount, destination) == 1, 'odd branch')
    denied('odd proof', chain.receipt, last, h, 2, 3, [bytes(32)] + odd[1:], 0, amount, destination)
    report('light', headers=len(batch), work=chain.work, height=h, txid=txid(payment),
           confirmations=1, count=len(ids), index=index, path=[s.hex() for s in path],
           rejected=['genesis', 'parent', 'target', 'equal work', 'amount', 'script',
                     'truncated proof', 'altered sibling', 'odd leaf'])
    return chain, receipt


def spend_rewards(a, b, payout, owner, dest, payment, fee, password):
    second, extra_fee = signing(owner, coinbase(5, payout), dest, AMOUNT + 1)
    cases = {txid(tx): tx for tx in (payment, second)}
    for tid, raw in cases.items():
        check(a('sendrawtransaction', raw.hex()) == tid, 'spending accepted')
    wait(lambda: set(b('getrawmempool')) == set(cases), 'payment relay')
    wait(lambda: {t['txid'] for t in a('getblocktemplate')['transactions']} == set(cases),
         'node template includes both spends')
    with serve(a, payout, WORKER, password) as (_, port), Miner(port) as worker:
        worker.login(password)
        result = worker.solve()
        worker.submit(result)
    loser = txid(result.header)
    wait_tip((a, b), loser)
    ids = b('getblock', loser, 1)['tx']
    check(ids[0] == txid(result.coinbase) and set(ids[1:]) == set(cases), 'block content')
    check(outputs(result.coinbase) == [(REWARD + fee + extra_fee, payout)], 'fees credited')
    wire = result.header + bytes([len(ids)]) + result.coinbase + b''.join(cases[i] for i in ids[1:])
    for peer in (a, b):
        check(peer('getblock', loser, 0) == wire.hex(), 'raw block disagreement')
        check(peer('gettxout', txid(payment), 0, False)['confirmations'] == 1, 'confirmed payment')
    report('reward-spent', height=506, block=loser, payment=txid(payment), tx_bytes=len(payment),
           fee=fee, total_fees=fee + extra_fee, beneficiary=AMOUNT, peers=2)
    chain, receipt = check_proofs(b, ids, payment, bytes.fromhex(sdk.lock_hex(dest.address)), cases)
    return loser, ids[0], chain, receipt


def run(daemon, root, owner, dest):
    password = secrets.token_hex(24)
    one, two, three = ports(3)
    payout = bytes.fromhex(sdk.lock_hex(owner.address))
    with node(daemon, root/'A', one) as a:
        for _ in range(5):
            mine(a, payout)
        with node(daemon, root/'B', two, one) as b:
            with node(daemon, root/'C', three, two) as c:
                reward, payment, fee, common = issue_rewards((a, b, c), payout, owner, dest, password)
            loser, orphan, chain, receipt = spend_rewards(a, b, payout, owner, dest, payment, fee, password)

    # Offline C spends the same output differently and builds the higher-work branch.
    replacement, _ = signing(owner, reward, dest, AMOUNT + 2)
    with node(daemon, root/'C', three) as c:
        check(c('getbestblockhash') == common, 'fork point')
        winner = mine(c, payout, [replacement], tag=b'winner')
        denied('insufficient work', chain.prefer, headers(c))
        check(chain.receipt(*receipt) == 1, 'equal work removed receipt')
        best = mine(c, payout)
        with node(daemon, root/'B', two, three) as b:
            wait_tip((b,), best)
            with node(daemon, root/'A', one, two) as a:
                wait_tip((a, b, c), best)
                for peer in (a, b, c):
                    check(peer('getblockhash', 506) == winner, 'fork retained')
                    check(peer('gettxout', orphan, 0, False) is None, 'orphan reward retained')
                    check(peer('gettxout', txid(payment), 0, False) is None, 'orphan payment retained')
                    check(peer('gettxout', txid(replacement), 0, False)['confirmations'] == 2,
                          'replacement missing')
                chain.prefer(headers(a))
                inspect_chain(a, chain)
                denied('invalid inclusion', chain.receipt, *receipt)
                ids = a('getblock', winner, 1)['tx']
                check(ids[1] == txid(replacement), 'winning txid')
                check(chain.receipt(replacement, 506, 1, 2, proof(ids, 1), 0, AMOUNT + 2,
                                    bytes.fromhex(sdk.lock_hex(dest.address))) == 2, 'new receipt')
                report('reorg', fork_height=505, stale=loser, winner=winner, tip=best, work=chain.work,
                       old_receipt_rejected=True, replacement=txid(replacement), confirmations=2, peers=3)

    with node(daemon, root/'A') as a:
        inspect_chain(a, chain)
        check(a('getconnectioncount') == 0, 'network should be offline')
        check(a('gettxout', txid(replacement), 0, False)['confirmations'] == 2, 'restart UTXO')
        check(a('gettxout', txid(payment), 0, False) is None, 'restart orphan')
        report('restart', tip=best, height=a('getblockcount'), isolated=True, confirmed=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    args.scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    where = Path(tempfile.mkdtemp(dir=args.scratch, prefix='pool-'))
    report('node', sha256=sha256(args.daemon.read_bytes()).hexdigest(), bits=hex(BITS))
    with ExitStack() as stack:
        payer = sdk.create_wallet()
        stack.callback(payer.close)
        recipient = sdk.create_wallet()
        stack.callback(recipient.close)
        run(args.daemon, where, payer, recipient)
    report('complete', status='passed')
