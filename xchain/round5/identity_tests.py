"""Synthetic field snapshots. No sockets, miners, real proofs or credentials."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ..round3.field import pool
from ..round4 import field, field_tests as fixture
from . import identity


class IdentityChecks(unittest.TestCase):
    def setUp(self):
        self.lab = fixture.FieldChecks()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.lab.pair()
        self.args = self.lab.args
        self.a, self.b = self.args.identity_a, self.args.identity_b
        self.original = self.b.read_bytes()
        self.final = self.args.expected_pair[0]

    def reject(self, reason):
        with self.assertRaisesRegex(ValueError,reason) as error:
            pool.check_start(self.lab.rpc,self.args)
        self.assertEqual(self.lab.template_queries,0)
        print('模拟拒绝',error.exception,flush=True)

    def update(self, path, refresh, **changes):
        row = json.loads(path.read_bytes())
        row.update(changes)
        if refresh:
            row.pop('record_sha256')
            row = identity.attach(row)
        path.write_bytes(identity.compact(row)+b'\n')

    def test_operator_calculation_and_compare(self):
        # Independent encoding, fixed order and LF rules from the field manual.
        hashes = []
        for role,path in [('A',self.a),('B',self.b)]:
            row = (f'{{"role":"{role}","network":"xchain-pq-v4","genesis":"{fixture.IDENTITY}",'
                   f'"stamp":{fixture.NOW-30},"height":0,"seal_sha256":"{"a"*64}",'
                   f'"observed":{fixture.NOW}}}')
            digest = sha256(row.encode('ascii')).hexdigest()
            hashes.append(digest)
            self.assertEqual(path.read_text(),row[:-1]+',"record_sha256":"'+digest+'"}\n')
        inputs = [*hashes,'a'*64,fixture.IDENTITY]
        final = sha256(('xchain-pq-v4/identity-pair/v1\n'+'\n'.join(inputs)+'\n').encode('ascii')).hexdigest()
        self.assertEqual(self.final,final)
        self.assertNotEqual(final,identity.final_digest(*reversed(hashes),*inputs[2:]))
        self.assertNotEqual(final,identity.final_digest(*hashes,inputs[2],fixture.OTHER))
        self.assertNotEqual(final,identity.final_digest(*hashes,'b'*64,fixture.IDENTITY))
        args = ['field','compare','--data',str(self.lab.root),
                '--identity-a',str(self.a),'--identity-b',str(self.b)]
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        with patch.object(sys.stdin,'isatty',return_value=True), \
             patch('builtins.input',side_effect=inputs), redirect_stdout(StringIO()) as log:
            identity.main()
            self.assertIn(final,log.getvalue())
            with patch.object(sys,'argv',args), patch.object(field,'local_node',return_value=self.lab.rpc), \
                 patch.object(identity,'getpass',side_effect=[final,final]) as manual:
                field.main()
                self.assertEqual(manual.call_count,2)
            self.assertIn('两人最终指纹核对通过 '+final,log.getvalue())
        print('模拟一致',log.getvalue().strip(),flush=True)

    def test_stale_attached_hash(self):
        for change in [dict(stamp=fixture.NOW),dict(height=1),dict(seal_sha256='b'*64)]:
            with self.subTest(change=change):
                self.b.write_bytes(self.original)
                self.update(self.b,False,**change)
                self.reject('B 机记录指纹不一致，附带 .*重算 ')

    def test_rewritten_record_and_hash(self):
        self.update(self.b,True,height=1)
        self.reject('最终指纹不一致，两人记录 .*本机重算 ')
        self.b.write_bytes(self.original)
        for path in (self.a,self.b):
            self.update(path,True,seal_sha256='b'*64)
        self.reject('最终指纹不一致，两人记录 .*本机重算 ')

    def test_missing_or_disagreeing_operators(self):
        for pair in (None,(),(self.final,),('',self.final),(self.final,''),
                     ('F'*64,self.final),(self.final,'1'*63)):
            self.args.expected_pair = pair
            self.reject('缺少|格式错误')
        self.args.expected_pair = (self.final,fixture.OTHER)
        self.reject('两人最终指纹不同，甲 .*乙 ')
        with patch.object(sys.stdin,'isatty',return_value=False), self.assertRaisesRegex(ValueError,'终端'):
            identity.prompt_pair()
        with patch.object(sys.stdin,'isatty',return_value=True):
            for entries in [[''],[self.final,''],[self.final,EOFError]]:
                with patch.object(identity,'getpass',side_effect=entries), self.assertRaises(ValueError):
                    identity.prompt_pair()

    def test_reject_noncanonical_or_legacy_encoding(self):
        row = json.loads(self.original)
        legacy = dict(row)
        legacy.pop('record_sha256')
        for raw in [identity.compact(legacy)+b'\n',self.original.rstrip(),self.original+b'\n',
                    self.original.replace(b'{',b'{"role":"B",',1),
                    identity.compact(dict(reversed(row.items())))+b'\n',b'\xff',b'x'*2049]:
            with self.subTest(raw=raw[:16]):
                self.b.write_bytes(raw)
                with self.assertRaises(ValueError):
                    field.read_snapshot(self.b,'B')

    def test_pool_rechecks_paper_digest_after_password(self):
        from ..m2 import sdk
        def change_during_input(_):
            self.update(self.b,True,height=1)
            return 'x'*16
        args = ['pool','--field','--data',str(self.lab.root),'--address','mock','--worker','mock',
                '--pqlan','mock','--record','mock','--peer','mock','--log',str(self.lab.root/'mock.log'),
                '--identity-a',str(self.a),'--identity-b',str(self.b)]
        interface = Mock(return_value=SimpleNamespace(ip=SimpleNamespace(is_loopback=False)))
        serve = Mock()
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        with patch.object(sys,'argv',args), patch.object(sys.stdin,'isatty',return_value=True), \
             patch.object(pool,'pool_gate'), \
             patch.object(pool,'local_node',return_value=self.lab.rpc), \
             patch.object(sdk,'lock_hex',return_value='00'*37), \
             patch.object(identity,'getpass',side_effect=self.args.expected_pair) as manual, \
             patch.object(pool.getpass,'getpass',side_effect=change_during_input) as worker, \
             self.assertRaisesRegex(ValueError,'最终指纹不一致') as error:
            pool.launch(serve,interface,1)
        self.assertEqual(manual.call_count,2)
        worker.assert_called_once()
        self.assertEqual(self.lab.template_queries,1)
        serve.assert_not_called()
        print('口令后重新比对，未监听',error.exception,flush=True)


if __name__ == '__main__':
    unittest.main()
