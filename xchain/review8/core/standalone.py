"""Offline handover on a new quick-test chain. No external services or application index."""
from contextlib import closing
from hashlib import sha256
from time import monotonic

from xchain.recovery.cold_restart import agree, produce, template
from xchain.recovery.fixture import check, lab, log, node, setup


def history(rpc, tx, height):
    """Read every block body in order, checking links and a confirmed non-coinbase spend."""
    previous = rpc('getblockhash', 0)
    check(previous == lab.FAST_GENESIS, 'unexpected genesis')
    stream = sha256(bytes.fromhex(previous))
    seen = []
    for h in range(1, height + 1):
        tip = rpc('getblockhash', h)
        raw = bytes.fromhex(rpc('getblock', tip, 0))
        check(len(raw) > 80 and lab.txid(raw[:80]) == tip and
              raw[4:36][::-1].hex() == previous, 'history mismatch')
        stream.update(sha256(raw).digest())
        if tx in raw:
            seen.append(h)
        previous = tip
    check(seen == [508], 'missing or repeated test payment')
    return stream.hexdigest()


def view(rpc, tx, source, height, dest):
    check(not rpc('getblockchaininfo')['pruned'], 'history pruned')
    check(rpc('gettxout', source, 0, False) is None, 'source must remain spent')
    utxo = rpc('gettxout', lab.txid(tx), 0, False)
    check(utxo and not utxo['coinbase'] and utxo['scriptPubKey']['hex'] == dest.hex() and
          round(utxo['value'] * 100000000) == lab.REWARD - 10000 and
          utxo['confirmations'] == height - 507, 'wrong confirmed output')
    check(rpc('getrawmempool') == [], 'unexpected pending payment')


def run(owner, buyer):
    binary, root = setup('handover-')
    started = monotonic()
    lock, dest = lab.keylock(owner), lab.keylock(buyer)
    prev = lab.double(lab.coinbase(5, lock))
    source = prev[::-1].hex()
    tx = lab.signed_tx(owner, [(prev, 0, lab.REWARD)], [(lab.REWARD - 10000, dest)])
    pa, pb, pc = lab.ports(3)
    with node(binary, root/'A', 'origin', p2p=pa) as a:
        for _ in range(507):
            lab.mine(a, lock)
        check(a('getconnectioncount') == 0, 'unexpected peer')
        check(a('sendrawtransaction', tx.hex()) == lab.txid(tx), 'payment not admitted')
        tip = lab.mine(a, lock, [tx])
        view(a, tx, source, 508, dest)
        original = history(a, tx, 508)
        check(not (root/'B').exists(), 'new directory required')
        with node(binary, root/'B', 'empty', p2p=pb, peer=pa) as b:
            agree((a, b), 'empty-B', 508, tip)
            check(history(b, tx, 508) == original, 'first transfer')
            view(b, tx, source, 508, dest)
        lab.wait(lambda: a('getconnectioncount') == 0, 'B stopped')
        for _ in range(6):
            tip = lab.mine(a, lock)
        with node(binary, root/'B', 'catchup', p2p=pb, peer=pa) as b:
            agree((a, b), 'catchup-B', 514, tip)
            view(b, tx, source, 514, dest)
            reference = history(a, tx, 514)
            check(history(b, tx, 514) == reference, 'catch-up differs')
    # A stays off. B starts again as the sole source for a new peer, with no imported state.
    check(not (root/'C').exists(), 'must not seed the replacement')
    with node(binary, root/'B', 'serve', p2p=pb) as b, \
            node(binary, root/'C', 'replace', p2p=pc, peer=pb) as c:
        agree((b, c), 'empty-C', 514, tip)
        check(history(c, tx, 514) == reference, 'replacement history')
        view(c, tx, source, 514, dest)
        tip = produce((b, c), 'independent', lock, 515, tip)
    with node(binary, root/'B', 'reopen', p2p=pb) as b, \
            node(binary, root/'C', 'reopen', p2p=pc, peer=pb) as c:
        agree((b, c), 'reopen', 515, tip)
        for name, rpc in [('B', b), ('C', c)]:
            view(rpc, tx, source, 515, dest)
            template(rpc, name, 'reopen', tip, 515, False)
        final = history(b, tx, 515)
        check(history(c, tx, 515) == final, 'reopened histories differ')
    log('standalone', network=lab.CHAIN, verifiedBlocks=515, replacedSource=True,
        historyDigest=final, emptyJoins=2, lag=6, paymentHeight=508, occurrences=1,
        submissions=1, spentAndUnspentVerified=True, nextTask=516, sameHost=True,
        seconds=round(monotonic()-started, 3), cleanExit=True)


if __name__ == '__main__':
    with closing(lab.Key()) as owner, closing(lab.Key()) as buyer:
        run(owner, buyer)
