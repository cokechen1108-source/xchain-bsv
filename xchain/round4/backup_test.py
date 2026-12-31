"""Local synthetic rewards only. Real ML-DSA signatures, no network or RPC."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from . import backup
from ..round3.field import wallet
from ..round3.field.common import light, save
from ..m2 import sdk


class RewardBackup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if light.GENESIS != '1'.zfill(64) or light.CHAIN != 'xchain-pq-v4':
            raise unittest.SkipTest('requires the isolated offline fixture')
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        registry = patch.object(wallet.history, 'registry', return_value=cls.root/'checkpoints')
        registry.start()
        cls.addClassCleanup(registry.stop)
        cls.folder = cls.root/'original'
        cls.exported = cls.root/'complete.json'
        cls.password = secrets.token_hex(24)
        cls.sent = []
        with patch.object(wallet, 'getpass', return_value=cls.password), redirect_stdout(io.StringIO()):
            wallet.create(cls.folder)
            with closing(wallet.open_vault(cls.folder)) as owner, closing(sdk.create_wallet()) as other:
                cls.address, cls.to = owner.address, other.address
                save(cls.root/'legacy.json', sdk.backup_wallet(owner, cls.password))
            cls.source = dict(txid='a'*64, vout=0, value=1_000_000_000, address=cls.address)
            with patch.object(wallet, 'funding', return_value=cls.source), patch('builtins.input', return_value='PAY'):
                wallet.pay(cls.fake_rpc, cls.folder, 5, cls.to, 1_000_000, 1000, cls.root/'receipt')
            _, cls.fingerprint = wallet.export_full(cls.folder, cls.exported)

    @classmethod
    def fake_rpc(cls, method, raw):
        if method != 'sendrawtransaction':
            raise AssertionError('unexpected RPC')
        cls.sent.append(raw)
        return light.txid(bytes.fromhex(raw))

    def test_legacy_import_and_local_snapshot_rejected(self):
        target = self.root/'rejected'
        with patch.object(wallet, 'getpass', return_value=self.password):
            with self.assertRaisesRegex(ValueError, '带签字记录的最新完整备份'):
                wallet.restore_full(target, self.root/'legacy.json')
            self.assertFalse(target.exists())
            target.mkdir(mode=0o700)
            save(target/'encrypted.json', json.loads((self.root/'legacy.json').read_text()))
            with self.assertRaisesRegex(ValueError, '仅含种子'):
                wallet.open_vault(target)
            with self.assertRaisesRegex(ValueError, '内部快照'):
                wallet.restore_full(self.root/'copy', self.folder/'encrypted.json')

    def test_new_wallet_signed_once_and_backup_confidential(self):
        self.assertEqual(len(self.sent), 1)
        tx = json.loads((self.root/'receipt').read_text())
        self.assertTrue(tx['txid'] == light.txid(bytes.fromhex(self.sent[0])))
        self.assertEqual(self.exported.stat().st_mode & 0o077, 0)
        encrypted = self.exported.read_text()
        self.assertTrue(all(value not in encrypted for value in
                            (self.password, self.address, self.sent[0], tx['txid'])))

    def test_full_restore_exact_bytes_no_repeat_signature_or_prompt(self):
        restored = self.root/'restored'
        with patch.object(wallet, 'getpass', return_value=self.password), redirect_stdout(io.StringIO()):
            wallet.restore_full(restored, self.exported)
            with self.assertRaisesRegex(ValueError, '只读'):
                wallet.open_vault(restored)
            with patch('builtins.input', side_effect=['1',self.fingerprint,'LATEST']):
                wallet.confirm_latest(restored)
            with closing(wallet.open_vault(restored)) as owner:
                self.assertTrue(owner.address == self.address)
            state = wallet.load(restored, self.password)
            self.assertEqual(len(state['records']),1)
            self.assertTrue(state['records'][self.source['txid']]['signed']['hex'] == self.sent[0])
            with patch.object(sdk,'sign_plan') as sign, patch('builtins.input') as prompt, \
                 patch.object(wallet,'funding',return_value=self.source):
                with self.assertRaisesRegex(FileExistsError,'拒绝重复签字'):
                    wallet.pay(self.fake_rpc,restored,5,self.to,2_000_000,1200,self.root/'retry')
                sign.assert_not_called()
                prompt.assert_not_called()
            self.assertEqual(len(self.sent),1)
            with self.assertRaises(FileExistsError):
                wallet.restore_full(restored,self.exported)

    def test_malformed_or_wrong_password_or_network_does_not_activate(self):
        damaged = json.loads(self.exported.read_text())
        damaged['ciphertext'] = damaged['ciphertext'][:-2]
        save(self.root/'damaged.json',damaged)
        target = self.root/'bad'
        with patch.object(wallet,'getpass',return_value=self.password):
            with self.assertRaises(ValueError):
                wallet.restore_full(target,self.root/'damaged.json')
            with patch.object(sdk,'genesis','2'.zfill(64)), self.assertRaises(ValueError):
                wallet.restore_full(target,self.exported)
        with patch.object(wallet,'getpass',return_value=secrets.token_hex(24)), self.assertRaises(ValueError):
            wallet.restore_full(target,self.exported)
        self.assertFalse(target.exists())

    def test_incomplete_reservation_stops_export_and_signing(self):
        folder = self.root/'unresolved'
        with patch.object(wallet,'getpass',return_value=self.password), redirect_stdout(io.StringIO()):
            wallet.restore_full(folder,self.exported)
            save(folder/('b'*64+'.reserved'),dict(reserved=True))
            with self.assertRaisesRegex(ValueError,'停止签字与导出'):
                wallet.export_full(folder,self.root/'never.json')
            with self.assertRaisesRegex(ValueError,'停止签字与导出'):
                wallet.pay(self.fake_rpc,folder,6,self.to,1_000_000,1000,self.root/'never')
        self.assertFalse((self.root/'never.json').exists())

    def test_no_seed_only_export(self):
        state = dict(seed=json.loads((self.root/'legacy.json').read_text()),records={})
        with self.assertRaisesRegex(ValueError,'尚无签字记录'):
            backup.seal(state,self.password,'export')


if __name__ == '__main__':
    unittest.main()
