"""Synthetic field identities and fake neighbors only. Socket creation is disabled."""
import io
import json
import os
import unittest
from contextlib import contextmanager, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from ...review1.ops import start, test_start
from ...review3.ops.test_field import Join
from ...review6.test_routes import FieldWaits
from ...round3.field import common, pool
from ...round4 import field, field_tests
from ...round5 import clock
from . import devices


class Operator(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = FieldWaits()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.case = case = fixture.setup
        self.root, self.args = case.root, case.args
        self.events, self.calls = [], []
        self.authority = start.pool_gate(self.args)

        def rpc(method, *args):
            self.calls.append(method)
            return fixture.answer(method, *args)

        self.rpc = pool.guarded_mining_rpc(
            rpc, field_tests.NOW-30,
            gate=lambda: start.pool_gate(self.args, initial=False, expected=self.authority),
            journal=lambda kind, **row: self.events.append((kind, row)))
        self.rpc('getblocktemplate')
        self.rpc('getblocktemplate', {'mode': 'proposal'})
        self.calls.clear()

    def blocked(self):
        for operation in (self.rpc.field_gate, lambda: self.rpc('getblocktemplate'),
                          lambda: self.rpc('getblocktemplate', {'mode': 'proposal'})):
            with self.assertRaises(ValueError):
                operation()
        with self.assertRaises(ValueError) as failure:
            self.rpc('submitblock', 'discard-this-detail')
        self.assertEqual(failure.exception.pool_step, 'post_proposal_gate')
        self.assertNotIn('submitblock', self.calls)
        self.assertNotIn('getblocktemplate', self.calls)
        self.assertEqual(self.events[-1][0], 'safety_stop')
        self.assertNotIn('discard-this-detail', str(self.events))

    def test_normal(self):
        self.rpc.field_gate()
        self.rpc('submitblock', 'test')
        self.assertEqual(self.calls.count('submitblock'), 1)
        self.assertFalse(self.events)

    def test_no_receipt(self):
        (self.root/'node.ready').rename(self.root/'archive')
        self.blocked()

    def test_unsupervised_daemon(self):
        self.case.pid.close()  # Matching stale files alone are insufficient.
        with patch.object(pool, 'local_node') as connect, self.assertRaises(ValueError):
            start.main(self.case.pool_cli)
        connect.assert_not_called()
        self.blocked()

    def test_previous_receipt(self):
        self.case.cookie.rename(self.case.net/'old')
        self.case.cookie.touch(mode=0o600)
        self.blocked()

    def test_same_pid_reused(self):
        self.case.process.side_effect = lambda pid, path: dict(pid=pid, supervisor=os.getpid(), birth='other')
        self.blocked()

    def test_supervisor_changed(self):
        self.case.process.side_effect = lambda pid, path: dict(pid=pid, supervisor=1, birth='mock')
        self.blocked()

    def test_clock_expired(self):
        clock.time.time_ns.return_value += clock.EXPIRY
        self.blocked()
        self.assertEqual(self.events[-1][1]['reason'], '对时过期')

    def test_clock_skew(self):
        latest = self.root/'new.json'
        common.save(latest, dict(self.case.record, attempt=clock.attempt(latest, 'measure'),
                                b_ns=test_start.NOW+3*clock.NS))
        self.blocked()
        self.assertEqual(self.events[-1][1]['reason'], '对时超差')

    def test_refresh_gap_then_valid_measurement(self):
        latest = self.root/'new.json'
        sequence = clock.attempt(latest, 'measure')
        self.blocked()
        now = test_start.NOW + clock.EXPIRY
        clock.time.time_ns.return_value = now
        record = dict(self.case.record, attempt=sequence)
        record.update(clock.evaluate(now-2, now, now-1, 2, 1))
        common.save(latest, record)
        self.rpc.field_gate()
        self.rpc('submitblock', 'test')
        self.assertEqual(self.calls.count('submitblock'), 1)

    def test_first_window_closed(self):
        self.case.lab.height = 0
        field.time.time.return_value += 86401
        self.blocked()
        self.assertEqual(self.events[-1][1]['reason'], '首块超过 24 小时')

    def test_device_swapped(self):
        self.case.neighbor.return_value = '02:00:00:00:00:12'
        self.blocked()
        self.assertIn('设备', self.events[-1][1]['reason'])

    def test_swapped_after_build_before_notify(self):
        worker = start.stratum.Session.__new__(start.stratum.Session)
        worker.authorized, worker.job = True, None
        worker.server = SimpleNamespace(rpc=self.rpc, payout=None, ttl=30)

        def build(*args):
            self.case.neighbor.return_value = '02:00:00:00:00:12'
            return object()
        with patch.object(worker, 'send') as send, patch.object(start.stratum.Work, 'build', build):
            with self.assertRaisesRegex(ValueError, '硬件地址'):
                worker.update()
        send.assert_not_called()
        self.assertNotIn('submitblock', self.calls)

    def test_live_pool_stops_on_device_change(self):
        closed = []

        @contextmanager
        def listen(rpc, *args, **kwargs):
            rpc.field_gate()
            self.case.neighbor.return_value = '02:00:00:00:00:12'
            try:
                yield ('simulated', 3333)
            finally:
                closed.append(True)
        self.case.mock(pool, 'local_node', return_value=self.fixture.answer)
        pool.stopping.return_value.wait.side_effect = [False, True]
        with patch.object(start.stratum, 'serve', listen), self.assertRaisesRegex(ValueError, '硬件地址'):
            start.main(self.case.pool_cli)
        self.assertEqual(closed, [True])
        last = json.loads(self.args.log.read_text().splitlines()[-1])
        self.assertEqual(last['kind'], 'safety_stop')
        self.assertIn('设备', last['reason'])

    def test_device_table(self):
        original = self.root/'devices.json'
        row, = self.case.devices
        self.assertEqual(devices.verify(self.args)['ip'], test_start.PEER)
        for rows in ([], [row, row], [dict(row, ip='192.168.50.12')], [dict(row, mac='')]):
            original.write_text(json.dumps(rows))
            self.case.neighbor.reset_mock()
            with self.assertRaises(ValueError):
                devices.verify(self.args)
            self.case.neighbor.assert_not_called()
        original.write_text(json.dumps([row]))
        self.case.neighbor.return_value = None
        with self.assertRaisesRegex(ValueError, '无法核对'):
            devices.verify(self.args)
        self.case.neighbor.assert_called_once_with(test_start.PEER)
        original.rename(self.root/'old')
        with self.assertRaisesRegex(ValueError, '无法核对'):
            devices.verify(self.args)

    def test_read_only_audit(self):
        cli = ['check', '--role', 'A', '--log', str(self.root),
               *self.case.pool_cli[self.case.pool_cli.index('--data'):]]
        self.case.mock(start, 'local_node', return_value=self.case.lab.rpc)
        start.main(cli)
        for path in [self.root/'bin'/'bitcoind', self.args.data, self.case.net,
                     self.root/'node.pid', self.root/'node.ready', self.args.record, self.case.cookie]:
            path.chmod(path.stat().st_mode | 0o040)
            with self.assertRaises(ValueError):
                start.main(cli)
            self.assertTrue(path.stat().st_mode & 0o040)
            path.chmod(path.stat().st_mode & ~0o040)


class Joining(unittest.TestCase):
    def setUp(self):
        existing = self.old = Join()
        self.addCleanup(existing.doCleanups)
        existing.setUp()
        case = self.case = existing.base
        case.lab.age = 86401
        self.data = existing.data
        self.cli = existing.cli
        case.mock(field, 'read_proof', return_value=(field_tests.NOW-case.lab.age, 'a'*64))
        self.node = existing.proc.return_value
        self.stop = case.mock(start, 'stopping').return_value
        self.stop.is_set.return_value = False
        self.network = self.data/common.light.CHAIN

        def rpc(method, *params):
            if method == 'getblockchaininfo':
                return dict(chain=common.light.CHAIN, blocks=case.lab.height,
                            headers=6, bestblockhash='6'*64)
            if method == 'getbestblockhash':
                return '6'*64
            return case.lab.rpc(method, *params)

        def connect(_):
            self.network.mkdir(mode=0o700, exist_ok=True)
            (self.network/'.cookie').touch(mode=0o600)
            return rpc
        case.mock(start, 'local_node', side_effect=connect)
        case.args.data = self.data

    def sync(self):
        try:
            start.main(self.cli + ['--join-existing'])
        finally:
            self.assertFalse((self.case.root/'node.ready').exists())
            self.assertEqual(self.case.lab.template_queries, 0)

    def test_empty_only(self):
        (self.data/'old').touch()
        with self.assertRaisesRegex(ValueError, '空白'):
            self.sync()
        self.old.proc.assert_not_called()

    def test_wrong_genesis(self):
        self.case.lab.tip = field_tests.OTHER
        with self.assertRaisesRegex(ValueError, '创世指纹'):
            self.sync()
        self.node.terminate.assert_called_once()

    def test_device_mismatch_before_spawn(self):
        self.case.neighbor.return_value = '02:00:00:00:00:12'
        with self.assertRaisesRegex(ValueError, '硬件地址'):
            self.sync()
        self.old.proc.assert_not_called()

    def test_no_first_block_and_interrupt(self):
        def interrupt(seconds):
            self.assertEqual(self.case.lab.height, 0)
            with self.assertRaises(ValueError):
                start.pool_gate(self.case.args)
            self.stop.is_set.return_value = True
        self.stop.wait.side_effect = interrupt
        with self.assertRaisesRegex(ValueError, '已中止'):
            self.sync()
        self.node.terminate.assert_called_once()

    def test_join_then_normal_restart(self):
        with self.assertRaisesRegex(ValueError, '24 小时'):
            start.main(self.cli)
        self.old.proc.assert_not_called()

        def advance(seconds):
            with self.assertRaises(ValueError):
                start.pool_gate(self.case.args)
            self.case.lab.height += 3
            self.assertLessEqual(self.case.lab.height, 6)
        self.stop.wait.side_effect = advance
        self.sync()
        self.assertEqual(self.case.lab.height, 6)
        self.node.terminate.assert_called_once()
        (self.network/'.cookie').rename(self.network/'old')
        new = self.case.root/'restart'
        new.mkdir()
        self.cli[self.cli.index('--log')+1] = str(new)
        self.case.args.log = new/'pool.log'

        def first_pulse(seconds):
            start.pool_gate(self.case.args)
            self.case.lab.pair()
            self.case.args.identity_a = self.case.lab.args.identity_a
            self.case.args.identity_b = self.case.lab.args.identity_b
            self.case.args.expected_pair = self.case.lab.args.expected_pair
            pool.check_start(self.case.lab.rpc, self.case.args, gate=lambda: start.pool_gate(self.case.args))
            self.assertEqual(self.case.lab.template_queries, 1)
            return True
        self.stop.wait.side_effect = first_pulse
        start.main(self.cli)
        self.assertTrue((new/'node.ready').exists())
        with self.assertRaises(ValueError):
            start.pool_gate(self.case.args)

    def test_monitor_expired_clock(self):
        self.network.mkdir()
        self.case.lab.height = 6

        def expire(seconds):
            clock.time.time_ns.return_value += clock.EXPIRY
            return False
        self.stop.wait.side_effect = expire
        with self.assertRaisesRegex(ValueError, '30 分钟'):
            start.main(self.cli)
        self.node.terminate.assert_called_once()
        self.assertEqual(json.loads((self.case.root/'node.stop').read_text())['reason'], '对时过期')

    def test_monitor_device_swap(self):
        self.network.mkdir()
        self.case.lab.height = 6

        def swap(seconds):
            self.case.neighbor.return_value = '02:00:00:00:00:14'
            return False
        self.stop.wait.side_effect = swap
        with self.assertRaisesRegex(ValueError, '硬件地址'):
            start.main(self.cli)
        self.node.terminate.assert_called_once()
        self.assertIn('设备', json.loads((self.case.root/'node.stop').read_text())['reason'])


if __name__ == '__main__':
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(cls)
                               for cls in (Operator, Joining))
    with redirect_stdout(io.StringIO()):
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.testsRun < 22:
        raise SystemExit(1)
    print(json.dumps(dict(case='offline-field', tests=result.testsRun, socket=False,
                          submissionsDuringFailedChecks=0, checks=[name for cls in (Operator, Joining)
                          for name in unittest.defaultTestLoader.getTestCaseNames(cls)])))
