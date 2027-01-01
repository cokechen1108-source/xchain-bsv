"""Offline fault injection for the seller's private diagnostic stream."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from xchain.review1.orders.check_node import CASES, watch_result
from xchain.review1.orders.seller import NOTICE, Seller


IDS = [f'{n:064x}' for n in range(len(CASES))]
BAD, GOOD = IDS[:2]
MARKER = 'MustStayPrivate'


def sample(stream):
    # Deliberately fail one order before processing another. No node or signing key.
    store = SimpleNamespace(writer=nullcontext, lock_ids=lambda: (BAD, GOOD), source_for=lambda tid: tid,
                            save_observations=lambda rows: None)

    def tick(tid):
        if tid == BAD:
            raise KeyError(MARKER)
        return dict(state='PAID')

    service = SimpleNamespace(store=store, _poll=lambda source, rows: None, tick=Mock(side_effect=tick))
    results, stdout = [], StringIO()
    with redirect_stdout(stdout), redirect_stderr(stream):
        Seller.watch(service, results.append, once=True)
    return results, stdout.getvalue(), service.tick.call_count


class WatchDiagnostics(unittest.TestCase):
    def test_safe_location_and_unchanged_state(self):
        err = StringIO()
        rows, stdout, calls = sample(err)
        self.assertEqual((stdout, calls), ('', 2))
        self.assertEqual(rows, [dict(lockId=BAD, state='CHECK_REQUIRED',
                                     notice='未能安全核账，只读核对。' + NOTICE),
                                dict(lockId=GOOD, state='PAID')])
        self.assertNotIn(MARKER, err.getvalue())
        item = json.loads(err.getvalue())
        self.assertEqual(item, dict(event='watch_error', lockId=BAD, error='KeyError',
                                    file='xchain/review4/test_watch.py', line=item['line']))
        self.assertIn('raise KeyError', Path(__file__).read_text().splitlines()[item['line'] - 1])

    def test_stderr_missing_or_unwritable(self):
        broken = Mock()
        broken.write.side_effect = OSError(MARKER)
        for stream in (None, broken):
            rows, stdout, calls = sample(stream)
            self.assertEqual((stdout, calls), ('', 2))
            self.assertEqual([r['state'] for r in rows], ['CHECK_REQUIRED', 'PAID'])

    def failed_check(self, diagnostic):
        records = [dict(lockId=tid, state='CHECK_REQUIRED' if tid == BAD else 'PAID')
                   for tid in IDS]
        proc = SimpleNamespace(stdout='\n'.join(map(json.dumps, records)), stderr=diagnostic, returncode=0)
        captured = StringIO()
        with redirect_stdout(captured), self.assertRaises(AssertionError):
            watch_result(proc, 'confirmed', {BAD: 'PAID'}, {})
        self.assertNotIn(MARKER, captured.getvalue())
        return json.loads(captured.getvalue())

    def test_unexpected_status_reports_actual_value_and_diagnostic(self):
        err = StringIO()
        sample(err)
        result = self.failed_check(err.getvalue())
        self.assertFalse(result['unexpectedOutput'])
        self.assertEqual(result['states'], {BAD: 'CHECK_REQUIRED'})
        self.assertEqual(result['diagnostics'], [json.loads(err.getvalue())])
        # A status mismatch can occur without an exception. Never invent a cause.
        self.assertEqual(self.failed_check('')['diagnostics'], [])

    def test_unknown_stderr_rejected_without_echo(self):
        err = StringIO()
        sample(err)
        valid = json.loads(err.getvalue())
        for raw in (MARKER, json.dumps(dict(valid, error=MARKER)),
                    json.dumps(dict(valid, message=MARKER)), json.dumps(dict(valid, file='/' + MARKER))):
            result = self.failed_check(raw)
            self.assertTrue(result['unexpectedOutput'])
            self.assertEqual(result['diagnostics'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
