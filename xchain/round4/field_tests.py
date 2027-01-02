"""Offline field tests: mock RPC and clock only, no valid genesis or mining."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import field
from ..round3.field import pool

NOW = 1798502400
IDENTITY = '1'.zfill(64)
OTHER = '2'.zfill(64)


class FieldChecks(unittest.TestCase):
    def setUp(self):
        self.assertEqual(field.light.GENESIS, IDENTITY, '仅限测试进程的合成身份')
        self.assertEqual(field.light.CHAIN, 'xchain-pq-v4')
        waiting = patch.object(field, 'completed')  # Timed separately in ops.test_start.
        waiting.start()
        self.addCleanup(waiting.stop)
        clock = patch.object(field.time,'time',return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        offline = patch('socket.socket',side_effect=AssertionError('offline only'))
        offline.start()
        self.addCleanup(offline.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.args = SimpleNamespace(identity_a=self.root/'A.json',identity_b=self.root/'B.json')
        self.age, self.height = 30, 0
        self.tip = IDENTITY
        self.template_queries = 0

    def rpc(self, method, *args):
        if method == 'getblockhash' and args == (0,):
            return self.tip
        if method == 'getblockheader' and args == (self.tip,):
            return dict(hash=self.tip, height=0, bits='1a0290ef',time=NOW-self.age)
        if method == 'getblockcount':
            return self.height
        if method == 'getconnectioncount':
            return 1
        if method == 'getblocktemplate':
            self.template_queries += 1
            return dict(height=self.height+1)
        raise AssertionError(method)

    def pair(self):
        # No proof is created or accepted. Only the timestamp and a file checksum
        # are substituted at the file-reading boundary in this offline fixture.
        with patch.object(field,'read_proof',return_value=(NOW-self.age,'a'*64)), \
             redirect_stdout(StringIO()):
            a = field.snapshot(self.rpc, None, 'A', self.args.identity_a)
            b = field.snapshot(self.rpc, None, 'B', self.args.identity_b)
            final = field.identity.final_digest(a,b,'a'*64,IDENTITY)
            self.args.expected_pair = (final,final)  # Test-only operators.

    def test_time_window_actual_messages(self):
        for age,height,reason in [(-1,0,'超前 1 秒'),(0,0,None),(300,0,None),
                                  (86399,0,None),(86400,0,'满 24 小时'),
                                  (86401,0,'满 24 小时'),(86401,1,None),(172800,720,None)]:
            with self.subTest(age=age,height=height):
                self.age, self.height = age, height
                if reason:
                    before = self.template_queries
                    with self.assertRaisesRegex(ValueError,reason) as error:
                        pool.check_start(self.rpc,self.args)
                    self.assertEqual(before,self.template_queries)
                    outcome = str(error.exception)
                else:
                    self.args = SimpleNamespace(identity_a=self.root/f'A{age}.json',
                                                identity_b=self.root/f'B{age}.json')
                    self.pair()
                    with redirect_stdout(StringIO()):
                        self.assertEqual(pool.check_start(self.rpc,self.args),NOW-age)
                    outcome = '通过模拟模板检查'
                print(json.dumps(dict(mock=True,age_s=age,height=height,result=outcome),
                                 ensure_ascii=False),flush=True)

    def test_preflight_fresh_and_restart(self):
        with patch.object(field,'read_proof',return_value=(NOW-86400,'f'*64)):
            with self.assertRaisesRegex(ValueError,'满 24 小时'):
                field.preflight(self.root,None)
            (self.root/field.light.CHAIN).mkdir()
            with redirect_stdout(StringIO()) as log:
                field.preflight(self.root,None)
            self.assertIn('核对高度',log.getvalue())
            self.age = 86400
            with self.assertRaisesRegex(ValueError,'满 24 小时'):
                field.live_identity(self.rpc)
            self.height = 1
            self.assertEqual(field.live_identity(self.rpc)['height'],1)
        with patch.object(field,'read_proof',return_value=(NOW+1,'f'*64)):
            with self.assertRaisesRegex(ValueError,'超前'):
                field.preflight(self.root,None)

    def test_automatic_local_and_peer_identity_check(self):
        self.pair()
        pool.check_start(self.rpc,self.args)
        self.assertEqual(self.template_queries,1)
        self.tip = OTHER
        with self.assertRaisesRegex(ValueError,OTHER+'.*'+IDENTITY):
            pool.check_start(self.rpc,self.args)
        self.tip = IDENTITY
        path = self.args.identity_b
        row = json.loads(path.read_text())
        row.pop('record_sha256')
        for change,reason in [({'genesis':OTHER},'指纹不一致'),({'seal_sha256':'b'*64},'证明文件指纹不同'),
                              ({'role':'A'},'格式或网络'),({'observed':NOW-1800},'满 30 分钟'),
                              ({'observed':NOW+1},'在未来'),({'stamp':NOW},'时间不一致')]:
            with self.subTest(change=change):
                # Keep an internally consistent envelope to exercise the prior checks.
                envelope = field.identity.attach(dict(row,**change))
                path.write_bytes(field.identity.compact(envelope)+b'\n')
                with self.assertRaisesRegex(ValueError,reason) as error:
                    pool.check_start(self.rpc,self.args)
                if 'genesis' in change:
                    self.assertIn(IDENTITY,str(error.exception))
                    self.assertIn(OTHER,str(error.exception))
                    print('合成记录拒绝结果',str(error.exception),flush=True)
        self.assertEqual(self.template_queries,1)

    def test_first_block_arrives_before_deadline_across_snapshot(self):
        self.age = 86399
        self.pair()
        self.height = 1
        with patch.object(field.time,'time',return_value=NOW+5), redirect_stdout(StringIO()):
            self.assertEqual(pool.check_start(self.rpc,self.args),NOW-86399)

    def test_missing_snapshot_and_unready_template(self):
        with self.assertRaisesRegex(ValueError,'记录缺失'):
            pool.check_start(self.rpc,self.args)
        self.pair()
        def unready(method,*args):
            if method == 'getblocktemplate':
                raise ValueError('RPC not ready')
            return self.rpc(method,*args)
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError,'等待时钟自然追上'):
            pool.check_start(unready,self.args)


if __name__ == '__main__':
    unittest.main()
