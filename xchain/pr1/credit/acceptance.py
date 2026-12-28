"""Multi-input, co-signed release and WALLET + CHAIN + INDEX rollback on isolated test nodes."""
import argparse
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
from types import SimpleNamespace

from ...m2 import sdk as pq
from ...m3 import credit, sdk
from ...m3.envelope import canonical
from ...m3.tests.acceptance import (RATE, REWARD, Branch, check, digest, double, mine,
                                    node, ports, prefund, signed_tx, txid, wait_tip)
from ..wallet.guard import lookup


def lock(owner):
    return bytes.fromhex(pq.lock_hex(owner.address))


class TestSigner:
    """Adapt a temporary wallet to M1's native multi-input transaction fixture."""
    def __init__(self, owner):
        self.tagged = b'\x01' + bytes.fromhex(owner.public_key)
        self.owner = owner

    def sign(self, message):
        return self.owner._key.sign(message) + b'\x41'


@contextmanager
def peer(program, buyer):
    # One private pipe per run. Never put the backup, the passphrase, or signed
    # responses in argv, files, logs or returned evidence.
    with subprocess.Popen(['node', str(program)], text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        def exchange(op, **fields):
            proc.stdin.write(json.dumps(dict(op=op, **fields))+'\n')
            proc.stdin.flush()
            answer = proc.stdout.readline()
            check(bool(answer), 'wallet peer closed')
            return json.loads(answer)

        try:
            password = secrets.token_hex(24)
            initialized = exchange('init', password=password, backup=pq.backup_wallet(buyer, password))
            check(initialized['address'] == buyer.address, 'wallet interoperability')
            yield exchange
        finally:
            proc.stdin.close()
            check(proc.wait(timeout=20) == 0, 'wallet peer exit')


def broadcast(branch, tx):
    check(branch.rpc('sendrawtransaction', tx['hex']) == tx['txid'], 'pool acceptance')
    branch.confirm(tx)


def orders(branch, index, seller, buyer, buyer_rewards):
    s, b = seller.address, buyer.address
    post = branch.event
    post(seller, credit.identity(digest('seller')))
    post(buyer, credit.identity(digest('buyer')))
    first = digest('one')
    amount = REWARD + REWARD//5  # neither input alone can cover it
    offer = post(seller, credit.promise(b, first, amount))
    srcs = [(double(raw), 0, REWARD) for raw in buyer_rewards]
    outputs = [(amount, lock(seller)), (2*REWARD-amount-10000, lock(buyer))]
    raw = signed_tx(TestSigner(buyer), srcs, outputs)
    multi = txid(raw)
    broadcast(branch, dict(hex=raw.hex(), txid=multi))
    paid = post(buyer, credit.paid(offer, multi))
    sent = post(seller, credit.deliver(paid, first))
    honest = post(buyer, credit.honest(sent, digest('receipt')))
    multi_result = index.sync()
    check(not multi_result['rejected'], 'multi-input indexed')
    details = index.get(honest)['details']
    check(details['payment_txid'] == multi and details['amount'] == amount
          and details['subject'] == s and details['reviewer'] == b, 'multi-payment details')

    joint = pq.joint_address(b, s)
    fund_value = 2_000_000
    deposit = branch.pay(buyer, SimpleNamespace(address=joint), fund_value)
    coin = dict(address=joint, txid=deposit, vout=0, value=fund_value)
    plan = pq.release(coin, s, RATE)
    release_amount = plan['outputs'][0]['value']
    offer = post(seller, credit.promise(b, digest('two'), release_amount))
    release = pq.combine(plan, [pq.sign_plan(w, plan) for w in (buyer, seller)])
    broadcast(branch, release)
    paid = post(buyer, credit.paid(offer, release['txid']))
    claim = post(buyer, credit.fraud(paid, digest('claim')))
    joint_result = index.sync()
    check(not joint_result['rejected'], 'joint release indexed')
    joint_details = index.get(claim)['details']
    check(joint_details['payment_txid'] == release['txid'] and
          joint_details['joint_address'] == joint and joint_details['amount'] == release_amount and
          joint_details['subject'] == s and joint_details['reviewer'] == b, 'joint details')
    check(len(index.reviews(s)) == 2 and [t['type'] for t in index.reviews(s)]
          == ['honest','fraud'], 'two reviews')
    return dict(multi=dict(inputs=len(srcs), amount=amount, txid=multi, bytes=len(raw),
                           receipt=details['paid_txid'], delivery=sent, honest=honest),
                joint=dict(inputs=1, signers=2, deposit=deposit, release=release['txid'],
                           amount=release_amount, bytes=release['bytes'], receipt=paid, fraud=claim),
                after_multi=multi_result, after_release=joint_result)


def source(who, tx, n, value):
    return dict(txid=tx['txid'], vout=n, address=who.address, value=value)


def live(rpc, src):
    return lookup(rpc, src['txid'], src['vout'])


def wallet_check(wallet, rpc, src, expected, signed):
    verdict = wallet('check', source=src, utxo=live(rpc, src))
    check(verdict == dict(status=expected, signed=signed), 'wallet source reconciliation')
    return verdict


def fund(branch, faucet, reward, buyer, amount):
    # The isolated test faucet, not the buyer's wallet, creates the two
    # competing grants for the fork. No payment is retried or re-signed.
    src = dict(address=faucet.address, txid=txid(reward), vout=0, value=REWARD)
    plan = pq.payment(src, buyer.address, amount, RATE)
    tx = pq.combine(plan, [pq.sign_plan(faucet, plan)])
    broadcast(branch, tx)
    return source(buyer, tx, 0, amount)


def run(daemon, root, program):
    first, second = ports(2)
    db = root/'credit.db'
    with ExitStack() as stack:
        seller, buyer, faucet = [pq.create_wallet() for _ in range(3)]
        for w in (seller, buyer, faucet):
            stack.callback(w.close)
        wallet = stack.enter_context(peer(program, buyer))
        payout = lock(seller)
        with node(daemon, root/'a', first) as a:
            rewards, proof = prefund(a, [payout, lock(buyer), lock(buyer), lock(buyer), lock(faucet)])
            funds = {w.address:dict(address=w.address, txid=txid(raw), vout=0, value=REWARD)
                     for w,raw in zip((seller,buyer), rewards)}
            active = Branch(a,payout,funds)
            index = stack.enter_context(sdk.Client(a,db))
            evidence = orders(active, index, seller, buyer, rewards[2:4])
            evidence['funding'] = proof
            offer = active.event(seller, credit.promise(buyer.address,digest('fork'),900001))
            common = index.sync()
            with node(daemon,root/'b',second,first) as b:
                wait_tip((b,),common['tip'])
            old = fund(active, faucet, rewards[4], buyer, 2_500_000)
            before = wallet_check(wallet, a, old, 'AVAILABLE', False)
            payment = wallet('pay', source=old, to=seller.address, amount=900001,
                             rate=RATE, utxo=live(a, old))
            check(wallet('restore') == dict(address=buyer.address, count=1), 'signed vault')
            reserved = wallet_check(wallet, a, old, 'SIGNED', True)
            tx = payment['transaction']
            broadcast(active, tx)
            change = source(buyer, tx, 1, payment['plan']['outputs'][1]['value'])
            declaration = wallet('record', source=change, record=credit.paid(offer,tx['txid']),
                                 rate=RATE, utxo=live(a,change))['transaction']
            broadcast(active, declaration)
            receipt = source(buyer, declaration, 0, change['value']-declaration['fee'])
            former = index.sync()
            check(former['added']==3 and not former['rejected'] and index.get(declaration['txid'])
                  and index.get(declaration['txid'])['details']['payment_txid']==tx['txid'],
                  'old branch confirmed')
            spent = wallet_check(wallet, a, old, 'SPENT', True)
            pending = wallet_check(wallet, a, receipt, 'AVAILABLE', False)

        with node(daemon,root/'b',second) as b:
            check(b('getbestblockhash')==common['tip'], 'fork base')
            alternative = fund(Branch(b,payout,{}), faucet, rewards[4], buyer, 2_600_000)
            for _ in range(3):
                winner = mine(b, payout, tag=b'winning branch')
            with node(daemon,root/'a',first,second) as a:
                wait_tip((a,b),winner)
                index.rpc = a  # same process, same warm cache, new node handle
                current = index.sync()
                check((current['tip'],current['removed'],current['added']) == (winner,3,4)
                      and current['records']==common['records'] and current['rejected']==0,
                      'correct detach and attach')
                check(index.get(declaration['txid']) is None and index.get(offer) is not None,
                      'orphan receipt removed, offer kept')
                snapshot = index.snapshot()
                check(all(row['txid'] not in {old['txid'], tx['txid'], declaration['txid']}
                          for row in snapshot['payments']), 'orphan outputs removed')
                check([t['type'] for t in index.reviews(seller.address)] == ['honest','fraud'],
                      'prior ratings retained')
                with sdk.Client(b,root/'fresh.db') as rebuilt:
                    rebuilt.sync()
                    check(rebuilt.snapshot()==snapshot,'independent replay')
                check(wallet('restore') == dict(address=buyer.address, count=2), 'restore signatures')
                states = {name:wallet_check(wallet,a,coin,status,signed)
                          for name,coin,status,signed in [
                              ('old_grant',old,'SPENT',True), ('old_change',change,'SPENT',True),
                              ('orphan_output',receipt,'SPENT',False),
                              ('replacement',alternative,'AVAILABLE',False)]}
                for coin in [old,change,receipt,alternative]:
                    check(live(a,coin)==live(b,coin),'independent node balances')
                check(a('getrawmempool') == b('getrawmempool') == [], 'orphan branch not relayed')
                evidence.update(common=common, former=former, current=current,
                                wallet_before=[before,reserved,spent], old_output=pending,
                                wallet_after=states, restored_signatures=2, nodes_agree=True,
                                replay_equal=True, old_payment=tx['txid'], old_receipt=declaration['txid'],
                                replacement=alternative['txid'], replacement_units=alternative['value'],
                                logical_sha256=sha256(canonical(snapshot)).hexdigest(),
                                network=pq.network, genesis=pq.genesis)
    return evidence


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('daemon','scratch','peer','out'):
        parser.add_argument('--'+name, type=Path, required=True)
    p = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix='fork-', dir=p.scratch))
    result = run(p.daemon, folder, p.peer)
    result['daemon_sha256'] = sha256(p.daemon.read_bytes()).hexdigest()
    result['peer_sha256'] = sha256(p.peer.read_bytes()).hexdigest()
    with p.out.open('x') as f:
        json.dump(result, f, indent=2)
        f.write('\n')
    print('reorg verified',result['current'],result['wallet_after'])
