"""Offline tests. No mined field genesis or actual peer, and no user credentials."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.ops import start, test_start
from xchain.round3.field import common, wallet
from xchain.round4 import backup, field, field_tests
from xchain.round6 import backup as history


class Join(unittest.TestCase):
    def setUp(self):
        case = self.base = test_start.Startup()
        self.addCleanup(case.doCleanups)
        case.setUp()  # Blocks socket creation, uses only the isolated clock fixture.
        self.data = case.root/'empty'
        self.data.mkdir(mode=0o700)
        self.cli = case.node_cli.copy()
        self.cli[self.cli.index('--data')+1] = str(self.data)
        self.proc = case.mock(start.subprocess, 'Popen')
        self.proc.return_value.poll.return_value = None
        self.proc.return_value.pid = 1234
        binary = case.root/'bin'/'bitcoind'
        binary.parent.mkdir()
        binary.touch(mode=0o700)
        case.args.seal.write_text('0'*96)
        case.lab.age = 86400
        self.proof = (field_tests.NOW-case.lab.age, 'a'*64)

    def test_cli_preflight_for_empty_directory(self):
        args = ['field', 'preflight', '--data', str(self.data), '--seal', str(self.base.args.seal)]
        with patch.object(field, 'read_proof', return_value=self.proof):
            with patch.object(sys,'argv',args), self.assertRaisesRegex(ValueError,'24 小时'):
                field.main()
            with patch.object(sys,'argv',args+['--join-existing']):
                field.main()
        self.assertFalse(list(self.data.iterdir()))

    def test_existing_chain_sync_without_pool(self):
        case = self.base
        seen = []
        def rpc(method, *params):
            self.assertFalse((case.root/'node.ready').exists())
            if method == 'getblockchaininfo':
                seen.append(case.lab.height)
                return dict(chain=sdk.network, blocks=case.lab.height, headers=8, bestblockhash='6'*64)
            if method == 'getbestblockhash':
                return '6'*64
            return case.lab.rpc(method, *params)
        def connect(_):
            network = self.data/sdk.network
            network.mkdir(mode=0o700)
            (network/'.cookie').touch(mode=0o600)
            return rpc
        case.mock(start, 'local_node', side_effect=connect)
        stop = case.mock(start, 'stopping').return_value
        stop.is_set.return_value = False
        def advance(seconds):
            self.assertEqual(seconds,5)
            case.lab.height += 4
            self.assertLessEqual(case.lab.height,8)
        stop.wait.side_effect = advance
        with patch.object(field, 'read_proof', return_value=self.proof):
            with self.assertRaisesRegex(ValueError, '24 小时'):
                start.main(self.cli)
            self.proc.assert_not_called()
            start.main([*self.cli, '--join-existing'])
        self.proc.assert_called_once()
        self.proc.return_value.terminate.assert_called_once()
        self.assertEqual(seen,[0,4,8])
        self.assertEqual(case.lab.template_queries,0)
        self.assertNotIn('--join-existing', self.proc.call_args.args[0])
        self.assertFalse((case.root/'node.ready').exists())

    def test_mismatched_or_unverified_proof_in_both_modes(self):
        for extra in ([], ['--join-existing']):
            with self.assertRaises(ValueError):
                start.main(self.cli+extra)
            with patch.object(test_start.genesis, 'verify', return_value=field_tests.OTHER):
                with self.assertRaisesRegex(ValueError, '创世指纹不一致'):
                    start.main(self.cli+extra)
        self.proc.assert_not_called()
        self.base.lab.tip = field_tests.OTHER
        for sync_only in (True,False):
            with self.assertRaisesRegex(ValueError,'创世指纹'):
                field.live_identity(self.base.lab.rpc,sync_only=sync_only)

    def test_sync_cannot_waive_future_time_or_pool_deadline(self):
        with patch.object(field, 'read_proof', return_value=(field_tests.NOW+1, 'a'*64)):
            with self.assertRaisesRegex(ValueError,'未来'):
                start.main([*self.cli, '--join-existing'])
        self.proc.assert_not_called()
        self.assertEqual(field.live_identity(self.base.lab.rpc, sync_only=True)['height'], 0)
        with self.assertRaisesRegex(ValueError,'24 小时'):
            field.live_identity(self.base.lab.rpc)


class InitialBackup(unittest.TestCase):
    def test_zero_to_first_signature(self):
        self.assertEqual(sdk.genesis,field_tests.IDENTITY)
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as stream, \
                patch.object(wallet,'getpass',return_value=secrets.token_hex(20)) as password, \
                patch.object(history,'registry') as reg, patch('socket.socket',side_effect=AssertionError):
            base=Path(tmp).resolve()
            reg.return_value=base/'registry'
            original, copy = base/'created', base/'copy'
            path=base/'initial'
            wallet.create(original)
            wallet.export_full(original,path)
            state=backup.read(path,password.return_value,'export')
            self.assertEqual(state['records'],{})
            self.assertEqual(json.loads(path.read_text())['version'],4)
            count,head=history.receipt(state)
            self.assertEqual(count,0)
            self.assertIn(head, stream.getvalue())
            with closing(wallet.open_vault(original)) as owner:
                address=owner.address
            wallet.restore_full(copy,path)
            with self.assertRaisesRegex(ValueError,'只读'):
                wallet.open_vault(copy)
            with closing(wallet.open_vault(original)) as valid:
                self.assertEqual(valid.address,address)
            reg.return_value=base/'other-host'
            copy=base/'new-copy'
            stream.truncate(0)
            stream.seek(0)
            wallet.restore_full(copy,path)
            self.assertIn(address,stream.getvalue())
            with self.assertRaisesRegex(ValueError,'只读'), patch.object(wallet,'funding') as fn:
                wallet.pay(None,copy,1,address,1000,1000,base/'never')
            fn.assert_not_called()
            for answers in (['wrong'], [address,'1'], [address,'0','wrong']):
                with patch('builtins.input',side_effect=answers), self.assertRaises(ValueError):
                    wallet.confirm_latest(copy)
                with self.assertRaisesRegex(ValueError,'只读'):
                    wallet.open_vault(copy)
            with patch('builtins.input',side_effect=[address,'0',head,'LATEST']):
                wallet.confirm_latest(copy)
            with closing(wallet.open_vault(copy)) as restored:
                self.assertEqual(restored.address,address)
            source=dict(address=address,txid='3'*64,vout=0,value=10000000)
            def offline(method, raw):
                self.assertEqual(method,'sendrawtransaction')
                return common.light.txid(bytes.fromhex(raw))
            with closing(sdk.create_wallet()) as other, patch.object(wallet,'funding',return_value=source), \
                    patch('builtins.input',return_value='PAY'):
                wallet.pay(offline,copy,1,other.address,100000,1000,base/'payment')
            with self.assertRaisesRegex(ValueError,'早于本机'):
                wallet.restore_full(base/'older',path)
            self.assertFalse((base/'older').exists())
            self.assertEqual(len(wallet.load(copy,password.return_value)['records']),1)
            common.save(base/'legacy',state['seed'])
            with self.assertRaisesRegex(ValueError,'仅含种子'):
                wallet.restore_full(base/'legacy-copy',base/'legacy')
            common.save(base/'edited',dict(json.loads(path.read_text()),version=3))
            with self.assertRaises(ValueError):
                wallet.restore_full(base/'tampered',base/'edited')
            for field_name, value in [('network','other'), ('genesis',field_tests.OTHER)]:
                with patch.object(sdk,field_name,value), self.assertRaises(ValueError):
                    backup.read(path,password.return_value,'export')
        print(json.dumps(dict(verifiedEmpty=True,addressMatch=True,sameHostReadonly=True,
              newProfileReadonly=True,wrongReceiptRejected=True,wrongAddressRejected=True,
              signedAfterConfirmation=1,zeroRollbackRejected=True,legacyRefused=True,
              mismatchedDomainRejected=True,synthetic=True,broadcasts=0)),flush=True)
