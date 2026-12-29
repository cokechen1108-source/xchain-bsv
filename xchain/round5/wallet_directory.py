"""Read-only rejection tests for disposable third-round wallet directories."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from ..m2 import sdk
from ..round3.field import wallet
from ..round3.field.common import light, save
from ..round4 import backup


def fingerprint(folder):
    """Include all entry names, permissions, modification times and content digests."""
    rows = []
    for entry in [folder, *sorted(folder.iterdir())]:
        meta = entry.lstat()
        digest = sha256(entry.read_bytes()).hexdigest() if entry != folder else None
        rows.append((str(entry.relative_to(folder)), meta.st_mode, meta.st_mtime_ns, digest))
    return sha256(json.dumps(rows).encode()).hexdigest()


class LegacyFolder(unittest.TestCase):
    def test_round_three_layout(self):
        if light.GENESIS != '1'.zfill(64) or light.CHAIN != 'xchain-pq-v3':
            self.skipTest('requires the isolated offline fixture')
        password = secrets.token_hex(24)
        with tempfile.TemporaryDirectory() as temp, patch.object(wallet, 'getpass', return_value=password):
            root = Path(temp).resolve()
            for traces in [(), ('reserved',), ('signed',), ('reserved', 'signed')]:
                with self.subTest(traces=traces):
                    folder = root/('old-' + '-'.join(traces))
                    folder.mkdir(mode=0o700)
                    # Same seed writer and path as e7afdba. Other files are inert test markers.
                    with closing(sdk.create_wallet()) as key:
                        save(folder/'encrypted.json', sdk.backup_wallet(key, password))
                    for suffix in traces:
                        save(folder/('a'*64 + '.' + suffix), dict(marker=True))
                    path = folder/'encrypted.json'
                    self.assertEqual(json.loads(path.read_text())['version'], 1)
                    before = fingerprint(folder)
                    with patch.object(sdk, 'restore_wallet') as restore, patch.object(sdk, 'sign_plan') as sign:
                        with self.assertRaisesRegex(ValueError, '第三轮格式的现场钱包目录') as exc:
                            wallet.open_vault(folder)
                        message = str(exc.exception)
                        for phrase in ('仅含种子','第四轮','不能打开','新目录','原样保留','不要删除',
                                       '不要修改','可签字状态'):
                            self.assertIn(phrase, message)
                        for phrase in ('可能签过字','人工核对','不能当作完整的防重复签字记录'):
                            self.assertEqual(phrase in message, bool(traces))
                        # Explicit restore of the same file must retain the backup-specific warning.
                        with self.assertRaises(ValueError) as import_error:
                            wallet.restore_full(root/'not-created', path)
                        self.assertEqual(str(import_error.exception), backup.LEGACY)
                        self.assertFalse((root/'not-created').exists())
                        restore.assert_not_called()
                        sign.assert_not_called()
                    after = fingerprint(folder)
                    self.assertEqual(before, after)
                    print(json.dumps(dict(markers=traces, directory_error=message,
                                          restore_error=str(import_error.exception),
                                          before_sha256=before, after_sha256=after,
                                          unchanged=True, signed=False), ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
