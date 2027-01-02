"""Clock message and handoff tests. Local loopback and simulated UTC only."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from queue import Queue
import secrets
import tempfile
import time
import unittest
from unittest.mock import patch

from ..round3.field.common import save
from ..round4 import field
from ..round5 import clock, identity
from . import time_auth as auth
from .time_wait import WAIT_NS, wait

LOOP = '127.0.0.1'
S = clock.NS
STAMP = 1_790_000_000


class ClockAuth(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_bytes(32)

    def test_authenticated_loopback(self):
        def run(key):
            end = time.monotonic()+clock.TIMEOUT
            ready = Queue()
            with ThreadPoolExecutor(max_workers=1) as pool:
                peer = pool.submit(clock.server,LOOP,LOOP,0,end,self.key,ready.put)
                port = ready.get(timeout=3)
                try:
                    outcome = clock.client(LOOP,LOOP,port,end,key)
                    self.assertEqual(outcome,peer.result(timeout=4))
                    return outcome
                finally:
                    clock.confirm_closed(LOOP,port)

        result = run(self.key)
        self.assertLessEqual(abs(result['b_minus_a_ns'])+result['bound_ns'],clock.LIMIT)
        original = clock.receive
        def changed(conn,size,end):
            raw = original(conn,size,end)
            if size == 48+auth.TAG_SIZE:
                return raw[:34]+bytes([raw[34]^1])+raw[35:]
            return raw
        with patch.object(clock,'receive',changed), self.assertRaisesRegex(ValueError,'认证失败'):
            run(self.key)
        print(json.dumps(dict(same_host=True,authenticated=True,tampered_reply_rejected=True,
                              port_closed=True,**result)),flush=True)

    def test_messages_bound_to_each_other_and_peers(self):
        first = auth.context('192.168.50.10','192.168.50.11',39661)
        second = auth.context('192.168.50.11','192.168.50.10',39661)
        for phase,size in zip((b'1',b'2',b'3',b'4'),(32,48,40,2)):
            body = secrets.token_bytes(size)
            packet = auth.frame(self.key,phase,first,body)
            self.assertEqual(auth.verify(self.key,phase,first,packet),body)
            for key,stage,transcript,received in (
                    (secrets.token_bytes(32),phase,first,packet),
                    (self.key,phase,second,packet),
                    (self.key,b'0',first,packet),
                    (self.key,phase,first,b'\0'*len(packet)),
                    (self.key,phase,first,packet[:-1]),
                    (self.key,phase,first,packet[:-1]+bytes([packet[-1]^1]))):
                with self.assertRaisesRegex(ValueError,'认证失败'):
                    auth.verify(key,stage,transcript,received)
            first+=body
            second+=body
        challenge = secrets.token_bytes(32)
        reply = auth.frame(self.key,b'2',first+challenge,bytes(48))
        with self.assertRaisesRegex(ValueError,'认证失败'):
            auth.verify(self.key,b'2',first+secrets.token_bytes(32),reply)
        print(json.dumps(dict(phases=4,wrong_key=True,swapped_peers=True,wrong_phase=True,
                              fabricated=True,truncated=True,altered=True,replay_rejected=True)),flush=True)

    def test_no_reuse_of_unauthenticated_measurement_or_secret(self):
        with patch('sys.stdin.isatty',return_value=False), self.assertRaisesRegex(ValueError,'终端'):
            auth.prompt()
        with patch('sys.stdin.isatty',return_value=True), patch.object(auth,'getpass',return_value=''), \
                self.assertRaisesRegex(ValueError,'格式'):
            auth.prompt()
        now=time.time_ns()
        record=dict(**clock.evaluate(now,now,now,0,1),role='A',port=clock.PORT,
                    pqlan='192.168.50.10/28',peer='192.168.50.11')
        with self.assertRaisesRegex(ValueError,'不一致'):
            clock.validate(record,'A',record['pqlan'],record['peer'])
        with tempfile.TemporaryDirectory() as tmp:
            args=clock.argparse.Namespace(record=Path(tmp).resolve()/'check.json',action='measure',
                                      role='A',pqlan=record['pqlan'],peer=record['peer'])
            temporary=bytearray(self.key)
            with patch.object(auth,'prompt',return_value=temporary), \
                    patch.object(clock,'client',side_effect=ValueError(auth.DENIED)), \
                    self.assertRaisesRegex(ValueError,'认证失败'):
                clock.run(args)
            self.assertEqual(temporary,bytearray(32))
            self.assertFalse(args.record.exists())
            self.assertTrue(all(self.key.hex() not in p.read_text() for p in args.record.parent.iterdir()))

    def test_synthetic_handoff_both_directions(self):
        now = STAMP*S+S//4
        for delta in (-3*S,-2*S,-3*S//2,0,3*S//2,2*S,3*S):
            with self.subTest(delta=delta), tempfile.TemporaryDirectory() as tmp:
                if abs(delta)>clock.LIMIT:
                    with self.assertRaisesRegex(ValueError,'超过 2 秒'):
                        clock.evaluate(now,now,now+delta,0,0)
                    print(json.dumps(dict(mock=True,b_minus_a_s=delta/S,rejected=True)),flush=True)
                    continue
                clock.evaluate(now,now,now+delta,0,0)
                # A writes proof; B exports its identity to A. Check the actual
                # age and identity readers with synthetic times and no proof of work.
                observed=(now+delta)//S
                file=Path(tmp).resolve()/'b.json'
                save(file,identity.attach(dict(role='B',network=field.light.CHAIN,observed=observed,
                    stamp=STAMP-20,height=0,genesis='1'*64,seal_sha256='a'*64)))
                if delta<0:
                    with patch.object(field.time,'time',return_value=(now+delta)/S), \
                            self.assertRaisesRegex(ValueError,'未来'):
                        field.check_time(STAMP,0)
                if delta>0:
                    with patch.object(field.time,'time',return_value=now/S), \
                            self.assertRaisesRegex(ValueError,'未来'):
                        field.read_snapshot(file,'B')
                with patch.object(field.time,'time',return_value=(now+delta+WAIT_NS)/S):
                    age=field.check_time(STAMP,0)
                with patch.object(field.time,'time',return_value=(now+WAIT_NS)/S):
                    self.assertEqual(field.read_snapshot(file,'B')['observed'],observed)
                print(json.dumps(dict(mock=True,b_minus_a_s=delta/S,wait_s=WAIT_NS/S,
                    proof_age_s=age,proof_time_valid=True,identity_valid=True,
                    real_proof=False)),flush=True)

    def test_actual_monotonic_wait(self):
        elapsed=wait()
        self.assertGreaterEqual(elapsed,4*S)
        print(json.dumps(dict(measured_wait_ns=elapsed)),flush=True)
