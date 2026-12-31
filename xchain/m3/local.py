"""Loopback-only transport for a private M2 node. No node management methods."""
from ..m1.local_http import Loopback
from decimal import Decimal
from http.client import HTTPConnection
from pathlib import Path

from ..m2.sdk import network, genesis


class LocalNode:
    """Bounded local connections, each pinned to the selected test network."""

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
        self._transport = Loopback(HTTPConnection, rpc_port, lambda: self._credentials(), (network, genesis), 60)

    def _credentials(self):
        path = self._chain / '.cookie'
        if self._chain.is_symlink() or path.is_symlink() or not path.is_file():
            raise ConnectionError('local test node is not ready')
        return path.read_bytes().strip()

    def __call__(self, method, *params):
        if method not in self._methods:
            raise ValueError('method not available to XCAI')
        return self._transport.call(method, params, 240 if method == 'getblock' else 60, decimal=Decimal)

    def close(self):
        if hasattr(self, '_transport'):
            self._transport.close()
