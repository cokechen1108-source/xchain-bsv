"""Offline startup acceptance. Never create a real seal or change a clock or account."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ...m2 import sdk
from ...round3 import genesis
from ...round3.field import common, pool
from ...round4 import field, field_tests
from ...round5 import clock
from ...round6 import time_wait
from . import start

LAN, PEER = '192.168.50.10/28', '192.168.50.11'
NOW = field_tests.NOW * clock.NS


class Startup(unittest.TestCase):
    def setUp(self):
        mask = os.umask(0o077)
        self.addCleanup(os.umask, mask)
        self.lab = field_tests.FieldChecks()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.root = self.lab.root.resolve()
        self.args = SimpleNamespace(role='A', pqlan=LAN, peer=PEER, record=self.root/'clock.json',
            log=self.root/'pool.log', data=self.root/'data', seal=self.root/'seal', rpcport=39662)
        self.net = self.args.data / field.light.CHAIN
        self.net.mkdir(parents=True, mode=0o700)
        self.cookie = self.net/'.cookie'
        self.record = dict(**clock.evaluate(NOW-2, NOW, NOW-1, 2, 1), role='A',
                           pqlan=LAN, peer=PEER, port=clock.PORT, auth=clock.auth.METHOD,
                           attempt=clock.attempt(self.args.record, 'measure'))
        common.save(self.args.record, self.record)
        self.mock(clock.time, 'time_ns', return_value=NOW)
        self.mock(common.pwd, 'getpwuid', return_value=SimpleNamespace(pw_name='xchain-pool'))
        self.devices = [dict(name='node-b', ip=PEER, mac='02:00:00:00:00:11')]
        common.save(self.root/'devices.json', self.devices)
        self.neighbor = self.mock(start.devices, 'neighbor', return_value=self.devices[0]['mac'])
        self.process = self.mock(start.permit, 'process_identity',
                                 side_effect=lambda pid, binary: dict(pid=pid, supervisor=os.getpid(), birth='mock'))
        self.node_cli = ['node', '--role', 'A', '--log', str(self.root), '--seal', str(self.args.seal)]
        self.pool_cli = ['pool', '--log', str(self.args.log), '--worker', 'mock', '--address', 'mock',
                         '--identity-a', str(self.lab.args.identity_a),
                         '--identity-b', str(self.lab.args.identity_b)]
        for cli in (self.node_cli, self.pool_cli):
            cli.extend(['--data', str(self.args.data), '--peer', PEER, '--record', str(self.args.record),
                        '--pqlan', LAN])

    def mock(self, obj, name, **kwargs):
        patcher = patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def receipt(self):
        # Metadata only. No credential used in simulated field tests.
        self.cookie.touch(mode=0o600)
        binary = self.root/'bin'/'bitcoind'
        binary.parent.mkdir()
        binary.touch(mode=0o700)
        self.pid = common.exclusive(self.root/'node.pid')
        self.addCleanup(self.pid.close)
        start.fcntl.flock(self.pid, start.fcntl.LOCK_EX | start.fcntl.LOCK_NB)
        self.pid.write('1234\n')
        self.pid.flush()
        start.issue(self.args, self.root, start.devices.verify(self.args))

    def test_only_clock_verified_peer_is_passed_to_node(self):
        self.args.log = self.root
        self.args.seal.write_text('0'*96)
        binary = self.root/'bin'/'bitcoind'
        binary.parent.mkdir()
        binary.touch(mode=0o700)
        self.mock(field, 'read_proof', return_value=(field_tests.NOW-30, 'a'*64))
        closed = self.mock(clock, 'confirm_closed')  # B checks a real NIC on site.
        for role, lan, peer in [('A', LAN, PEER), ('B', PEER+'/28', LAN.split('/')[0])]:
            self.args.role, self.args.pqlan, self.args.peer = role, lan, peer
            record = dict(self.record, role=role, pqlan=lan, peer=peer)
            self.args.record.write_text(json.dumps(record))
            with redirect_stdout(io.StringIO()):
                cmd = start.node_command(self.args)
            self.assertEqual([arg for arg in cmd if arg.startswith('-pqpeer=')], ['-pqpeer='+peer])
            self.assertEqual([arg for arg in cmd if arg.startswith('-connect=')],
                             [] if role == 'A' else [f'-connect={peer}:{start.P2P}'])
            self.args.peer = '192.168.50.12'
            with self.assertRaisesRegex(ValueError, '指定对端'):
                start.node_command(self.args)
        closed.assert_called_once_with(PEER, clock.PORT)

    def test_bad_clock_blocks_node_and_pool_before_any_rpc(self):
        self.receipt()
        popen = self.mock(start.subprocess, 'Popen')
        rpc = self.mock(pool, 'local_node')
        for changes, reason in [({'b_ns':NOW+3*clock.NS}, '超过 2 秒'),
                                ({'bound_ns':0}, '不一致'), ({'peer':'192.168.50.12'}, '对端')]:
            self.args.record.write_text(json.dumps(dict(self.record, **changes)))
            for cli in (self.node_cli, self.pool_cli):
                with self.assertRaisesRegex(ValueError, reason):
                    start.main(cli)
        self.args.record.write_text(json.dumps(self.record))
        with patch.object(clock.time, 'time_ns', return_value=NOW+clock.EXPIRY):
            with self.assertRaisesRegex(ValueError, '30 分钟'):
                start.main(self.pool_cli)
        clock.attempt(self.root/'failed-retry.json', 'measure')
        with self.assertRaisesRegex(ValueError, '重新测量'):
            start.main(self.node_cli)
        popen.assert_not_called()
        rpc.assert_not_called()

    def test_pool_requires_same_node_and_private_file(self):
        self.receipt()
        self.cookie.chmod(0o640)
        with self.assertRaisesRegex(ValueError, '权限异常'):
            start.main(self.pool_cli)
        self.cookie.chmod(0o600)
        self.cookie.rename(self.net/'former')
        self.cookie.touch(mode=0o600)
        with self.assertRaisesRegex(ValueError, '本次统一启动'):
            start.main(self.pool_cli)

    def test_reopened_empty_node_stops_and_live_height_one_runs(self):
        self.args.seal.write_text('0'*96)
        binary = self.root/'bin'/'bitcoind'
        binary.parent.mkdir()
        binary.touch(mode=0o700)
        self.lab.age = 86401
        self.mock(field, 'read_proof', return_value=(field_tests.NOW-self.lab.age, 'a'*64))
        self.mock(start, 'stopping').return_value.is_set.return_value = False
        def ready(_):
            self.cookie.touch(mode=0o600)
            return self.lab.rpc
        self.mock(start, 'local_node', side_effect=ready)
        proc = self.mock(start.subprocess, 'Popen').return_value
        proc.poll.return_value = None
        proc.pid = 100
        with self.assertRaisesRegex(ValueError, '24 小时'):
            start.main(self.node_cli)
        proc.terminate.assert_called_once()
        self.assertFalse((self.root/'node.ready').exists())
        self.cookie.rename(self.net/'old')
        new = self.root/'next'
        new.mkdir()
        self.node_cli[self.node_cli.index('--log')+1] = str(new)
        self.lab.height = 1
        start.main(self.node_cli)
        self.assertTrue((new/'node.ready').is_file())

    def test_pool_window_and_clock_expiry_during_prompt(self):
        class Listening(Exception):
            pass
        self.receipt()
        self.mock(sdk, 'lock_hex', return_value='00'*37)
        self.mock(pool, 'local_node', return_value=self.lab.rpc)
        self.mock(pool.sys.stdin, 'isatty', return_value=True)
        self.mock(pool, 'stopping')
        self.lab.age = 86401
        self.lab.height = 1
        self.lab.pair()
        self.mock(pool, 'prompt_pair', return_value=self.lab.args.expected_pair)
        self.lab.height = 0
        serve = self.mock(start.stratum, 'serve', side_effect=Listening)
        with self.assertRaisesRegex(ValueError, '24 小时'):
            start.main(self.pool_cli)
        self.assertEqual(self.lab.template_queries, 0)
        self.lab.height = 1
        def expire(_):
            clock.time.time_ns.return_value = NOW+clock.EXPIRY
            return secrets.token_hex(12)
        password = self.mock(pool.getpass, 'getpass', side_effect=expire)
        with self.assertRaisesRegex(ValueError, '30 分钟'):
            start.main(self.pool_cli)
        serve.assert_not_called()
        password.side_effect = None
        password.return_value = secrets.token_hex(12)
        clock.time.time_ns.return_value = NOW
        with self.assertRaises(Listening):
            start.main(self.pool_cli)
        serve.assert_called_once()
        self.assertEqual(self.lab.template_queries, 3)
        print('模拟创世后 86401 秒，高度 0 拒绝，高度 1 到达矿池监听调用，未连接矿机')

    def test_export_waits_for_both_files(self):
        # Time the actual completion hooks. Only seal generation/verification and RPC are fake.
        self.mock(field, 'read_proof', return_value=(field_tests.NOW-30, 'a'*64))
        self.mock(field, 'completed', side_effect=time_wait.completed)
        self.args.out = self.args.seal
        self.args.miner, self.args.worker = '192.168.50.12', 'lab'
        self.args.port, self.args.seconds = 3332, 30
        self.mock(genesis.getpass, 'getpass', return_value=secrets.token_hex(12))
        self.mock(genesis, 'verify', return_value=field_tests.IDENTITY)
        listener = self.mock(genesis.socket, 'socket').return_value.__enter__.return_value
        listener.accept.return_value = (listener, (self.args.miner, 12345))
        def simulated(*args):
            self.args.out.write_text('test-only')
            return True
        self.mock(genesis, 'session', side_effect=simulated)
        for label, action in [('identity', lambda:field.snapshot(
                self.lab.rpc, self.args.seal, 'A', self.lab.args.identity_a)),
                ('proof', lambda:genesis.serve(self.args))]:
            before = time.monotonic_ns()
            with redirect_stdout(io.StringIO()):
                action()
            elapsed = time.monotonic_ns()-before
            self.assertGreaterEqual(elapsed, 4*clock.NS)
            print(json.dumps(dict(export=label, mock_proof=True, elapsed_ns=elapsed)))


class Permissions(unittest.TestCase):
    def test_nondedicated_current_account_denied_before_cookie(self):
        if common.pwd.getpwuid(os.getuid()).pw_name == 'xchain-pool':
            self.skipTest('请在非矿池账号下运行')
        with patch.object(common, 'read_cookie') as read, self.assertRaisesRegex(ValueError,'专用'):
            common.local_node(SimpleNamespace())
        read.assert_not_called()

    def test_actual_nonpool_account_denied_on_private_synthetic_cookie(self):
        if common.pwd.getpwuid(os.getuid()).pw_name == 'xchain-pool':
            self.skipTest('请在非矿池账号下运行')
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve()
            net = data/'xchain-pq-v4'
            net.mkdir(mode=0o700)
            dummy = net/'.cookie'
            with common.exclusive(dummy) as file:
                file.write('__cookie__:' + bytes(32).hex())
            self.assertEqual(dummy.stat().st_mode & 0o777, 0o600)
            with self.assertRaisesRegex(ValueError,'专用低权限账号'):
                common.read_cookie(data, 'xchain-pq-v4')
            print('当前非矿池账号直接调用 read_cookie 被拒绝，合成凭据 0600，未替换 UID 或账号检查')

    def test_no_broad_files_foreign_owner_or_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve()
            net = data/'xchain-pq-fast-v4'
            net.mkdir(mode=0o700)
            path = net/'.cookie'
            path.write_text('dummy')
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, '0600'):
                common.read_cookie(data, net.name)
            path.chmod(0o600)
            with patch.object(os, 'getuid', return_value=os.getuid()+1), self.assertRaises(ValueError):
                common.read_cookie(data, net.name)
            path.rename(net/'dummy')
            path.symlink_to(net/'dummy')
            with self.assertRaises(OSError):
                common.read_cookie(data, net.name)


if __name__ == '__main__':
    unittest.main()
