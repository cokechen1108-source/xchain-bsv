"""Synthetic rewards; no node or network. Run with the closed lab fixture."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from ..m2 import sdk
from ..round3.field import wallet
from ..round3.field.common import light
from . import backup


class Restore(unittest.TestCase):
    def test_rollback_and_blank_host(self):
        self.assertEqual((light.GENESIS,light.CHAIN),('1'.zfill(64),'xchain-pq-v3'))
        attempts = []
        def offline(method,raw):
            self.assertEqual(method,'sendrawtransaction')
            attempts.append(light.txid(bytes.fromhex(raw)))
            return attempts[-1]  # No node, block, relay or mempool.
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), \
                patch.object(wallet,'getpass',return_value=secrets.token_hex(24)) as prompt, \
                patch.object(backup,'registry') as registry:
            root=Path(tmp).resolve()
            registry.return_value=root/'registry'
            vault,old,latest=root/'wallet',root/'100.json',root/'101.json'
            wallet.create(vault)
            with closing(wallet.open_vault(vault)) as sender, closing(sdk.create_wallet()) as receiver:
                source=dict(address=sender.address,vout=0,value=1_000_000_000)
                to=receiver.address
            def pay(folder,number):
                return wallet.pay(offline,folder,number+5,to,1_000_000,1000,root/('receipt'+str(number)))
            with patch.object(wallet,'funding',return_value=source), patch('builtins.input',return_value='PAY'):
                for n in range(1,102):
                    source['txid']=f'{n:064x}'
                    pay(vault,n)
                    if n==100:
                        wallet.export_full(vault,old)
                wallet.export_full(vault,latest)
                self.assertEqual(len(set(attempts)),101)
                with self.assertRaisesRegex(ValueError,'早于本机'):
                    wallet.restore_full(root/'stale',old)
                self.assertFalse((root/'stale').exists())
                active=root/'restore'
                wallet.restore_full(active,latest)
                state=wallet.load(active,prompt.return_value)
                self.assertEqual([x['signed']['txid'] for x in state['records'].values()],attempts)
                count,head=backup.checkpoint(state)
                self.assertEqual(count,101)
                with patch.object(sdk,'sign_plan') as sign:
                    with self.assertRaisesRegex(FileExistsError,'拒绝重复签字'):
                        pay(active,102)
                    sign.assert_not_called()
                registry.return_value=root/'clean-host'
                fresh=root/'fresh'
                wallet.restore_full(fresh,old)
                with patch.object(sdk,'sign_plan') as sign:
                    with self.assertRaisesRegex(ValueError,'只读'):
                        pay(fresh,103)
                    sign.assert_not_called()
                # A newer signed archive still requires independent confirmation.
                updated=root/'updated'
                wallet.restore_full(updated,latest)
                with patch('builtins.input',return_value='100'), self.assertRaisesRegex(ValueError,'保持只读'):
                    wallet.confirm_latest(updated)
                with self.assertRaisesRegex(ValueError,'只读'):
                    wallet.open_vault(updated)
                with patch('builtins.input',side_effect=['101',head,'LATEST']):
                    wallet.confirm_latest(updated)
                with closing(wallet.open_vault(updated)) as owner:
                    self.assertEqual(owner.address,source['address'])
                with self.assertRaisesRegex(ValueError,'早于本机'):
                    pay(fresh,104)
                registry.return_value=root/'registry'
                source['txid']='f'*64
                with patch.object(sdk,'sign_plan',side_effect=OSError('test interruption')), \
                        self.assertRaises(OSError):
                    pay(active,105)
                with self.assertRaisesRegex(ValueError,'未完成'):
                    wallet.restore_full(root/'after-interruption',latest)
        print(json.dumps(dict(wallet='field',signed=len(attempts),snapshot=100,stale_refused=True,
              latest_restored=count,exact_transactions=True,duplicate_refused=True,
              clean_host_readonly=True,manual_confirmation_verified=True,older_copy_blocked=True,
              interrupted_reservation_blocked=True,broadcasts=0,blocks=0,mempool=0,passed=True)),flush=True)
