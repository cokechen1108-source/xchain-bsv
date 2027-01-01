"""Black-box isolated startup checks against the actual daemon, not a parser copy."""
import subprocess
import unittest

from .fixture import command, environment, lab, log, node, setup


class StartupOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary, cls.root = setup('options-')

    def reject(self, flags, expected):
        data = self.root/('reject-'+str(len(list(self.root.iterdir()))))
        data.mkdir(mode=0o700)
        result = subprocess.run(command(self.binary, data, lab.ports(1)[0])+flags, cwd=data,
                                env=environment(data), stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn('PQ startup rejected: '+expected, result.stderr)
        self.assertFalse((data/lab.CHAIN).exists())

    def test_invalid(self):
        flags = ['-maxtipage'] + ['-maxtipage='+s for s in (
            '', '0', '000', '-1', '+1', 'abc', '25h', '1.5', '1e6', ' 1', '1 ', '1\n',
            '1=2', '１２', '9223372036854775808', '9'*100)]
        for flag in flags:
            with self.subTest(flag=flag):
                self.reject([flag], 'Invalid -maxtipage')
        log('invalid', count=len(flags))

    def test_duplicate(self):
        for second in (86400, 172800):
            self.reject(['-maxtipage=86400', '-maxtipage='+str(second)], 'Duplicate -xchainpq argument')

    def test_other_flags_stay_blocked(self):
        for flag in ('-standalone=1', '-mocktime=1', '-nomaxtipage=1', '--maxtipage=1'):
            self.reject(['-maxtipage=172800', flag], 'Unsupported -xchainpq argument')

    def test_valid_and_warning(self):
        for i, age in enumerate((None, 86400, '00086400', 1, 172800, 2**63-1)):
            with self.subTest(age=age), node(self.binary, self.root/str(i), 'valid', age=age) as rpc:
                self.assertEqual(rpc('getconnectioncount'), 0)
                self.assertEqual(rpc('getblockcount'), 0)
                self.assertEqual(rpc('getblocktemplate', reject=True)['code'], -9)


if __name__ == '__main__':
    unittest.main(verbosity=2)
