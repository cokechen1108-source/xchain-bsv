"""Local-only order domain tests. The field RPC is a fixture, never a mined chain."""
from contextlib import redirect_stdout
from decimal import Decimal
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from xchain.m2 import sdk
from xchain.review1.orders.ledger import Ledger
from xchain.review1.orders.network import FIELD_NAME, check_domain
from xchain.review1.orders.seller import Seller
from xchain.review1.orders import check_messages as msgs
from xchain.review1.wallet import seller_console
from xchain.review1.wallet.relay import relay

PIN = 'XCHAIN_FIELD_GENESIS'
FIXTURE = f'{1:064x}'  # For an in-memory domain only. Never supplied as a seal.
BENCH = 'XCHAIN_BENCH8336'


def denied(fn, message):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc), str(exc)
    else:
        raise AssertionError('unexpected acceptance')


def log(case, **data):
    print(json.dumps(dict(case=case, **data), ensure_ascii=False), flush=True)


class Fixture:
    height = 600
    network = sdk.network
    genesis = sdk.genesis

    def __init__(self):
        self.coins = {}
        self.sent = []

    def __call__(self, method, *args):
        block = f'{self.height:064x}'
        if method == 'getblockchaininfo':
            return dict(chain=self.network, blocks=self.height, bestblockhash=block)
        if method == 'getblockhash':
            return self.genesis if not args[0] else f'{args[0]:064x}'
        if method == 'getbestblockhash':
            return block
        if method == 'getblock':
            height = int(args[0], 16)
            return dict(hash=args[0], height=height,
                        tx=[txid for (txid, _), (_, h) in self.coins.items() if h == height])
        if method == 'gettxout':
            item = self.coins.get(args[:2])
            if item is None:
                return None
            coin, height = item
            return dict(coinbase=False, confirmations=self.height-height+1, bestblock=block,
                        value=Decimal(coin['value'])/100000000,
                        scriptPubKey=dict(hex=sdk.lock_hex(coin['address'])))
        if method == 'sendrawtransaction':
            self.sent.append(args[0])
            return sha256(sha256(bytes.fromhex(args[0])).digest()).digest()[::-1].hex()
        if method == 'getrawmempool':
            return []
        raise AssertionError(method)


def console_init(rpc, root, receipt):
    args = ['console', '--network', FIELD_NAME, '--root', str(root), '--receipt', str(receipt),
            'init', '--data', str(root.parent), '--port', '39100']
    with patch.object(sys, 'argv', args), patch.object(sys.stdin, 'isatty', return_value=True), \
            patch.object(seller_console, 'getpass', return_value=secrets.token_hex(24)), \
            patch.object(seller_console, 'LocalRPC', return_value=rpc), redirect_stdout(io.StringIO()):
        seller_console.main()


def field_client(data):
    # Exercise the real order RPC client and field pinning without any network I/O.
    # Credentials and HTTP replies are synthetic. No OS-user isolation claim.
    from xchain.review1.orders.__main__ import LocalRPC
    from xchain.round3.field import common

    cookie = secrets.token_bytes(32)
    with patch.object(common, 'read_cookie', return_value=cookie) as credentials, \
            patch.object(common, 'HTTPConnection') as connection:
        def reply(result):
            response = Mock(status=200)
            response.read.return_value = json.dumps(dict(id=1, result=result)).encode()
            return response
        info = dict(chain=sdk.network)
        connection.return_value.getresponse.side_effect = [
            reply(dict(chain='other')), reply(info), reply('0'*64), reply(info), reply(sdk.genesis)]
        denied(lambda: LocalRPC(data, 39100), '指定测试网不一致')
        denied(lambda: LocalRPC(data, 39100), '本机创世指纹')
        client = LocalRPC(data, 39100)
        assert connection.call_count == 5
        assert all(call.args == ('127.0.0.1', 39100) for call in connection.call_args_list)
        credentials.return_value = secrets.token_bytes(32)
        denied(lambda: client('getblockchaininfo'), '凭据已变更')
        assert connection.call_count == 5
        log('fixture-field-client', onlyLoopback=True, refusedChangedCookie=True,
            deniedWrongChain=True, deniedWrongGenesis=True)


