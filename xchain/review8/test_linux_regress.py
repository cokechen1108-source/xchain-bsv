"""Offline control tests. No real process, node, browser, socket or build is started."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from . import linux_regress as vm
from . import regress as mac


def events(group):
    return [{'test': name, 'result': 'passed'} for name in sorted(mac.REQUIRED.get(group, {group}))]


class LinuxGate(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='linux-control-')).resolve()
        self.scratch = self.base/'job'
        self.scratch.mkdir(mode=0o700)
        self.files = {key: sha256(key.encode()).hexdigest() for key in vm.ALL}
        for key in ('one', 'six', 'seven'):
            self.files[key] = self.files[key][:40]
        self.source = {'commit': vm.HEAD, 'scripts': 'frozen'}
        self.args = SimpleNamespace(scratch=self.scratch, manifest=self.base/'build.json',
                                    groups=mac.GROUPS, app=self.base/'app', pin='')
        self.make_manifest()
        for guard in (patch.object(vm, 'identity', return_value=self.source),
                      patch.object(vm, 'dependency', side_effect=lambda k, _: self.files[k]),
                      patch.object(vm.subprocess, 'run', side_effect=AssertionError('real subprocess')),
                      patch.object(vm.shutil, 'disk_usage', return_value=SimpleNamespace(free=40*2**30)),
                      patch.dict(os.environ, {'WALL_FOCUS': ''}), redirect_stdout(StringIO())):
            guard.__enter__()
            self.addCleanup(guard.__exit__, None, None, None)

    def make_manifest(self):
        raw = json.dumps({'identity': self.source, 'files': self.files}).encode()
        self.args.manifest.write_bytes(raw)
        self.args.pin = sha256(raw).hexdigest()

    def simulate(self, code, rewrite=None):
        scheduled = []
        def fake(trial):
            self.assertEqual(vm.mac.DAEMON, self.files['daemon'])
            self.assertEqual(vm.mac.OLD, self.files['before'])
            scheduled.append(trial.group)
            trial.events.extend(events(trial.group))
            if rewrite:
                rewrite(trial)
        old = mac.DAEMON, mac.OLD, mac.APP
        with patch.object(mac.Run, 'execute', fake):
            self.assertEqual(vm.run(self.args), code)
        self.assertEqual(old, (mac.DAEMON, mac.OLD, mac.APP))
        job, = self.scratch.iterdir()
        result = json.loads((job/'categories.json').read_text())
        self.assertEqual(result['exit'], code)
        self.assertEqual(result['runner'], vm.FORMAT)
        self.assertEqual(result['manifestSHA256'], self.args.pin)
        return result, scheduled

    def test_17_groups_only_with_identical_events(self):
        out, scheduled = self.simulate(0)
        self.assertEqual(len(scheduled), 17)
        self.assertEqual(out['passedGroups'], list(mac.GROUPS))
        self.assertEqual(out['scope'], 'full')

    def test_legacy_differences_stay_incomplete(self):
        def known(trial):
            for event in trial.events:
                if event['test'] in ('app1', 'app7', 'app9'):
                    event['result'] = 'known-difference'
        out, _ = self.simulate(3, known)
        self.assertEqual(out['同事原命令']['application'], 'differences')
        self.assertNotIn('application', out['passedGroups'])

    def test_actual_failure_takes_precedence(self):
        def mismatch(trial):
            if trial.group == 'application':
                trial.events.pop()
            if trial.group == 'probe':
                trial.events[0]['result'] = 'failed'
        out, _ = self.simulate(1, mismatch)
        self.assertEqual(out['同事原命令']['application'], 'partial')
        self.assertEqual(out['现行测试']['probe'], 'failed')

    def test_unavailable_old_binary_or_browser_does_not_block_spill(self):
        self.files.update(before=None, chrome=None, originalPackage=None)
        self.make_manifest()
        out, scheduled = self.simulate(3)
        self.assertEqual(set(mac.GROUPS)-set(scheduled), {'node', 'wall', 'application'})
        self.assertEqual(out['现行测试']['node'], 'partial')
        self.assertIn('spill', scheduled)

    def test_channel_no_sshd_preserves_other_commands(self):
        self.files['sshd'] = None
        trial = vm.LinuxRun('original', self.scratch)
        trial.pins, trial.app = self.files, self.args.app
        self.assertEqual(trial.command('channel', [])['result'], 'missing')
        with patch.object(mac.Run, 'command') as command:
            trial.command('field', ['python3', '-B'])
            command.assert_called_once()

    def test_environment_focus_forces_incomplete(self):
        with patch.dict(os.environ, {'WALL_FOCUS': 'm2-fast-r7'}):
            out, _ = self.simulate(3)
            self.assertEqual(out['现行测试']['wall'], 'partial')

    def test_focused_run_never_full(self):
        self.args.groups = ['spill']
        out, scheduled = self.simulate(3)
        self.assertEqual(scheduled, ['spill'])
        self.assertEqual(out['scope'], 'focused')
        self.assertEqual(out['现行测试']['route'], 'not-run')

    def test_low_disk_never_executes(self):
        with patch.object(vm.shutil, 'disk_usage', return_value=SimpleNamespace(free=20*2**30)):
            out, scheduled = self.simulate(3)
        self.assertFalse(scheduled)
        self.assertFalse(out['passedGroups'])

    def test_original_spill_gate_still_27_2(self):
        self.args.groups = ['spill']
        with patch.object(vm.shutil, 'disk_usage', return_value=SimpleNamespace(free=27*2**30)), \
                patch.object(mac, 'digest', return_value=self.files['daemon']), \
                patch.dict(os.environ, {'DAEMON': 'fixture'}):
            self.assertEqual(vm.run(self.args), 3)
        job, = self.scratch.iterdir()
        self.assertEqual(json.loads((job/'summary.json').read_text())['spill'][0]['result'],
                         'insufficient-space')

    def test_wrong_pin_never_runs(self):
        self.args.pin = '0'*64
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            vm.run(self.args)
        self.assertFalse(list(self.scratch.iterdir()))

    def test_changed_source_never_runs(self):
        self.source['scripts'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'wrong source'):
            vm.run(self.args)

    def test_aliased_references_refused(self):
        self.files['before'] = self.files['daemon']
        self.make_manifest()
        with self.assertRaisesRegex(ValueError, 'distinct'):
            vm.run(self.args)

    def test_manifest_missing_component_refused(self):
        del self.files['sshd']
        self.make_manifest()
        with self.assertRaisesRegex(ValueError, 'incomplete manifest'):
            vm.run(self.args)

    def test_drift_blocks_execution_and_invalidates_results(self):
        self.args.groups = ['spill']
        self.files['daemon'] = '7'*64
        with patch.object(mac.Run, 'execute', side_effect=AssertionError('unexpected run')):
            with self.assertRaisesRegex(ValueError, 'results invalid'):
                vm.run(self.args)
        job, = self.scratch.iterdir()
        self.assertFalse((job/'categories.json').exists())
        self.assertEqual(json.loads((job/'summary.json').read_text())['spill'][0]['result'], 'failed')

    def test_unknown_dependencies_do_not_execute_interpreter(self):
        previous = self.files.copy()
        self.files['wallPy'] = '7'*64
        self.assertEqual(vm.readiness(previous, {'wallPy', 'playwright'}, self.args.app),
                         ('failed', ['wallPy']))
        self.assertEqual(vm.dependency.call_count, 1)

    def test_wrong_os_executable(self):
        file = self.base/'mac-binary'
        file.write_bytes(b'\xcf\xfa\xed\xfe' + bytes(28))
        with self.assertRaisesRegex(ValueError, 'Linux aarch64'):
            vm.daemon(file)

    def test_reusing_scratch_refused(self):
        (self.scratch/'keep').write_bytes(b'keep')
        with self.assertRaisesRegex(ValueError, 'private empty'):
            vm.run(self.args)
        self.assertEqual((self.scratch/'keep').read_bytes(), b'keep')


class MaterialGates(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='linux-input-')).resolve()
        self.src = self.root/'src'
        self.src.mkdir()

    def test_cmake_links_have_exact_targets(self):
        (self.src/'test').mkdir()
        rows = []
        for name, target in [('.gdbinit', 'contrib/gdb/.gdbinit'),
                             ('src/.gdbinit', '../contrib/gdb/.gdbinit'),
                             ('src/test/.gdbinit', '../../contrib/gdb/.gdbinit')]:
            (self.root/name).symlink_to(target)
            rows.append('?? '+name)
        vm.check_build_links(self.root, '\0'.join(rows)+'\0')
        with self.assertRaises(ValueError):
            vm.check_build_links(self.root, '?? src/bitcoind.cpp\0')

    def test_wrong_link_is_not_an_exemption(self):
        (self.src/'.gdbinit').symlink_to('../changed')
        with self.assertRaises(ValueError):
            vm.check_build_links(self.root, '?? src/.gdbinit\0')

    def test_pycache_only_exempt_if_cpython_ignores_it(self):
        cache = self.src/'__pycache__'
        cache.mkdir()
        (cache/'test.cpython-311.pyc').write_bytes(b'ignored')
        row = '!! src/__pycache__/test.cpython-311.pyc\0'
        with patch.object(vm.sys, 'pycache_prefix', None), self.assertRaises(ValueError):
            vm.check_build_links(self.root, row)
        with patch.object(vm.sys, 'pycache_prefix', str(self.root/'unused')):
            vm.check_build_links(self.root, row)
            with self.assertRaises(ValueError):
                vm.check_build_links(self.root, '!! src/test.pyc\0')

    def test_linux_build_links_to_pinned_daemon(self):
        elf = b'\x7fELF\x02\x01'+bytes(12)+b'\xb7\x00'
        installed = self.root/'current'
        built = self.src/'bitcoind'
        for path in (installed, built):
            path.write_bytes(elf)
            path.chmod(0o700)
        (self.root/'build.ninja').write_bytes(b'fixture')
        (self.root/'CMakeCache.txt').write_text(
            f'CMAKE_HOME_DIRECTORY:INTERNAL={mac.ROOT}\nCMAKE_BUILD_TYPE:STRING=Release\n'
            'USE_HARDENING:BOOL=ON\nenable_debug:BOOL=OFF\nCMAKE_GENERATOR:INTERNAL=Ninja\n')
        with patch.dict(os.environ, {'BUILD': str(self.root), 'DAEMON': str(installed)}):
            initial = vm.build()
            (self.src/'test.o').write_bytes(b'changed')
            self.assertNotEqual(initial, vm.build())
            installed.write_bytes(elf+b'changed')
            with self.assertRaisesRegex(ValueError, 'differs'):
                vm.build()

    def test_app_missing_and_tampered_are_distinct(self):
        self.assertIsNone(vm.collect({'originalPackage'}, self.root/'absent')['originalPackage'])
        (self.src/'REPRODUCE.md').write_text('different content')
        with self.assertRaisesRegex(ValueError, 'changed review'):
            vm.collect({'originalPackage'}, self.src)

    def test_inventory_refuses_non_linux_before_inspecting_dependencies(self):
        with patch.object(vm.sys, 'platform', 'darwin'), patch.object(vm, 'collect') as collect:
            with self.assertRaisesRegex(ValueError, 'Linux'):
                vm.inventory(self.root)
            collect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
