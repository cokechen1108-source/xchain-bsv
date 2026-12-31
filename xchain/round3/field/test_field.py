"""Offline fixtures. Run only with the documented synthetic hash. Never contacts a node."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import secrets
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import collect, common, summary, wallet
from ...m2 import sdk
from ...m2.mining import light, stratum
from ...m2.mining.stratum_miner import Miner


def fake_hash(n):
    return f'{n+1:064x}'


def setUpModule():
    if light.GENESIS != fake_hash(0) or light.CHAIN != 'xchain-pq-v4':
        raise unittest.SkipTest('use only an isolated fixture process with synthetic genesis 1')


class OfflineTests(unittest.TestCase):
    def test_share_identity_includes_ntime(self):
        class ReachedAssembly(Exception):
            pass
        def assemble(extra, nonce, stamp):
            self.assertEqual((extra, nonce, stamp), (bytes(8), 0, 101))
            raise ReachedAssembly
        job = SimpleNamespace(job_id='fixture', stamp=100, state=(fake_hash(1),),
                              expires=float('inf'), assemble=assemble)
        session = SimpleNamespace(job=job, step=lambda *_: None, authorized=True, user='lab', extra1=bytes(4),
                                  seen={(bytes(8),100,0)}, server=SimpleNamespace(rpc=lambda _:fake_hash(1)))
        fields = ['lab','fixture','00000000','00000064','00000000']
        with self.assertRaises(stratum.Reject) as error:
            stratum.Session.submit(session, fields)
        self.assertEqual(error.exception.error[0], 22)
        fields[3] = '00000065'
        with self.assertRaises(ReachedAssembly):
            stratum.Session.submit(session, fields)

    def test_share_coverage_only_within_canonical_window(self):
        def window(t, u):
            pool = [dict(kind='start', mono_ns=0, unix_ns=0),
                    dict(kind='share', status='accepted', mono_ns=t*10**9),
                    dict(kind='share', status='rejected', mono_ns=700*10**9),
                    dict(kind='share', status='stale', mono_ns=750*10**9),
                    dict(kind='share', status='accepted', mono_ns=u*10**9),
                    dict(kind='end', mono_ns=1500*10**9)]
            return summary.accepted_window(pool, (500*10**9, 0), (1000*10**9, 500*10**9))
        self.assertEqual(window(670,830), (170,500,500))
        self.assertEqual(window(680,860), (180,500,500))
        self.assertEqual(window(681,850), (181,500,500))
        self.assertEqual(window(650,819), (181,500,500))
        self.assertEqual(window(610,860), (250,500,500))

    def test_manual_authorization_and_no_blind_retry(self):
        root = Path(tempfile.mkdtemp())
        registry = patch.object(wallet.history, 'registry', return_value=root.resolve()/'checkpoints')
        registry.start()
        self.addCleanup(registry.stop)
        backup = root/'vault'
        password = secrets.token_hex(24)
        with patch.object(wallet, 'getpass', return_value=password), redirect_stdout(io.StringIO()):
            wallet.create(backup)
        with patch.object(wallet, 'getpass', return_value=password), \
             closing(wallet.open_vault(backup)) as a, closing(sdk.create_wallet()) as b:
            address, to = a.address, b.address
        source = dict(txid=fake_hash(70), vout=0, value=1000000000, address=address)
        sent = []
        def rpc(method, raw):
            self.assertEqual(method, 'sendrawtransaction')
            sent.append(light.txid(bytes.fromhex(raw)))
            return sent[-1]
        with patch.object(wallet, 'getpass', return_value=password), redirect_stdout(io.StringIO()), \
             patch.object(wallet, 'funding', return_value=source), \
             patch('builtins.input', side_effect=['cancel', 'PAY', 'PAY']):
            with self.assertRaises(ValueError):
                wallet.pay(rpc,backup,5,to,1000000,1000,root/'cancelled')
            self.assertFalse(sent)
            receipt = root/'receipt'
            wallet.pay(rpc,backup,5,to,1000000,1000,receipt)
            with self.assertRaises(FileExistsError):
                wallet.pay(rpc,backup,5,to,1000000,1000,root/'retry')
        self.assertEqual(sent, [json.loads(receipt.read_text())['txid']])
        self.assertTrue({'hex','ciphertext','password'}.isdisjoint(json.loads(receipt.read_text())))

    def test_lan_bounds_and_private_only_files(self):
        for network in ('192.168.50.0/28', '192.168.50.15/28', '0.0.0.0/24',
                        '203.0.113.1/28', '10.1.2.3/23', '172.16.1.1/31'):
            with self.assertRaises(ValueError):
                stratum.interface(network)
        self.assertEqual(str(stratum.interface('192.168.50.10/28')), '192.168.50.10/28')
        with self.assertRaises(ValueError):
            common.private_folder(Path('local'))

    def test_stratum_loopback_mock_rpc_and_journal(self):
        values = {('getblockchaininfo',):dict(chain=light.CHAIN), ('getblockhash',0):light.GENESIS,
                  ('getbestblockhash',):light.GENESIS, ('getmempoolinfo',):dict(size=0,bytes=0),
                  ('getinfo',):dict(maxblocksize=1000000000, maxminedblocksize=1000000000),
                  ('getblockheader', light.GENESIS):dict(height=0)}
        values['getblocktemplate',] = dict(height=1, previousblockhash=light.GENESIS,
            curtime=100, mintime=90, bits=f'{light.BITS:08x}',
            target=f'{light.target(light.BITS):064x}', version=4,
            coinbasevalue=0, transactions=[], sizelimit=1000000)

        def rpc(*args):
            return values[args]

        password = secrets.token_hex(16)
        payout = bytes.fromhex(sdk.lock_hex(sdk.public_address(bytes(1312).hex())))
        work = stratum.Work.build(rpc, payout)
        self.assertEqual(light.outputs(work.assemble(bytes(8), 0)[1]), [(0, payout)])
        self.assertEqual(stratum.SHARE_DIFFICULTY, 262144)
        self.assertGreaterEqual(stratum.SHARE_LIMIT, light.POW_LIMIT)
        with self.assertRaises(ValueError):
            stratum.PoolServer(rpc, payout, 'rig.1', password)
        rpc.field_gate = lambda: None  # Loopback fixture has no field supervisor.
        path = Path(tempfile.mkdtemp())/'pool.jsonl'
        with common.journal(path, 'pool', share_difficulty=stratum.SHARE_DIFFICULTY) as log:
            with stratum.serve(rpc, payout, 'rig.1', password, pqlan='127.0.0.1/30',
                               journal=log) as (host,port):
                self.assertEqual(host, '127.0.0.1')
                with Miner(port, 'rig.1') as miner:
                    self.assertEqual(miner.request('mining.configure', [['version-rolling'], {}]),
                                     {'version-rolling':False})
                    miner.login(password)
                    self.assertEqual(miner.share_limit, stratum.SHARE_LIMIT)
                    self.assertEqual(miner.job[6], f'{light.BITS:08x}')
                    args = ['rig.1', 'expired', '00000000', miner.job[7], '00000000']
                    self.assertFalse(miner.request('mining.submit', args, expect=21))
                    args[1] = miner.job[0]
                    args[3] = '00000000'
                    self.assertFalse(miner.request('mining.submit', args, expect=20))
        self.assertFalse(password in path.read_text())
        self.assertEqual([r['status'] for r in summary.events(path) if r['kind']=='share'],
                         ['stale', 'rejected'])

    def test_spend_synthetic_reward_and_verify(self):
        with closing(sdk.create_wallet()) as a, closing(sdk.create_wallet()) as b:
            lock = bytes.fromhex(sdk.lock_hex(a.address))
            cb = stratum.make_coinbase(5, lock, 1_000_000_000, b'fixture')
            coin = dict(coinbase=True, value=10, scriptPubKey={'hex':lock.hex()}, confirmations=499,
                        bestblock=fake_hash(504))
            values = {('getblockhash',5):fake_hash(5),
                      ('getblock',fake_hash(5),1):dict(tx=[light.txid(cb)]),
                      ('getblock',fake_hash(5),2):dict(tx=[dict(txid=light.txid(cb),hex=cb.hex())]),
                      ('gettxout',light.txid(cb),0,True):coin, ('getbestblockhash',):fake_hash(504)}
            def rpc(*args):
                return values[args]
            with self.assertRaises(ValueError):
                wallet.funding(rpc, 5, a.address)
            coin['confirmations'] = 500
            src = wallet.funding(rpc, 5, a.address)
            plan = sdk.payment(src, b.address, 1000000, 1000)
            signed = sdk.combine(plan, [sdk.sign_plan(a, plan)])
            tid = signed['txid']
            receipt = dict(genesis=light.GENESIS, source=src, height=5, txid=tid,
                           outputs=plan['outputs'], **sdk.quote(plan))
            values['getbestblockhash',] = fake_hash(505)
            values['getblockcount',] = 505
            values['getblockhash',505] = fake_hash(505)
            values['getblock',fake_hash(505),2] = dict(tx=[signed])
            values['gettxout',tid,0,True] = dict(coinbase=False, value=0.01, confirmations=1,
                bestblock=fake_hash(505), scriptPubKey=dict(hex=sdk.lock_hex(b.address)))
            self.assertEqual(wallet.verify(rpc, receipt, 'A', a.address)['txid'], tid)
            self.assertEqual(wallet.verify(rpc, receipt, 'B', b.address)['txid'], tid)
            with self.assertRaisesRegex(ValueError, '本机独立'):
                wallet.verify(rpc, receipt, 'B', a.address)
            with self.assertRaises(ValueError):
                wallet.verify(rpc, dict(receipt, fee=1), 'B', b.address)
            values['gettxout',tid,0,True] = None
            with self.assertRaises(ValueError):
                wallet.verify(rpc, receipt, 'B', b.address)

    def test_observer_cpu_and_forced_branch(self):
        self.assertEqual(collect.cpu_time('1-01:23:04.50'), 91384.5)
        self.assertEqual(collect.cpu_time('00:02'), 2)
        rows = []
        def rpc(method,*args):
            if method == 'getbestblockhash':
                return fake_hash(2)
            if method == 'getblockheader':
                return dict(hash=args[0], height=2 if args[0]!=fake_hash(1) else 1,
                            previousblockhash=fake_hash(0 if args[0]==fake_hash(1) else 1),
                            time=100, bits='1a0290ef', difficulty=123)
            if method == 'getchaintips':
                return [dict(hash=fake_hash(3), status='valid-fork'),
                        dict(hash=fake_hash(4), status='invalid')]
            return 1
        observer = collect.Observer(rpc, lambda kind, **row: rows.append(dict(kind=kind, **row)))
        observer.poll()
        observer.sample(0, 1.0, 256)
        observer.sample(5, 2.0, 512)
        self.assertEqual([r['hash'] for r in rows if r['kind']=='block'],
                         [fake_hash(2), fake_hash(1), fake_hash(3)])
        self.assertIsNone(rows[1]['observed_ns'])
        self.assertEqual(rows[-1]['cpu_pct'], 20)
        observer.trace(fake_hash(3), 'active', 99, 99)
        self.assertIsNone(rows[-1]['observed_ns'])
        self.assertIsNone(rows[-1]['observed_mono_ns'])

    def test_offline_reconciliation_synthetic_times_only(self):
        def row(t, kind, **meta):
            return dict(kind=kind, mono_ns=t*10**9, unix_ns=t*10**9, **meta)
        def session(role):
            start = row(0, 'start', genesis=light.GENESIS, network=light.CHAIN,
                        role=role, share_difficulty=262144)
            log = [start]
            for t in range(0, 86411, 5):
                log.append(row(t, 'pulse' if role=='pool' else 'sample',
                               cpu_pct=10, rss_kib=512, peers=1))
                if t%120 == 0:
                    n = t//120 + 1
                    if role == 'pool':
                        log.append(row(t, 'share', status='accepted', block=fake_hash(n)))
                    else:
                        log.append(row(t, 'block', height=n, hash=fake_hash(n), parent=fake_hash(n-1),
                            status='active', observed_ns=t*10**9+(25_000_000 if role=='B' else 0),
                            observed_mono_ns=t*10**9, stamp=t, difficulty=1, bits='1a0290ef'))
            if role == 'pool':
                log.append(row(86410, 'share', status='stale'))
            else:
                log.append(row(86410, 'block', height=3, parent=fake_hash(2), hash=fake_hash(900),
                               status='valid-fork', observed_ns=None, stamp=240, difficulty=1, bits='1a0290ef'))
                log.append(row(86410, 'finish', tip=fake_hash(721)))
            return log + [row(86410,'end')]
        a, b, pool = [session(role) for role in ('A','B','pool')]
        proofs = [dict(role=role, genesis=light.GENESIS, txid=fake_hash(999), reward_height=5,
                       reward=fake_hash(5), block=fake_hash(505), height=505, fee=1, amount=100,
                       payer='A', recipient='B', checked_address=role, confirmations=1) for role in ('A','B')]
        result, rows, _ = summary.summarize(a,b,pool,proofs,5,1)
        self.assertTrue(result['ready_for_review'])
        self.assertEqual(result['orphan_count'],1)
        self.assertEqual(result['shares']['stale'],1)
        self.assertEqual(rows[0]['corrected_B_minus_A_ms'],20)
        self.assertEqual(result['mean_interval_s'],120)
        self.assertEqual(result['max_submit_gap_s'],120)
        self.assertEqual(result['last_block_to_pool_stop_s'],10)
        early_side = dict(b[2],status='valid-fork',observed_ns=None,observed_mono_ns=None)
        partial = summary.summarize(a,b[:2]+[early_side]+b[2:],pool,proofs,5,1)
        self.assertIsNone(partial[1][0]['corrected_B_minus_A_ms'])
        self.assertFalse(partial[0]['ready_for_review'])
        self.assertFalse(summary.same_payment([proofs[0],dict(proofs[1],checked_address='A')], rows))
        self.assertFalse(summary.summarize(a,b,pool)[0]['ready_for_review'])
        b[-2]['tip'] = fake_hash(720)
        self.assertIsNone(summary.summarize(a,b,pool)[0]['orphan_rate'])
        with self.assertRaises(ValueError):
            summary.summarize(a,b,pool[:-1])
