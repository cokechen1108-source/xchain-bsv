"""Wire-only fixtures. No signatures are valid and no transactions are broadcast."""
import unittest

from xchain.m2 import sdk
from xchain.m3.chain import classify, _transaction


def size(n):
    if n <= 252:
        return bytes([n])
    if n <= 65535:
        return b'\xfd' + n.to_bytes(2, 'little')
    return b'\xfe' + n.to_bytes(4, 'little')


def unlock(fill):
    return b'\x4d\x75\x09' + bytes(2420) + b'\x41\x4d\x21\x05\x01' + bytes([fill])*1312


def previous(index, script):
    return bytes(32) + index.to_bytes(4, 'little') + size(len(script)) + script + bytes(4)


class WireCounts(unittest.TestCase):
    def test_real_offsets_and_all_owners(self):
        signer = sdk.public_address(bytes(1312).hex())
        payee = sdk.public_address((b'\x01'*1312).hex())
        out = (123).to_bytes(8, 'little') + b'\x25' + bytes.fromhex(sdk.lock_hex(payee))
        for count in (252, 253, 254, 300):
            with self.subTest(count=count):
                prefix = bytes(4) + size(count) + b''.join(previous(i, unlock(0)) for i in range(count-1))
                suffix = size(count) + bytes(9)*(count-1) + out + bytes(4)
                raw = prefix + previous(count-1, unlock(0)) + suffix
                self.assertEqual(classify(raw), ([(count-1, signer, payee, 123)], None))
                mixed = prefix + previous(count-1, unlock(1)) + suffix
                self.assertEqual(classify(mixed), ([], None))

    def test_four_byte_count_and_script_sizes(self):
        outs = size(65536) + bytes(9)*65536
        script = b'x'*65536
        raw = bytes(4) + b'\x01' + previous(900, script) + outs + bytes(4)
        inputs, outputs = _transaction(raw)
        self.assertEqual(inputs, [(bytes(32), 900, script)])
        self.assertEqual(len(outputs), 65536)
        self.assertEqual(outputs[-1], (0, b''))

    def test_noncanonical_and_truncated(self):
        for bad in (b'\xfd\xfc\0', b'\xfe\xff\xff\0\0', b'\xff'+b'\xff'*4+bytes(4)):
            for before in (b'', b'\0', b'\x01'+bytes(36), b'\0\x01'+bytes(8)):
                with self.assertRaisesRegex(ValueError, 'noncanonical'):
                    classify(bytes(4) + before + bad)
        for bad in (b'\xfd', b'\xfe\0', b'\xff'+bytes(7), b'\xff'+b'\xff'*8,
                    b'\0\xfd\xfd\0', b'\0\x01'+bytes(8)+b'\xfd\xfd\0'):
            with self.assertRaisesRegex(ValueError, 'truncated'):
                classify(bytes(4) + bad)
        with self.assertRaisesRegex(ValueError, 'trailing'):
            classify(bytes(11))
