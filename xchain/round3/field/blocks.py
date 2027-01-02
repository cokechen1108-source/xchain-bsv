"""Only bulk reads use the index transport. Ordinary calls retain the field gate."""
from hmac import compare_digest

from ...m2 import sdk
from ...m3.local import LocalNode
from . import common


class FieldBlocks(LocalNode):
    def __init__(self, data, port, connect):
        super().__init__(data, port)
        self._data = data
        # Bind the bulk reader to the same credential across the full field handshake.
        self._pin = common.read_cookie(data, sdk.network)
        self._ordinary = connect()
        self._credentials()

    def close(self):
        super().close()
        self._ordinary.close()

    def _credentials(self):
        value = common.read_cookie(self._data, sdk.network)
        common.check(compare_digest(value, self._pin), '节点凭据已变更，请重新启动本地工具')
        return value

    def __call__(self, method, *params):
        if method == 'getblock':
            return super().__call__(method, *params)
        return self._ordinary(method, *params)
