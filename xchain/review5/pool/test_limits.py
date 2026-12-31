"""Small local fixtures check pool bounds without allocating or mining a full block."""
from unittest import TestCase

from xchain.m2.mining import stratum


class PoolLimits(TestCase):
    def setUp(self):
        self.payout = bytes.fromhex('76a820' + '01' * 32 + '88ac')
        self.template = dict(height=1, previousblockhash=stratum.GENESIS,
                             curtime=100, mintime=90, bits=f'{stratum.BITS:08x}', version=4,
                             target=f'{stratum.target(stratum.BITS):064x}', coinbasevalue=0,
                             transactions=[], sizelimit=128_000_000)
        self.info = dict(maxblocksize=1_000_000_000, maxminedblocksize=1_000_000_000)
        self.queries = 0

    def rpc(self, name, *args):
        if name == 'getinfo':
            self.queries += 1
            return self.info
        if name == 'getmempoolinfo':
            return dict(size=len(self.template['transactions']), bytes=0)
        if name == 'getblockheader':
            self.assertEqual(args, (stratum.GENESIS,))
            return dict(height=0)
        if name == 'getbestblockhash':
            return stratum.GENESIS
        if name == 'getblocktemplate':
            return self.template
        self.fail('unexpected method')

    def build(self):
        return stratum.Work.build(self.rpc, self.payout)

    def test_decimal_limit_changes_per_node(self):
        self.assertEqual(stratum.block_limit(self.rpc), 999_999_000)
        for mined in (8_000_000, 48_000_000):
            self.info.update(maxblocksize=128_000_000, maxminedblocksize=mined)
            self.assertEqual(stratum.block_limit(self.rpc), mined)
        self.info.update(maxminedblocksize=1_000_000_000)
        self.assertEqual(stratum.block_limit(self.rpc), 127_999_000)
        self.assertEqual(self.queries, 4)

    def test_template_default_does_not_set_pool_limit(self):
        self.build()
        # Tiny stand-in for a template that advertises less than the actual candidate.
        self.template['sizelimit'] = 1
        self.assertIsNotNone(self.build())
        self.info.update(maxblocksize=1001)
        self.template['sizelimit'] = 1_000_000_000
        with self.assertRaisesRegex(ValueError, 'block too large'):
            self.build()
        self.assertEqual(self.queries, 3)

    def test_exact_serialized_size_with_count_and_reward(self):
        # Include the 252 -> 253 CompactSize boundary. Synthetic payloads only, no node.
        for n in (251, 252):
            self.info.update(maxblocksize=1_000_000_000, maxminedblocksize=1_000_000_000)
            self.template['transactions'] = [
                dict(data=b.hex(), txid=stratum.txid(b), fee=0, depends=[])
                for b in (stratum.make_coinbase(i+1, self.payout, 10, b'size') for i in range(n))]
            job = self.build()
            header, coinbase = job.assemble(bytes(8), 0)
            self.assertEqual(len(job.count), 1 if n == 251 else 3)
            total = len(header + job.count + coinbase + job.wires)
            self.info.update(maxblocksize=total+1000, maxminedblocksize=total)
            self.assertEqual(self.build().wires, job.wires)
            for receive, mine in ((total+999, total), (total+1000, total-1)):
                self.info.update(maxblocksize=receive, maxminedblocksize=mine)
                with self.assertRaisesRegex(ValueError, 'block too large'):
                    self.build()

    def test_missing_malformed_or_unavailable_limits_stop_job(self):
        good = self.info
        for key in good:
            for value in (0, -1, None, True, False, '1000000000', 1e9, 1 << 64):
                self.info = dict(good, **{key: value})
                with self.assertRaisesRegex(ValueError, 'invalid block limits'):
                    self.build()
        for incomplete in (None, {}, [], dict(maxblocksize=1000000000),
                           dict(maxminedblocksize=1000000000), dict(good, maxblocksize=1000)):
            self.info = incomplete
            with self.assertRaisesRegex(ValueError, 'block limits'):
                self.build()

        def unavailable(method, *args):
            if method == 'getinfo':
                raise OSError('synthetic offline test')
            return self.rpc(method, *args)
        with self.assertRaises(OSError):
            stratum.Work.build(unavailable, self.payout)

    def test_invalid_template_still_rejected(self):
        self.template['transactions'] = [dict(data='00', txid='00'*32, fee=0, depends=[])]
        with self.assertRaisesRegex(ValueError, 'transaction mismatch'):
            self.build()