def simulate(root, receipt, buyer, seller):
    assert (sdk.network, sdk.genesis) == (FIELD_NAME, FIXTURE)
    check_domain(FIELD_NAME)
    field_client(root.parent)
    rpc = Fixture()
    for field, value in [('network', 'other'), ('genesis', f'{2:064x}')]:
        old = getattr(rpc, field)
        setattr(rpc, field, value)
        denied(lambda: Seller(root, seller, rpc, receipt=receipt), '节点网络或创世块不符')
        denied(lambda: console_init(rpc, root, receipt), '节点网络或创世块不符')
        denied(lambda: relay(rpc, {}, 'lock'), '节点网络或创世块不符')
        assert not root.exists() and not rpc.sent
        setattr(rpc, field, old)
        log('fixture-mismatch', field=field, denied=['seller', 'console', 'relay'])
    console_init(rpc, root.parent/'console', receipt.with_name('console.json'))
    Seller.initialize(root, receipt=receipt)
    service = Seller(root, seller, rpc, receipt=receipt)
    joint = sdk.joint_address(buyer.address, seller.address)
    for index in (1, 2):
        parent = dict(address=buyer.address, txid=f'{index+100:064x}', vout=0, value=2000000)
        rpc.coins[parent['txid'], 0] = parent, 550
        lock = sdk.payment(parent, joint, 1000000, 1000)
        share = sdk.sign_plan(buyer, lock)
        tx = sdk.combine(lock, [share])
        source = dict(lock['outputs'][0], txid=tx['txid'], vout=0)
        height = rpc.height+1
        plan = sdk.refund(source, buyer.address, 1000, height)
        refund = service.prepare(lock, plan, sdk.sign_plan(buyer, plan))
        pair = dict(lockPlan=lock, lockShare=share, transaction=tx, refund=refund, pause=30)
        assert relay(rpc, pair, 'lock') == tx['txid']
        del rpc.coins[parent['txid'], 0]
        rpc.coins[tx['txid'], 0] = source, height
        rpc.height = height + 5
        if index == 2:
            denied(lambda: relay(rpc, refund, 'refund'), '退款窗口')
            rpc.height = plan['locktime']
            assert relay(rpc, refund, 'refund') == refund['transaction']['txid']
            log('fixture-refund', prematureRejected=True, submittedToFixture=True)
            continue
        for amount in (20000, 50000):
            pay = sdk.cumulative(source, seller.address, amount, 1000)
            assert service.accept(pay, (share:=sdk.sign_plan(buyer, pay)), msgs.offer(buyer,pay,share))['highest'] == amount
        assert service.freeze(source)['phase'] == 'FROZEN'
        msgs.finish_freeze(service, source, buyer)
        first = service.checkout(source)
        assert first['state'] == 'SENT' and first['tip'] < first['deadline']
        restarted = Seller(root, seller.address, rpc, receipt=receipt)
        retried = restarted.tick(source)
        assert retried['claimId'] == first['claimId'] and retried['attempts'] == 2
        assert rpc.sent[-1] == rpc.sent[-2]
        del rpc.coins[tx['txid'], 0]
        rpc.height += 1
        rpc.coins[first['claimId'], 0] = pay['outputs'][0], rpc.height
        assert restarted.tick(source)['state'] == 'PAID'
        log('fixture-claim', consoleInit=True, lock=True, refundSigned=True, highest=first['highest'],
            early=True, retryIdentical=True, simulatedReceipt=True)


