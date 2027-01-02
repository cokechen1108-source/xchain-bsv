"""Offline emergency launcher checks. Only the synthetic field identity is allowed."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from xchain.review1.ops import start, test_start
from xchain.round4 import field_tests


class EmergencyStart(unittest.TestCase):
    def setUp(self):
        case = self.case = test_start.Startup()
        self.addCleanup(case.doCleanups)
        case.setUp()  # Synthetic role, identity and clock. Disables socket creation.
        case.args.seal.write_text('0' * 96)
        binary = case.root / 'bin' / 'bitcoind'
        binary.parent.mkdir()
        binary.touch(mode=0o700)
        case.lab.age, case.lab.height = 25 * 3600, 7
        self.proof = case.mock(start.field, 'read_proof',
                               return_value=(field_tests.NOW - case.lab.age, 'a'*64))
        self.process = case.mock(start.subprocess, 'Popen')
        self.process.return_value.poll.return_value = None
        self.process.return_value.pid = 1234
        stop = case.mock(start, 'stopping').return_value
        stop.is_set.return_value = False
        stop.wait.return_value = True

        def connect(_):
            case.cookie.touch(mode=0o600)
            return case.lab.rpc
        self.rpc = case.mock(start, 'local_node', side_effect=connect)

    def command(self, *extra):
        result = []
        with patch.object(start, 'supervise', side_effect=lambda args: result.extend(start.node_command(args))), \
                redirect_stdout(StringIO()):
            start.main([*self.case.node_cli, *extra])
        return result

    def test_manual_override_only_and_no_persistence(self):
        standard = self.command()
        self.assertFalse(any(arg.startswith('-maxtipage') for arg in standard))
        for text in ('1', '86400', '00345600', '0'*4500+'1', str(2**63-1)):
            with self.subTest(seconds=text.lstrip('0')):
                cmd = self.command('--maxtipage', text)
                self.assertEqual(cmd, standard + ['-maxtipage=' + text.lstrip('0')])
        self.assertEqual(self.command(), standard)
        self.process.assert_not_called()

    def test_bad_values_and_duplicates_are_rejected_before_start(self):
        invalid = ('', '0', '000', '-1', '+5', '3.5', ' 100', '123 ', '12\n',
                   '20s', '８', '1_000', '1e5', str(2**63), '9'*4500)
        for text in invalid:
            with self.subTest(seconds=text[:20]), self.assertRaisesRegex(ValueError, '--maxtipage'):
                start.main([*self.case.node_cli, '--maxtipage=' + text])
        for last in ('172800', '259200'):
            with self.assertRaisesRegex(ValueError, '只能指定一次'):
                start.main([*self.case.node_cli, '--maxtipage=172800', '--maxtipage', last])
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            start.main([*self.case.node_cli, '--maxtipage'])
        self.process.assert_not_called()
        self.rpc.assert_not_called()

    def test_only_a_can_override_b_stays_connected(self):
        case = self.case
        peer = test_start.LAN.split('/')[0]
        lan = test_start.PEER + '/28'
        case.mock(start.clock, 'confirm_closed')
        for option, value in (('--role', 'B'), ('--pqlan', lan), ('--peer', peer)):
            case.node_cli[case.node_cli.index(option)+1] = value
        case.args.record.write_text(json.dumps(dict(case.record, role='B', pqlan=lan, peer=peer)))
        with self.assertRaisesRegex(ValueError, '仅允许 A'):
            start.main([*case.node_cli, '--maxtipage', '172800'])
        cmd = self.command()
        self.assertIn(f'-connect={peer}:{start.P2P}', cmd)
        self.assertFalse(any(arg.startswith('-maxtipage') for arg in cmd))
        self.process.assert_not_called()

    def test_no_override_on_join_or_inspection(self):
        with self.assertRaisesRegex(ValueError, 'join-existing'):
            start.main([*self.case.node_cli, '--join-existing', '--maxtipage=172800'])
        check = self.case.node_cli.copy()
        check[0] = 'check'
        i = check.index('--seal')
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            start.main(check[:i] + check[i+2:] + ['--maxtipage=172800'])
        self.process.assert_not_called()

    def test_recovery_issues_normal_verified_receipt(self):
        case = self.case
        with redirect_stdout(StringIO()):
            start.main([*case.node_cli, '--maxtipage=172800'])
        self.process.assert_called_once()
        cmd = self.process.call_args.args[0]
        self.assertEqual(cmd.count('-maxtipage=172800'), 1)
        self.assertIn('-pqpeer=' + test_start.PEER, cmd)
        self.assertIn('-pqexpected=' + field_tests.IDENTITY, cmd)
        receipt = json.loads((case.root/'node.ready').read_text())
        self.assertEqual(receipt['session']['role'], 'A')
        self.assertEqual(receipt['device']['mac'], case.devices[0]['mac'])
        self.assertEqual(receipt['clock']['attempt'], case.record['attempt'])
        self.process.return_value.terminate.assert_called_once()

    def test_preflight_still_requires_clock_device_and_identity(self):
        case = self.case
        cli = [*case.node_cli, '--maxtipage=172800']
        with redirect_stdout(StringIO()):
            with patch.object(start.clock.time, 'time_ns', return_value=test_start.NOW+start.clock.EXPIRY), \
                    self.assertRaisesRegex(ValueError, '30 分钟'):
                start.main(cli)
            with patch.object(start.field, 'read_proof', side_effect=ValueError('创世不符')), \
                    self.assertRaisesRegex(ValueError, '创世不符'):
                start.main(cli)
            case.neighbor.return_value = '02:00:00:00:00:21'
            with self.assertRaisesRegex(ValueError, '硬件地址不符'):
                start.main(cli)
        self.process.assert_not_called()
        self.rpc.assert_not_called()

    def test_no_first_block_exception(self):
        self.case.lab.height = 0
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, '24 小时'):
            start.main([*self.case.node_cli, '--maxtipage=172800'])
        self.assertFalse((self.case.root/'node.ready').exists())
        self.process.return_value.terminate.assert_called_once()


if __name__ == '__main__':
    unittest.main()
