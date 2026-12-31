"""Count actual loopback TCP handshakes, without stressing the port range."""
from http.client import HTTPConnection
import os
from pathlib import Path
from unittest.mock import patch
from xchain.review5.blocks import lab
from xchain.m3 import local
from xchain.round3.field import common
from xchain.review1.orders.__main__ import LocalRPC


def measure(root):
    results = {}
    create = lab.ports
    (port,) = create(1)
    with patch.object(lab, 'ports', return_value=[port]), lab.node(os.environ['DAEMON'], root) as rpc:
        head = rpc('getbestblockhash')
        for role, factory in [('index', lambda: local.LocalNode(root, port)),
                              ('seller', lambda: LocalRPC(root, port)),
                              ('fieldTransportFast', lambda: common.loopback(root, port, lab.CHAIN, lab.GENESIS)),
                              ('pool', lambda: common.loopback(root, port, lab.CHAIN, lab.GENESIS, mining=True))]:
            count = []
            connect = HTTPConnection.connect

            def counted(self):
                assert self.host == '127.0.0.1'
                connect(self)
                count.append(1)

            with patch.object(HTTPConnection, 'connect', counted):
                client = factory()
                for i in range(20):
                    assert client('getbestblockhash') == head
                if hasattr(client, 'close'):
                    client.close()
            results[role] = len(count)
    return results


if __name__ == '__main__':
    import json
    import sys
    print(json.dumps(measure(Path(sys.argv[1]))))
