"""Connection safety tests. No OS changes, artificial port pressure is injected before send."""
from concurrent.futures import ThreadPoolExecutor
import errno
import json
import threading
import time
from unittest.mock import Mock, patch

from xchain.m1.local_http import Loopback
from .count import measure


def run(base):
    counts = measure(base/'after')
    assert set(counts.values()) == {1}
    print(json.dumps(dict(handshakes=counts, queries=20)), flush=True)
    unavailable = OSError(errno.EADDRNOTAVAIL, 'fixture')
    auth, chain, genesis = [b'fixture'], ['fast'], ['expected']
    calls, created = [], []

    class Client:
        def __init__(self, host, port, *, timeout):
            assert (host, port) == ('127.0.0.1', 9901)
            self.sock = Mock()
            self.active = threading.Lock()
            created.append(self)

        def connect(self):
            if fail:
                raise fail.pop()

        def close(self):
            self.sock = None

        def request(self, verb, path, body, headers):
            assert self.sock and self.active.acquire(False)
            row = json.loads(body)
            name = row['method']
            calls.append(name)
            self.out = dict(getblockchaininfo=dict(chain=chain[0]), getblockhash=genesis[0]).get(
                name, row['params'])
            if fault[0] == 'send' and name == action:
                raise unavailable

        def getresponse(self):
            if fault[0] == 'reply' and calls[-1] == action:
                raise ConnectionResetError()
            time.sleep(.001)
            response = Mock(status=200)
            response.read.return_value = json.dumps(dict(id=1,result=self.out))
            self.active.release()
            return response

    def fresh():
        return Loopback(Client, 9901, lambda: auth[0], ('fast','expected'))

    def reject(op, sent):
        try:
            op()
        except (OSError,ValueError) as exc:
            assert exc.sent == sent
        else:
            raise AssertionError('failure swallowed')

    fail, fault = [], [None]
    with patch('xchain.m1.local_http.select.select', return_value=([], [], [])):
        for action in ('submitblock','sendrawtransaction'):
            for problem in ('send','reply'):
                fail.extend([unavailable]*2)
                calls.clear()
                fault[0] = problem
                with patch('xchain.m1.local_http.time.sleep'):
                    reject(lambda: fresh().call(action, [], 10), True)
                assert calls.count(action) == 1
        fault[0] = None
        calls.clear()
        with patch('xchain.m1.local_http.time.sleep') as sleep:
            fail.extend([unavailable]*301)
            reject(lambda: fresh().call(action, [], 10), False)
            assert not calls and sleep.call_count == 300
            fail.extend([unavailable]*2)
            assert fresh().call(action, [7], 10) == [7] and calls.count(action) == 1
        client = fresh()
        initial = len(created)
        with ThreadPoolExecutor(max_workers=12) as threads:
            rows = list(threads.map(lambda i:client.call('read',[i],10),range(80)))
        assert rows == [[i] for i in range(80)] and 1 <= len(created)-initial <= 4
        count = len(created)-initial
        chain[0] = 'wrong'
        reject(lambda:client.call(action, [], 10), False)
        chain[0] = 'fast'
        client.call('read', [1], 10)
        auth[0] = b'changed'
        reject(lambda:client.call(action, [], 10), False)
        assert all(c.sock is None for c in created[initial:])
        client = fresh()
        assert client.call('read', [9], 10) == [9]
        with patch('xchain.m1.local_http.select.select',return_value=([1],[],[])):
            old = created[-1]
            assert client.call('read', [8], 10) == [8] and old.sock is None
            chain[0] = 'wrong'
            reject(lambda:client.call(action, [], 10), False)
            chain[0] = 'fast'
            genesis[0] = 'wrong'
            reject(lambda:client.call(action, [], 10), False)
        with patch.object(client.slots,'get',side_effect=__import__('queue').Empty()):
            reject(lambda:client.call(action, [], 10), False)
        client.close()
        assert calls.count(action) == 1
    print(json.dumps(dict(concurrent=80, workers=12, sockets=count, pressureRecovered=2,
                          pressureLimit=301, ambiguousReplay=0, credentialChange='closed',
                          wrongChain='rejected', restart='revalidated')), flush=True)
