"""Loopback software miner, real pool, synthetic node. No field network."""
from contextlib import redirect_stderr
import io
import json
import socket
import unittest
from unittest.mock import patch

from xchain.m2.mining import stratum
from xchain.m2.mining.stratum_miner import Miner
from xchain.review8.core.pool import Lab, PAY, disconnect
from xchain.round3.field.pool import guarded_mining_rpc


class PoolEOFTests(unittest.TestCase):
    def session(self, case):
        self.assertFalse(stratum.FIELD)
        lab, log = Lab(), io.StringIO()
        rpc = guarded_mining_rpc(lab, lab.now)
        worker = 'lab.worker'
        original = stratum.Session.send
        build = stratum.Work.build
        skipped = False

        def template(*args):
            nonlocal skipped
            if 'submitblock' in lab.calls and (case == 'no_job' or (case == 'late_job' and not skipped)):
                skipped = True
                return None  # The tip changed while assembling the next job.
            return build(*args)

        def send(session, packet):
            if (case == 'broken_notify' and 'submitblock' in lab.calls
                    and packet.get('method') == 'mining.notify'):
                session.step('reply', True)
                raise BrokenPipeError(lab.secret)
            original(session, packet)

        with redirect_stderr(log), patch.object(stratum.Session, 'send', send), \
                patch.object(stratum.Work, 'build', template), \
                stratum.serve(rpc, PAY, worker, lab.secret) as (_, port):
            with Miner(port, worker) as miner:
                miner.socket.settimeout(4)
                miner.login(lab.secret)
                if case == 'share':
                    miner.submit(miner.solve('share'))
                elif case != 'login':
                    solution = miner.solve()
                    miner.submit(solution)
                    if case not in ('broken_notify', 'no_job'):
                        self.assertEqual(miner.receive()['method'], 'mining.notify')
                        self.assertNotEqual(miner.job[0], solution.args[1])
                    if case == 'partial':
                        miner.socket.sendall(b'{"id":')
                    if case == 'rejected':
                        # Reject a new request rather than resending the block.
                        miner.request('mining.submit', [], expect=20)
                if case != 'broken_notify':
                    miner.socket.shutdown(socket.SHUT_WR)
                self.assertEqual(miner.reader.read(1), b'')
        self.assertEqual(lab.calls.count('submitblock'), int(case not in ('login', 'share')))
        self.assertFalse(lab.secret in log.getvalue() or worker in log.getvalue())
        self.assertEqual(skipped, case in ('late_job', 'no_job'))
        return json.loads(log.getvalue())

    def test_peer_eof_after_block_reply_and_next_job(self):
        event = self.session('block')
        self.assertEqual(event['kind'], 'disconnect')
        self.assertEqual(event['stage'], 'miner_disconnect')
        self.assertEqual(event['error'], 'EOFError')
        self.assertIs(event['started_sending'], False)
        self.assertEqual(event['eof_context'], 'block_reply_and_next_job_sent')

    def test_wait_for_actual_notify_when_template_changes(self):
        self.assertNotIn('eof_context', self.session('no_job'))
        self.assertEqual(self.session('late_job')['eof_context'], 'block_reply_and_next_job_sent')

    def test_login_share_or_new_request_not_tagged(self):
        for case in ('login', 'share', 'rejected', 'partial'):
            with self.subTest(case=case):
                event = self.session(case)
                self.assertEqual(event['error'], 'EOFError')
                self.assertEqual(event['stage'], 'malformed' if case == 'partial' else 'miner_disconnect')
                self.assertNotIn('eof_context', event)

    def test_next_job_write_failure_is_not_peer_eof(self):
        event = self.session('broken_notify')
        self.assertEqual(event['stage'], 'reply')
        self.assertEqual(event['error'], 'BrokenPipeError')
        self.assertNotIn('eof_context', event)

    def test_rpc_timeout_or_reply_failure_remains_visible_without_retry(self):
        for stage in ('proposal', 'submit', 'confirm_tip', 'reply'):
            with self.subTest(stage=stage):
                row = disconnect(stage)
                self.assertEqual(row['submitted'], int(stage != 'proposal'))
                event = row['event']
                self.assertEqual(event['stage'], stage)
                self.assertEqual(event['error'], 'BrokenPipeError' if stage == 'reply' else 'TimeoutError')
                self.assertNotIn('eof_context', event)


if __name__ == '__main__':
    unittest.main()