def fast(binary, tmp):
    from xchain.review1.orders.check_node import isolated
    from xchain.review1.orders.__main__ import LocalRPC

    pin = tmp/'outside'/'fast.json'
    root = tmp/'local'
    owner = sdk.public_address('02'*1312)
    with isolated(binary, tmp/'node') as (_, port):
        with patch.object(socket.socket, 'bind', side_effect=AssertionError('unexpected bind')) as bind, \
                patch.object(socket.socket, 'listen', side_effect=AssertionError('unexpected listen')) as listen:
            Seller.initialize(root, receipt=pin)
            rpc = LocalRPC(tmp/'node', port)
            service = Seller(root, owner, rpc, receipt=pin)
            service.watch(lambda _: None, once=True)
            assert service._tip()[0] >= 0
            assert bind.call_count == listen.call_count == 0
            log('real-fast-watcher', bind=0, listen=0, node=rpc('getblockchaininfo')['chain'])


def main():
    assert sdk.network == 'xchain-pq-fast-v4'
    binary = Path(os.environ['DAEMON']).resolve(strict=True)
    with TemporaryDirectory() as temp:
        tmp = Path(temp).resolve()
        outside = tmp/'outside'
        outside.mkdir(mode=0o700)
        data = tmp/'field'
        data.mkdir(mode=0o700)
        refused = subprocess.run([binary, '-xchainpq=1', '-datadir='+str(data), '-rpcport=39100',
                                  '-pqexpected='+FIXTURE], cwd=tmp, env=dict(HOME=str(tmp)),
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10, text=True)
        reason = 'Closed PQ v4 requires a mined -pqgenesis seal'
        assert refused.returncode and reason in refused.stdout, refused.stdout[:120]
        log('real-field-preflight', reason=reason, endToEnd='没有数据', exit=refused.returncode)
        fast(binary, tmp)
        for name, overrides, reason in [
            ('missing', {}, '订单工具与所选网络不一致'),
            ('malformed', {PIN: 'bad'}, '已核实的封闭网创世块哈希'),
            ('zero', {PIN: '0'*64}, '已核实的封闭网创世块哈希'),
            ('over-target', {PIN: 'f'*64}, '已核实的封闭网创世块哈希'),
            ('load', {BENCH: '1'}, '禁止压测网'),
            ('mixed', {BENCH: '1', PIN: FIXTURE}, '不能混用')]:
            proc = subprocess.run([sys.executable, '-B', '-c',
                                   'from xchain.review1.orders.network import check_domain; '
                                   'check_domain("xchain-pq-v4")'],
                                  env={**os.environ, **overrides}, text=True, capture_output=True)
            assert proc.returncode and reason in proc.stderr, name
            log('rejected-domain', input=name)
        denied(lambda: check_domain('other'), '未知网络')
        log('rejected-domain', input='other')
        subprocess.run([sys.executable, '-B', '-m', 'xchain.review2.field.check', 'fixture', str(tmp)],
                       env={**os.environ, PIN: FIXTURE}, check=True)
        denied(lambda: Ledger(tmp/'ledger', receipt=outside/'latest.json'), '账本网络不匹配')
        log('rejected-ledger', mismatch='network')
        subprocess.run([sys.executable, '-B', '-m', 'xchain.review2.field.check', 'different', str(tmp)],
                       env={**os.environ, PIN: f'{2:064x}'}, check=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    if len(sys.argv) == 1:
        main()
    else:
        base = Path(sys.argv[2])
        ledger, proof = base/'ledger', base/'outside'/'latest.json'
        if sys.argv[1] == 'fixture':
            a, b = sdk.create_wallet(), sdk.create_wallet()
            try:
                simulate(ledger, proof, a, b)
            finally:
                sdk.destroy_wallet(a)
                sdk.destroy_wallet(b)
        elif sys.argv[1] == 'different':
            denied(lambda: Ledger(ledger, receipt=proof), '账本网络不匹配')
            log('rejected-ledger', mismatch='genesis')
        else:
            raise ValueError('unexpected test mode')
