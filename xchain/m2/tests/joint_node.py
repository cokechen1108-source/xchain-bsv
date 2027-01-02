"""Exercise the native two-signature path independently from both SDK encoders."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
from accept import (Key, FIRST_REWARD, REWARD, block, check, coinbase, double, keylock, mine,
                    node, ports, push, reject, report, signed_tx, txid, wait)


def joint_lock(a, b):
    # Called with non-canonical argument order only in rejection tests.
    return keylock(a)[:-1] + b'\xad' + keylock(b)


class Signers:
    def __init__(self, first, second):
        self.a, self.b = first, second
        self.tagged = first.tagged

    def sign(self, msg):
        return (push(self.b.sign(msg)) + push(self.b.tagged),
                push(self.a.sign(msg)) + push(self.a.tagged))


def exercise(rpc, peer, a, b):
    plain, other, joint = keylock(a), keylock(b), joint_lock(a, b)
    for _ in range(FIRST_REWARD + 500):
        mine(rpc, plain)
    unit = (REWARD - 100_000) // 517
    locks = [joint]*512 + [plain, joint_lock(a, a), joint_lock(b, a), joint, joint]
    fund = signed_tx(a, [(double(coinbase(FIRST_REWARD, plain)), 0, REWARD)],
                     [(unit, lock) for lock in locks])
    parent = mine(rpc, plain, [fund])
    wait(lambda: peer('getbestblockhash') == parent, 'funding')
    ref = double(fund)

    def spend(indices, outputs, *, src=joint, keys=(a, b), edit=lambda x, y: x+y):
        return signed_tx(Signers(*keys), [(ref, n, unit) for n in indices], outputs,
                         source_lock=src, edit=lambda chunks, _: edit(*chunks))

    release = [(unit-100_000, other)]
    for label, partial, reason in [
        ('chronicle-joint', lambda x, y: x[:2423]+b'\x61'+x[2424:]+y, 'pq-encoding'),
        ('only-first', lambda x, y: y, 'pq-encoding'),
        ('only-second', lambda x, y: x, 'pq-encoding'),
        ('first-twice', lambda x, y: y+y, 'pq-signature'),
        ('second-twice', lambda x, y: x+x, 'pq-signature'),
        ('wrong-order', lambda x, y: y+x, 'pq-signature'),
        ('extra-operand', lambda x, y: x+y+b'\x00', 'pq-encoding'),
        ('changed-first-signature', lambda x, y: x+y[:3]+bytes([y[3]^1])+y[4:], 'pq-signature'),
        ('changed-second-signature', lambda x, y: x[:3]+bytes([x[3]^1])+x[4:]+y, 'pq-signature'),
    ]:
        reject(rpc, plain, spend([515], release, edit=partial), label, reason)
    for pos, pair, name in [(513, (a, a), 'identical-keys'), (514, (b, a), 'unsorted-keys')]:
        reject(rpc, plain, spend([pos], release, src=locks[pos], keys=pair), name, 'pq-key-lock')
    valid = spend([515], release)
    check(len(valid[44:44+7480]) == 7480 and valid[41:44] == b'\xfd\x38\x1d', 'wire size')
    reject(rpc, plain, valid[:-41] + plain + valid[-4:], 'change-destination', 'pq-signature')
    # Mix signatures for two different payout choices on the same outpoint.
    half = (unit-100_000)//2
    divided = [(half, plain), (half, other)]
    alternative = spend([515], divided)
    offset = 44 + 3740
    reject(rpc, plain, valid[:offset] + alternative[offset:offset+3740] + valid[offset+3740:],
           'different-decisions', 'pq-signature')
    check(rpc('gettxout', txid(fund), 515) is not None, 'missing joint balance')
    split = spend([516], divided)
    for raw in (valid, split):
        check(rpc('sendrawtransaction', raw.hex()) == txid(raw), 'two signatures not accepted')
    tip = mine(rpc, plain, [valid, split])
    wait(lambda: peer('getbestblockhash') == tip, 'both outcomes relayed')
    for endpoint in [rpc, peer]:
        for raw, outs in [(valid, release), (split, divided)]:
            for n, (amount, script) in enumerate(outs):
                confirmed = endpoint('gettxout', txid(raw), n, False)
                check(confirmed['scriptPubKey']['hex'] == script.hex()
                      and round(confirmed['value']*100_000_000) == amount, 'wrong payout')
    report('joint-outcomes', release=txid(valid), split=txid(split), paid=release[0][0],
           per_party=half, nodes=2, unlock=7480, tip=tip)

    def bulk(start, n):
        return spend(range(start, start+n), [(unit*n - 100_000, plain)])
    reject(rpc, plain, bulk(0, 65), 'sixty-five-joint-inputs', 'pq-tx-budget')
    batches = [bulk(i, 64) for i in range(0, 512, 64)]
    single = signed_tx(a, [(ref, 512, unit)], [(unit-1000, other)])
    for raw in batches + [single]:
        check(rpc('sendrawtransaction', raw.hex()) == txid(raw), 'budget admission')
    height = rpc('getblockcount')+1
    _, excess = block(height, tip, plain, batches+[single])
    reason = rpc('submitblock', excess.hex())
    check(reason == 'pq-block-budget' and rpc('getbestblockhash') == tip, 'aggregate guard')
    def template():
        return [x['txid'] for x in rpc('getblocktemplate')['transactions']]
    wait(lambda: set(template()) == set(map(txid, batches)), 'assembler dual count')
    tip = mine(rpc, plain, batches)
    wait(lambda: peer('getbestblockhash') == tip, 'budget relay')
    check(rpc('getrawmempool') == [txid(single)], 'overflow not pending')
    wait(lambda: template() == [txid(single)], 'next template')
    final = mine(rpc, plain, [single])
    wait(lambda: peer('getbestblockhash') == final, 'final confirmation')
    report('signature-accounting', checks_per_tx=128, inputs_per_tx=64, checks_per_block=1024,
           rejected_checks=1025, reason=reason, next_block=final, nodes=2)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--daemon', required=True, type=Path)
    cli.add_argument('--scratch', required=True, type=Path)
    args = cli.parse_args()
    root = Path(tempfile.mkdtemp(prefix='joint-', dir=args.scratch))
    one, two = ports(2)
    with ExitStack() as stack:
        keys = []
        for _ in range(2):
            k = Key()
            stack.callback(k.close)
            keys.append(k)
        keys.sort(key=keylock)
        left = stack.enter_context(node(args.daemon, root/'left', one))
        right = stack.enter_context(node(args.daemon, root/'right', two, one))
        wait(lambda: left('getconnectioncount') == 1, 'connected')
        exercise(left, right, *keys)
    report('joint-complete', passed=True)
