"""E-02 runner checks only. No browser, node, historical checkout or external service."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import regress
from .wall import run as wall


class RegressionStatus(unittest.TestCase):
    def setUp(self):
        self.lab = Path(tempfile.mkdtemp(prefix='mock-runner-')).resolve()
        self.addCleanup(os.umask, os.umask(0o077))

    def invoke(self, module, args=(), focus=''):
        argv = ['runner', '--scratch', str(self.lab), *args]
        env = dict(NODE_MODULES=str(self.lab), WALL_FOCUS=focus)
        output = StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(sys, 'argv', argv), redirect_stdout(output):
            try:
                module.main()
            except SystemExit as exc:
                return exc.code, output.getvalue()
        return 0, output.getvalue()

    def simulate(self, expected, args=(), focus='', overrides=None):
        def execute(run):
            for name in sorted(regress.REQUIRED.get(run.group, {run.group})):
                state = 'not-run' if run.only and name not in run.only else 'passed'
                state = (overrides or {}).get(name, state)
                if state:
                    run.events.append(dict(test=name, result=state))
        with patch.object(regress.Run, 'execute', execute):
            code, output = self.invoke(regress, args, focus)
        self.assertEqual(code, expected)
        result = json.loads(output.splitlines()[-1])
        self.assertEqual(result['exit'], expected)
        self.assertEqual(result['result'], {0:'passed', 1:'failed', 3:'incomplete'}[code])
        return result

    def test_only_full_pass_can_return_zero(self):
        result = self.simulate(0)
        self.assertEqual(result['scope'], 'full')
        self.assertEqual(result['passedGroups'], list(regress.GROUPS))

    def test_focused_groups(self):
        result = self.simulate(3, ['--groups','seller','start'])
        self.assertEqual(result['scope'], 'focused')
        self.assertEqual(set(result['passedGroups']), {'start','seller'})
        self.assertEqual(result['现行测试']['wall'], 'not-run')

    def test_only_one_command(self):
        result = self.simulate(3, ['--groups','original','--only','field'])
        self.assertEqual(result['现行测试']['original'], 'partial')
        self.assertFalse(result['passedGroups'])

    def test_inherited_focus_cannot_be_full(self):
        result = self.simulate(3, focus='m2-fast-r7')
        self.assertTrue(result['wallFocus'])
        self.assertEqual(result['scope'], 'focused')
        self.assertNotIn('wall', result['passedGroups'])

    def test_skips_missing_dependencies_and_omitted_rows(self):
        for state in ('missing','partial','not-run','insufficient-space',None):
            with self.subTest(state=state):
                result = self.simulate(3, overrides={'field':state})
                self.assertNotIn('original', result['passedGroups'])
                self.assertEqual(result['现行测试']['original'], 'partial')

    def test_known_difference_does_not_pass(self):
        result = self.simulate(3, overrides={'app7':'known-difference'})
        self.assertNotIn('application', result['passedGroups'])
        self.assertEqual(result['同事原命令']['application'], 'differences')

    def test_failures_take_priority(self):
        self.simulate(1, overrides={'seller':'failed','wall':'partial'})
        self.simulate(1, ['--groups','original','--only','not-a-test'])

    def test_command_status(self):
        cases = [
            (0, b'Ran 3 tests in 1s\nOK', 'passed'),
            (0, b'Ran 2 tests in 1s\nOK', 'partial'),
            (0, b'Ran 3 tests in 1s\nOK (skipped=1)', 'partial'),
            (0, b'', 'failed'),
            (1, b'ModuleNotFoundError: mock', 'missing'),
            (1, b'Ran 1 test in 1s\nFAILED', 'failed'),
        ]
        run = regress.Run('original', self.lab)
        for i, (code, err, expected) in enumerate(cases):
            def fake(*args, **kwargs):
                kwargs['stderr'].write(err)
                return subprocess.CompletedProcess([], code)
            with patch.object(subprocess, 'run', fake), redirect_stdout(StringIO()):
                row = run.command('mock-'+str(i), [], unit=3)
            self.assertEqual(row['result'], expected)

    def mock_wall(self, focus=''):
        ok = subprocess.CompletedProcess([], 0, b'{"passed":true}', b'')
        with patch.object(subprocess, 'run', return_value=ok), patch.object(subprocess, 'check_output', return_value=b''):
            return self.invoke(wall, focus=focus)

    def check_wall(self, code, output, focused=False):
        log = self.lab/'mock-wall.jsonl'
        log.write_text(output)
        return regress.wall_result(log, code, focused)

    def test_complete_wall(self):
        code, output = self.mock_wall()
        self.assertEqual(code, 0)
        self.assertEqual(self.check_wall(code, output), 'passed')
        self.assertEqual(self.check_wall(code, output, True), 'partial')

    def test_focused_wall_and_legacy_zero_exit(self):
        code, output = self.mock_wall('m4-fast-launch')
        self.assertEqual(code, 3)
        final = json.loads(output.splitlines()[-1])
        self.assertEqual(final['scope'], 'focused')
        self.assertIn('core-limits', final['skipped'])
        for status in (code, 0):
            def fake(*args, **kwargs):
                kwargs['stdout'].write(output.encode())
                return subprocess.CompletedProcess([], status)
            run = regress.Run('wall', self.lab)
            with patch.object(subprocess, 'run', fake), redirect_stdout(StringIO()):
                row = run.command('wall', [])
            self.assertEqual(row['result'], 'partial')

    def test_wall_dropped_step(self):
        with patch.object(wall,'REQUIRED',wall.REQUIRED | {'unexecuted'}):
            code, output = self.mock_wall()
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output.splitlines()[-1])['omitted'], ['unexecuted'])

    def test_wall_misleading_success_and_invalid_evidence(self):
        _, output = self.mock_wall()
        rows = output.splitlines()
        final = json.loads(rows[-1])
        final['tests'] -= 1
        short = '\n'.join([*rows[1:-1], json.dumps(final)])
        self.assertEqual(self.check_wall(0, short), 'partial')
        for invalid in ('', '{}', 'invalid', '\n'.join(rows[:-1]), rows[0]+'\n'+output):
            self.assertEqual(self.check_wall(0, invalid), 'failed')
