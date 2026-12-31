"""Loopback-only transport for a private M2 node. No node management methods."""
from base64 import b64encode
from decimal import Decimal
import errno
from http.client import HTTPConnection
import json
from pathlib import Path
import time

from ..m2.sdk import network


class LocalNode:
    """Open one loopback connection per request, read the ephemeral node cookie on demand."""

    _methods = frozenset({'getblockchaininfo', 'getblockhash', 'getblock', 'getbestblockhash',
                          'gettxout', 'sendrawtransaction'})

    def __init__(self, data_dir, rpc_port):
        folder = Path(data_dir)
        if not folder.is_absolute() or not folder.is_dir() or folder.is_symlink():
            raise ValueError('use the dedicated absolute path of the isolated node')
        if type(rpc_port) is not int or not 1 <= rpc_port <= 65535:
            raise ValueError('invalid local RPC port')
        self._chain = folder / network
        self._port = rpc_port

    def _credentials(self):
        path = self._chain / '.cookie'
        if self._chain.is_symlink() or path.is_symlink() or not path.is_file():
            raise ConnectionError('local test node is not ready')
        return path.read_bytes().strip()

    def __call__(self, method, *params):
        if method not in self._methods:
            raise ValueError('method not available to XCAI')
        auth = b64encode(self._credentials()).decode('ascii')
        # Only the full-block response can take minutes to arrive.
        timeout = 240 if method == 'getblock' else 60
        conn = HTTPConnection('127.0.0.1', self._port, timeout=timeout)
        try:
            if method == 'getblock':
                # Under loopback port pressure the OS can fail before a single
                # byte is sent. Never repeat a request or retry a response.
                deadline = time.monotonic() + 75
                while True:
                    try:
                        conn.connect()
                        break
                    except OSError as error:
                        if error.errno != errno.EADDRNOTAVAIL or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.25)
                if auth != b64encode(self._credentials()).decode('ascii'):
                    raise ConnectionError('local credentials changed during connect')
            body = json.dumps(dict(id=1, method=method, params=params), allow_nan=False)
            conn.request('POST', '/', body, {'Authorization':'Basic '+auth,
                                            'Content-Type':'application/json'})
            response = conn.getresponse()
            if response.status != 200:
                raise ConnectionError('local RPC %s returned HTTP %d' % (method,response.status))
            result = json.loads(response.read(), parse_float=Decimal)
            if result.get('id') != 1 or result.get('error') or 'result' not in result:
                raise ConnectionError('unexpected response from local RPC')
            return result['result']
        finally:
            conn.close()
