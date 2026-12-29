"""Synthetic UTC fixtures and short same-host exchanges. No real LAN or miner."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from queue import Queue
import secrets
import socket
import tempfile
import time
import unittest
from unittest.mock import patch

from . import clock

S = clock.NS
T = 1_790_000_000*S
A, B = '192.168.50.10/28', '192.168.50.11'
LOOP = '127.0.0.1'


class ClockTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.key = secrets.token_bytes(32)
        prompt=patch.object(clock.auth,'prompt',side_effect=lambda:bytearray(self.key))
        prompt.start()
        self.addCleanup(prompt.stop)

    def cli(self, action, name='clock-01.json', expect=0):
        record = self.root/name
        argv = ['clock',action,'--role','A','--pqlan',A,'--peer',B,'--record',str(record)]
        output = io.StringIO()
        with patch('sys.argv',argv), redirect_stderr(output), redirect_stdout(output):
            if expect:
                with self.assertRaises(SystemExit) as e:
                    clock.main()
                self.assertEqual(e.exception.code,expect)
            else:
                clock.main()
        return output.getvalue().strip()

    def test_absolute_error_budget(self):
        for delta in (0,1,-1,2,-2,3,-3):
            with self.subTest(seconds=delta):
                try:
                    row = clock.evaluate(T,T,T+delta*S,0,0)
                except ValueError as exc:
                    self.assertGreater(abs(delta),2)
                    self.assertIn('超过 2 秒',str(exc))
                    result = str(exc)
                else:
                    self.assertLessEqual(abs(delta),2)
                    self.assertEqual(row['b_minus_a_ns'],delta*S)
                    self.assertEqual(row['bound_ns'],0)
                    result='通过'
                print(json.dumps(dict(mock=True,delta_s=delta,bound_s=0,result=result),
                                 ensure_ascii=False),flush=True)
        for delta in (1,-1):
            with self.subTest(seconds=delta):
                row = clock.evaluate(T-S,T+S,T+delta*S,2*S,0)
                self.assertEqual(row['bound_ns'],S)
                self.assertEqual(row['b_minus_a_ns'],delta*S)
                # Inclusive up to exactly 2s. One extra ns must fail.
                with self.assertRaisesRegex(ValueError,'超过 2 秒'):
                    clock.evaluate(T-S,T+S,T+delta*S,2*S,1)
                with self.assertRaisesRegex(ValueError,'超过 2 秒'):
                    clock.evaluate(T-1,T+1,T+2*delta*S,2,0)
                print(json.dumps(dict(mock=True,delta_s=delta,bound_s=1,
                                      equal_limit=True,rejected_extra_ns=True)),flush=True)

    def test_untrusted_measurement_and_nonzero_exit(self):
        for dt,span,reason in [(0,6,'不可信'),(3,1,'超过 2 秒'),(-3,1,'超过 2 秒')]:
            with self.subTest(seconds=dt):
                def client(*_):
                    return clock.evaluate(T-span*S//2,T+span*S//2,T+dt*S,span*S,2)
                with patch.object(clock,'client',client):
                    out=self.cli('measure',expect=1)
                    self.assertIn(reason,out)
                    self.assertFalse((self.root/'clock-01.json').exists())
                    print(json.dumps(dict(mock=True,delta_s=dt,rtt_s=span,exit=1,
                                          result=out),ensure_ascii=False),flush=True)
        for w,m in ((1,3),(3,1),(-1,1)):
            with self.assertRaisesRegex(ValueError,'不可信'):
                clock.evaluate(T,T+w*S,T,m*S,1)

    def test_preflight_recomputes_and_requires_latest_attempt(self):
        path=self.root/'clock-01.json'
        fake=clock.evaluate(T-3,T,T+S,4,2)
        with patch.object(clock.time,'time_ns',return_value=T), patch.object(clock,'client',return_value=fake):
            out=self.cli('measure')
            self.assertTrue(all(k in out for k in ('通过','A UTC','B UTC','B 减 A','误差界','阈值 2 秒')))
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(self.cli('check'),out)
            original=path.read_text()
            path.write_text(json.dumps(dict(json.loads(original), bound_ns=0)))
            self.assertIn('不一致',self.cli('check',expect=1))
            path.write_text(original)
            with patch.object(clock.time,'time_ns',return_value=T+clock.EXPIRY):
                self.assertIn('已满 30 分钟',self.cli('check',expect=1))
            with patch.object(clock.time,'time_ns',return_value=T-1):
                self.assertIn('未来',self.cli('check',expect=1))
            with patch.object(clock,'client',side_effect=TimeoutError('超时')):
                self.assertIn('超时',self.cli('measure','clock-02.json',expect=1))
            self.assertIn('重新测量',self.cli('check',expect=1))
            self.assertIn('通过',self.cli('measure','clock-03.json'))
            self.assertIn('通过',self.cli('check','clock-03.json'))
            self.assertEqual(path.read_text(),original)
            self.assertIn('新记录',self.cli('measure','clock-03.json',expect=1))
            self.assertIn('重新测量',self.cli('check','clock-03.json',expect=1))
            print(json.dumps(dict(mock=True,record_checked=True,expired_rejected=True,
                                  failed_retry_blocks_old=True,retry_passed=True)),flush=True)

    def test_lan_bounds_before_network(self):
        self.assertEqual(clock.hosts(A,B),('192.168.50.10',B))
        self.assertEqual(clock.hosts('10.0.0.1/30','10.0.0.2'),('10.0.0.1','10.0.0.2'))
        for pair in [('127.0.0.1/24','127.0.0.2'),('0.0.0.0/28',B),('192.0.2.1/24',B),
                     ('10.0.0.0/24',B),('10.0.0.255/24',B),('10.0.0.1/23',B),('10.0.0.1/31',B),
                     (A,'example.invalid'),(A,'192.168.50.0'),(A,'192.168.50.15'),(A,'192.168.50.10'),
                     (A,'192.168.50.20'),(A,'192.0.2.1')]:
            with self.assertRaises(ValueError):
                clock.hosts(*pair)

    def test_one_shot_loopback_closed(self):
        port=0
        for attempt in (1, 2):
            end=time.monotonic()+clock.TIMEOUT
            ready=Queue()
            with ThreadPoolExecutor(max_workers=1) as io_pool:
                future=io_pool.submit(clock.server,LOOP,LOOP,port,end,self.key,ready.put)
                listening=ready.get(timeout=3)
                if attempt==2:
                    self.assertEqual(port,listening)
                port=listening
                a=clock.client(LOOP,LOOP,port,end,self.key)
                self.assertEqual(a,future.result(timeout=4))
            clock.confirm_closed(LOOP,port)
            self.assertLessEqual(abs(a['b_minus_a_ns'])+a['bound_ns'],clock.LIMIT)
            print(json.dumps(dict(same_host=True,temporary_port_closed=True,
                                  same_port_attempt=attempt,**a)),flush=True)

    def test_listener_closes_on_timeout(self):
        ready=Queue()
        with self.assertRaises(socket.timeout):
            clock.server(LOOP,LOOP,0,time.monotonic()+0.15,self.key,ready.put)
        clock.confirm_closed(LOOP,ready.get(timeout=1))


if __name__=='__main__':
    unittest.main()
