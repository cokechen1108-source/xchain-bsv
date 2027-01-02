"""Check the actual default (no CLI override), local templates and legacy addresses."""
import argparse
from contextlib import closing, contextmanager
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'm1'))
import accept as lab


def address(prefix):
    # Identical public fixture, different network byte. Never generate a private key here.
    raw = bytes([prefix]) + bytes(range(20))
    value = int.from_bytes(raw + lab.double(raw)[:4], 'big')
    alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    chars = ''
    while value:
        value, index = divmod(value, 58)
        chars = alphabet[index] + chars
    return chars


@contextmanager
def no_override(daemon, path, port):
    # The historical test driver always passes an explicit low fee. Omit only that
    # argument from this new test; do not change any older harness or RPC result.
    spawn = lab.subprocess.Popen

    def default_args(cmd, **kwargs):
        fixed = '-minminingtxfee=0.00000001'
        lab.check(cmd.count(fixed) == 1, 'unexpected test driver')
        args = [a for a in cmd if a != fixed]
        lab.check(not any('minminingtxfee' in a for a in args), 'default must be unforced')
        return spawn(args, **kwargs)

    with patch.object(lab.subprocess, 'Popen', default_args):
        with lab.node(daemon, path, port) as rpc:
            # The other two nodes need explicit overrides, so restore before yielding.
            with patch.object(lab.subprocess, 'Popen', spawn):
                yield rpc


def check_policy(daemon, path, key):
    port, one, two = lab.ports(3)
    lock = lab.keylock(key)
    with no_override(daemon, path/'default', port) as rpc, \
            lab.node(daemon, path/'low', one, port, minfee='0.00000001') as low, \
            lab.node(daemon, path/'high', two, port, minfee='0.00010000') as high:
        lab.wait(lambda: rpc('getconnectioncount') == 2, 'connection')
        peers = [rpc, low, high]
        rates = [int(Decimal(str(peer('getsettings')['minminingtxfee'])) * 10**8) for peer in peers]
        lab.check(rates == [1000, 1, 10000], 'wrong mining rate')
        lab.report('fee', chain=lab.CHAIN, explicit=[False, True, True], rates=rates,
                   daemon_sha256=sha256(daemon.read_bytes()).hexdigest())
        # The node deliberately disables legacy validation. Never re-enable it.
        disabled = rpc('validateaddress', address(0x37), reject=True)
        lab.check(disabled['code'] == -32601 and 'isolated PQ' in disabled['message'],
                  'legacy RPC must stay disabled')
        changed = [address(p) != address(p+1) for p in (0x37, 0x75)]
        lab.check(all(changed), 'legacy addresses would change')
        lab.report('legacy', genesis=rpc('getblockhash', 0), validateaddress=disabled['code'],
                   base58_prefixes=[55, 117], same_payload_different_prefix_changed=changed)
        for _ in range(510):
            parent = lab.mine(rpc, lock)
        lab.wait_tip([low, high], parent)

        def payment(h, fee, dest=lock):
            source = lab.double(lab.coinbase(h, lock))
            return lab.signed_tx(key, [(source, 0, lab.REWARD)], [(lab.REWARD - fee, dest)])

        # The serialized size is fixed by the single input, 3,740-byte unlock and output.
        size = 4 + 1 + 36 + 3 + 3740 + 4 + 1 + 8 + 1 + len(lock) + 4
        txs = [payment(5, size-1), payment(6, size), payment(7, size*10)]
        lab.check(all(len(t) == size for t in txs), 'size')
        denied = payment(8, size*10, b'\x51')
        error = rpc('sendrawtransaction', denied.hex(), reject=True)
        lab.check('pq-nonstandard-output' in error['message'], 'nonstandard admission')
        ids = [rpc('sendrawtransaction', t.hex()) for t in txs]
        for peer in peers:
            lab.wait(lambda: set(peer('getrawmempool')) == set(ids), 'shared pool')
        chosen = []
        for peer in peers:
            rows = peer('getblocktemplate')['transactions']
            selected = {row['txid'] for row in rows}
            lab.check(selected <= set(ids) and lab.txid(denied) not in selected, 'unfiltered template')
            chosen.append([txid in selected for txid in ids])
        lab.check(chosen == [[False, True, True], [True]*3, [False, False, True]],
                  ('fee selection', chosen))
        tip = lab.mine(low, lock, txs)
        lab.wait_tip([rpc, high], tip)
        lab.report('selection', bytes_per_payment=size, fees=[size-1, size, size*10],
                   selected=chosen, pool_size=3, nonstandard='pq-nonstandard-output',
                   in_any_template=False, common_tip=tip, lower_fee_block_accepted=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    lab.check(__debug__ and not lab.FIELD and lab.HOST == '127.0.0.1', 'loopback only')
    with closing(lab.Key()) as key:
        check_policy(args.daemon, Path(tempfile.mkdtemp(dir=args.scratch, prefix='fee-')), key)
    lab.report('complete', passed=True, stopped=True)
