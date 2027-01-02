"""Offline checks only. No node, network, persistent keys or large block."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from . import capacity_route as route


class CapacityRouteTests(TestCase):
    def setUp(self):
        quiet = patch.object(route, 'log')
        self.log = quiet.start()
        self.addCleanup(quiet.stop)

    def test_real_signed_samples_and_strict_assembler_reservations(self):
        expected = {'pool': (999_998_215, 60841), 'exact': (1_000_000_000, 62626),
                    'over': (1_000_000_001, 62627)}
        with closing(route.lab.Key()) as a, closing(route.lab.Key()) as b:
            for case, (target, memo) in expected.items():
                regular, last = route.measure(case, a, b)
                self.assertEqual(regular, 163506)
                self.assertEqual(route.memo_size(case), memo)
                self.assertEqual(regular * 6115 + last + 216, target)
                self.assertEqual(route.TARGET[case], target)
                self.assertFalse(self.log.call_args.kwargs['measuredBlock'])
        self.assertEqual(route.TARGET['pool'] - 216 + 1000, route.POOL_LIMIT - 1)

    def test_forbid_wrong_network_before_keys_or_launch(self):
        with patch.object(route.sys, 'argv', ['test', 'pool']), \
                patch.object(route.lab, 'FIELD', True), patch.object(route.lab, 'Key') as key:
            with self.assertRaisesRegex(AssertionError, 'load chain only'):
                route.main()
            key.assert_not_called()

    def test_disk_and_memory_both_required(self):
        for disk, ram, ok in [(44, 96, False), (45, 63, False), (45, 64, True)]:
            usage = SimpleNamespace(free=disk * route.GIB)
            with patch.object(route.shutil, 'disk_usage', return_value=usage), \
                    patch.object(route, 'available_memory', return_value=ram * route.GIB):
                if ok:
                    route.resources(Path('/lab'), 'start')
                else:
                    with self.assertRaisesRegex(route.FixtureError, 'insufficient'):
                        route.resources(Path('/lab'), 'start')

    def test_ancestor_memory_limit_beats_guest_free_bytes(self):
        files = {'/proc/meminfo': 'MemAvailable: 104857600 kB',
                 '/proc/self/cgroup': '0::/a/b',
                 '/cg/a/b/memory.max': 'max', '/cg/a/memory.max': str(60 * route.GIB),
                 '/cg/a/memory.current': str(4 * route.GIB)}
        with patch.object(route.resource, 'getrlimit', return_value=(route.resource.RLIM_INFINITY, 0)), \
                patch.object(Path, 'is_dir', return_value=True), \
                patch.object(Path, 'is_file', lambda p: str(p) in files), \
                patch.object(Path, 'read_text', lambda p: files[str(p)]):
            self.assertEqual(route.available_memory(cgroups=Path('/cg')), 56 * route.GIB)

    def test_wrong_binary_or_reused_directory_stops_preflight(self):
        base = Mock()
        base.resolve.return_value = base
        base.stat.return_value = SimpleNamespace(st_mode=0o700, st_uid=route.os.geteuid())
        daemon = Mock()
        with patch.object(route.sys, 'platform', 'linux'), patch.object(route.os, 'access', return_value=True), \
                patch.object(route, 'resources') as gate:
            base.iterdir.return_value = iter([Path('old')])
            with self.assertRaisesRegex(AssertionError, 'empty private'):
                route.preflight(base, daemon, 'wrong')
            daemon.open.assert_not_called()
            base.iterdir.return_value = iter([])
            daemon.open.return_value = BytesIO(b'not the verified executable')
            with self.assertRaisesRegex(AssertionError, 'digest'):
                route.preflight(base, daemon, 'wrong')
            gate.assert_not_called()

    def test_preflight_stop_reports_no_measurement(self):
        argv = ['test', 'pool', '--daemon', '/bin/test', '--sha256', 'wrong', '--scratch', '/lab']
        with patch.object(route.sys, 'argv', argv), patch.object(route.signal, 'signal'), \
                patch.object(route.os, 'umask'), patch.multiple(route.lab, FIELD=False, LOAD='1',
                CHAIN=route.LOAD_NAME, GENESIS=route.LOAD_HASH), \
                patch.object(route, 'preflight', side_effect=route.FixtureError('insufficient disk space')), \
                patch.object(route, 'exercise') as exercise:
            with self.assertRaises(SystemExit) as exit_code:
                route.main()
            self.assertEqual(exit_code.exception.code, 3)
            exercise.assert_not_called()
            self.log.assert_called_with('not-run', mode='pool', reason='insufficient disk space',
                                        passed=False, started=False)

    def submit_small(self, mode, reply, error=None, size_delta=0):
        # A tiny synthetic candidate exercises the one-shot RPC and evidence
        # checks. This is not a substitute for validating a block at the limit.
        self.rpc = Mock(return_value=reply, side_effect=error)
        raw = bytes(81)
        block = route.lab.txid(raw[:80])
        with patch.object(route, 'COUNT', 1), patch.dict(route.TARGET, {mode: len(raw)+size_delta}), \
                patch.object(route.lab, 'block', return_value=(block, raw)), \
                patch.object(route.lab, 'keylock', return_value=b''):
            return route.submit_direct(self.rpc, mode, 'parent', None, [b'tx'])

    def test_over_requires_explicit_size_rejection(self):
        self.submit_small('over', 'bad-blk-length')
        self.rpc.assert_called_once()
        for result in (None, 'duplicate', 'inconclusive', 'bad-txn'):
            with self.assertRaisesRegex(AssertionError, 'submit result'):
                self.submit_small('over', result)
            self.rpc.assert_called_once()

    def test_exact_requires_acceptance_and_never_retries(self):
        self.submit_small('exact', None)
        self.rpc.assert_called_once()
        with self.assertRaisesRegex(AssertionError, 'submit result'):
            self.submit_small('exact', 'bad-blk-length')
        with self.assertRaises(TimeoutError):
            self.submit_small('exact', None, TimeoutError())
        self.rpc.assert_called_once()

    def test_mis_sized_block_or_pool_bypass_rejected_before_rpc(self):
        for mode, delta in [('exact', 1), ('pool', 0)]:
            with self.assertRaises(AssertionError):
                self.submit_small(mode, None, size_delta=delta)
            self.rpc.assert_not_called()

    def test_divergent_receiver_cannot_pass_rejection(self):
        a = Mock(side_effect=[5, 'parent', 'parent'])
        b = Mock(side_effect=[5, 'other'])
        with self.assertRaisesRegex(AssertionError, 'wrong tip'):
            route.verify_tips(a, b, 5, 'parent')

    def check_reader(self, delta=27, received=b'abc', indexed='tx'):
        def rpc(method, *args):
            return {'getblockcount': route.HEIGHT + 1, 'getblockhash': 'new',
                    'getbestblockhash': 'new', 'getblock': received.hex()}[method]
        decoded = [('reward', b''), (indexed, b'')]
        with patch.object(route, 'resources'), patch.object(route, 'LocalNode'), \
                patch.object(route, 'peer_stats', return_value={'block': delta + 50}), \
                patch.object(route, 'read_block', return_value=('new', decoded)):
            route.readback(rpc, rpc, Path('/lab'), 1, 'old', {'tx'}, 'new',
                           sha256(b'abc').hexdigest(), 3, 50)

    def test_relay_bytes_digest_and_index_all_required(self):
        self.check_reader()
        with self.assertRaisesRegex(AssertionError, 'relay'):
            self.check_reader(delta=26)
        with self.assertRaisesRegex(AssertionError, 'block mismatch'):
            self.check_reader(received=b'abd')
        with self.assertRaisesRegex(AssertionError, 'index mismatch'):
            self.check_reader(indexed='other')
