"""Public-address-only recovery loop. Use Seller.watch with an in-memory wallet for signing."""
import argparse
from xchain.m1.local_http import Loopback
from decimal import Decimal
import http.client
import json
from pathlib import Path

from xchain.m2 import sdk
from .ledger import _private, require
from .seller import Seller
from .network import check_domain, network_option, FIELD_NAME


class LocalRPC:
    def __init__(self, datadir, port):
        check_domain()
        directory = Path(datadir).absolute()
        require(directory.resolve(strict=True) == directory and 1024 <= port <= 65535,
                '只允许隔离节点目录和非特权端口')
        _private(directory, True)
        self.cookie = directory / sdk.network / '.cookie'
        self.port = port
        self.field_rpc = None
        self._transport = Loopback(http.client.HTTPConnection, self.port, self._credentials,
                                   (sdk.network, sdk.genesis))
        if sdk.network == FIELD_NAME:
            from xchain.round3.field.common import loopback
            from xchain.round3.field.blocks import FieldBlocks
            self.field_rpc = FieldBlocks(directory, port,
                                         lambda: loopback(directory, port, sdk.network, sdk.genesis))

    def __call__(self, method, *args):
        require(method in ('getblockchaininfo', 'getblockhash', 'getbestblockhash',
                           'getblock', 'gettxout', 'getrawmempool', 'sendrawtransaction'),
                '卖家后台不允许该操作')
        if self.field_rpc is not None:
            return self.field_rpc(method,*args)
        return self._transport.call(method, args, 240 if method == 'getblock' else 10, decimal=Decimal)

    def _credentials(self):
        require(self.cookie.resolve(strict=True) == self.cookie, '节点凭据路径错误')
        _private(self.cookie)
        return self.cookie.read_bytes().strip()

    def close(self):
        if self.field_rpc is not None:
            self.field_rpc.close()
        if hasattr(self, '_transport'):
            self._transport.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--journal', type=Path, help='另存的独立防回退记录绝对路径')
    parser.add_argument('--receipt', type=Path, required=True, help='卖家另存的最新独立结账回执')
    parser.add_argument('--datadir', required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--address', required=True)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--interval', type=int, default=5)
    parser.add_argument('--pause', type=int, default=30, help='旧接口保留，每单按首次退款请求判断，旧单按 30')
    network_option(parser)
    args = parser.parse_args()
    check_domain(args.network)
    service = Seller(args.root, args.address, LocalRPC(args.datadir, args.port),
                     pause=args.pause, receipt=args.receipt, journal=args.journal)
    service.watch(lambda status: print(json.dumps(status, ensure_ascii=False), flush=True),
                  interval=args.interval, once=args.once)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('停止核账与重发，请人工核对网络、账本和最新独立结账回执，禁止重签。') from None
