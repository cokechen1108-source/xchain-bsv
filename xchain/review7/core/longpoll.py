"""Check the node HTTP timer with a normal complete, intentionally waiting template RPC."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from xchain.review5.blocks import check, lab, log, observed
from xchain.round3.field import common


def main():
    check(not lab.FIELD and lab.LOAD == '0' and lab.HOST == '127.0.0.1', 'fast chain only')
    path = Path(tempfile.mkdtemp(dir=os.environ['LAB'])).resolve()
    daemon = Path(os.environ['DAEMON']).resolve(strict=True)
    first, second, port, peer_port = lab.ports(4)
    sent = threading.Event()
    times = {}

    request = HTTPConnection.request

    def measured(connection, *args, **kwargs):
        request(connection, *args, **kwargs)
        # The producer on B uses the same HTTP class. Its RPCs must not reset the timer.
        if connection.port == port and not sent.is_set():
            times['sent'] = time.monotonic()
            sent.set()

    def wait_for_tip(rpc, watch):
        with patch.object(HTTPConnection, 'request', measured):
            result = rpc('getblocktemplate', {'longpollid': watch})
            times['received'] = time.monotonic()
            return result['previousblockhash']

    with closing(lab.Key()) as key, observed(daemon, path/'A', first, None, port, {}) as a, \
            observed(daemon, path/'B', second, first, peer_port, {}) as b:
        lab.EPOCH = int(time.time()) - 120*7
        for _ in range(6):
            parent = lab.mine(a, lab.keylock(key))
        lab.wait(lambda: b('getbestblockhash') == parent, 'peer sync')
        rpc = common.loopback(path/'A', port, lab.CHAIN, lab.GENESIS, mining=True)
        template = rpc('getblocktemplate')
        check(template['previousblockhash'] == parent, 'template parent')
        with ThreadPoolExecutor(max_workers=1) as worker:
            answer = worker.submit(wait_for_tip, rpc, template['longpollid'])
            check(sent.wait(5), 'request not sent')
            time.sleep(32)
            waiting = not answer.done()
            tip = lab.mine(b, lab.keylock(key))
            received = answer.result(timeout=25)
        elapsed = times['received'] - times['sent']
        check(waiting and received == tip and elapsed > 30, 'long poll not preserved')
        log('longpoll', binary=sha256(daemon.read_bytes()).hexdigest(),
            completeRequestToReply=elapsed, matchedTip=True, waitingAt32s=waiting)
    log('shutdown', stopped=True)


if __name__ == '__main__':
    main()
