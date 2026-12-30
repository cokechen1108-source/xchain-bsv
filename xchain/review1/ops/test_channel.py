"""OpenSSH configuration evaluation only. No network sockets, installed accounts or private key files."""
from pathlib import Path
import os
import resource
import subprocess
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

HERE = Path(__file__).resolve().parent
TARGET = '127.0.0.1:39772'


def effective(user, address):
    # macOS anonymous pipes are 0660. Supply an in-memory test key through a 0600
    # FIFO instead. Only the pipe's name exists on disk. Never use a host key.
    with tempfile.TemporaryDirectory() as temp:
        channel = Path(temp)/'test.fifo'
        os.mkfifo(channel, 0o600)
        with os.fdopen(os.open(channel, os.O_RDONLY | os.O_NONBLOCK), 'rb') as reader:
            with channel.open('wb') as writer:
                writer.write(ed25519.Ed25519PrivateKey.generate().private_bytes(
                    Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()))
            spec = f'user={user},addr={address},host=localhost,laddr=127.0.0.1,lport=40222'
            result = subprocess.run(['/usr/sbin/sshd', '-T', '-h', '/dev/stdin', '-f',
                                     str(HERE/'sshd_config.example'), '-C', spec],
                                    stdin=reader, capture_output=True, timeout=5, check=True)
    return result.stdout.decode().splitlines()


class Channel(unittest.TestCase):
    def test_member_source_and_forward_target(self):
        for user, address, allowed in [
                ('xc-lab-a', '192.0.2.41', True), ('xc-lab-b', '192.0.2.42', True),
                ('xc-lab-a', '192.0.2.42', False), ('xc-lab-a', '192.0.2.43', False),
                ('xc-lab-other', '192.0.2.41', False), ('xc-lab-b', '2001:db8::42', False)]:
            with self.subTest(user=user,address=address):
                rows = effective(user,address)
                self.assertIn('listenaddress 127.0.0.1:40222', rows)
                for directive in ['passwordauthentication no', 'authenticationmethods publickey',
                                  'permitrootlogin no', 'kbdinteractiveauthentication no',
                                  'maxsessions 0', 'allowstreamlocalforwarding no', 'permittunnel no']:
                    self.assertIn(directive, rows)
                self.assertEqual(f'allowusers {user}@{address}' in rows, allowed)
                target = TARGET if allowed else 'none'
                self.assertEqual([r for r in rows if r.startswith('permitopen ')], ['permitopen '+target])
                self.assertIn('allowtcpforwarding '+('local' if allowed else 'no'), rows)
                print('sshd -T -C', user, address, 'permitopen', target, flush=True)


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    unittest.main(verbosity=2)
