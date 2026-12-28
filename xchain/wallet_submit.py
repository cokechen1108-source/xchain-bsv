"""Preview or submit one approved Chrome test payment to a loopback xchain-local-v2 node."""
import argparse
import base64
from decimal import Decimal
import http.client
import json
import os
from pathlib import Path
import stat
import sys

from pq import verify
from tx import NETWORK, GENESIS, Source, Tx, address, decode_address, p2pk, lock, txid

FEE = 1000


class Refused(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise Refused(message)


def private_file(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        s = os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 1 and
             not (s.st_mode & 0o077), '请使用仅当前用户可读写的节点标识和 cookie')
        value = f.read(limit + 1)
        need(len(value) <= limit, '节点文件异常')
        return value.strip()


def client(datadir, port):
    need(1024 <= port <= 65535, 'RPC 端口错误')
    data = datadir.resolve(strict=True)
    chain = data / NETWORK
    for folder in (data, chain):
        s = folder.lstat()
        need(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & 0o022, '节点目录不可用')
    need(private_file(data / ('.' + NETWORK), 128) == GENESIS.encode(), '节点目录标记不符')
    cookie = private_file(chain / '.cookie', 512)
    need(cookie.startswith(b'__cookie__:') and len(cookie) > 24, '无效 cookie')
    headers = {'Content-Type': 'application/json',
               'Authorization': 'Basic ' + base64.b64encode(cookie).decode('ascii')}

    def rpc(method, *args):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
        try:
            conn.request('POST', '/', json.dumps(dict(id=1, method=method, params=args)), headers)
            res = conn.getresponse()
            need(res.status == 200, '节点 RPC 失败')
            answer = json.loads(res.read(1048577), parse_float=Decimal)
            need(answer['id'] == 1 and answer['error'] is None, '节点响应异常')
            return answer['result']
        finally:
            conn.close()

    return rpc, chain


def check(rpc, raw, recipient, amount, expiry):
    # Single input, compact length + OP_PUSHDATA2 + version/mode/redeem size.
    # Rebuild the full wire below to reject any noncanonical field or extra output.
    need(3816 < len(raw) <= 4096 and 0 < amount <= 2**53-1 and 0 < expiry <= 0xffffffff, '交易或金额超出范围')
    pub, sig = raw[84:1396], raw[1396:3816]
    source = raw[5:37][::-1].hex()
    index = int.from_bytes(raw[37:41], 'little')
    target, redeem = decode_address(recipient), p2pk(pub)
    info = rpc('getblockchaininfo')
    need(info['chain'] == NETWORK and rpc('getblockhash', 0) == GENESIS, '网络或创世不符')
    need(info['blocks'] + 1 <= expiry, '下一块已超出到期高度')
    coin = rpc('gettxout', source, index, True)
    need(coin and coin['confirmations'] >= (100 if coin['coinbase'] else 1) and
         coin['bestblock'] == info['bestblockhash'], '来源不可用、未成熟、已花费或节点链头已变')
    need(coin['scriptPubKey']['hex'] == lock(redeem).hex(), '来源收款锁不符')
    value = Decimal(str(coin['value'])) * 100_000_000
    need(int(value) == value and amount + FEE <= value <= 2**53-1, '来源金额不符')
    change = int(value) - amount - FEE
    outputs = [(amount, target)]
    if change:
        outputs.append((change, lock(redeem)))
    tx = Tx([Source(source, index, int(value), redeem)], outputs, expiry)
    need(tx.wire([tx.witness(0, pub, sig)]) == raw, '收款、找零、费用、到期高度或格式不符')
    need(verify(pub, tx.message(), sig), '签字未通过')
    need(rpc('getbestblockhash') == info['bestblockhash'], '验签期间链头变化，请重新预览')
    return dict(network=NETWORK, height=info['blocks'], txid=txid(raw), source=f'{source}:{index}',
                source_value=int(value), recipient=recipient, amount=amount, fee=FEE, change=change,
                change_address=address(redeem) if change else None, expiry=expiry)


def process(rpc, chain, raw, recipient, amount, expiry, expected=None):
    report = check(rpc, raw, recipient, amount, expiry)
    # Reserve by input, not signature. Protect against a newly signed conflicting copy.
    record = chain / ('.wallet-submit-' + report['source'].replace(':', '-') + '.log')
    need(not os.path.lexists(record), '该来源已有提交记录，请核对节点回执，禁止重发')
    if expected is None:
        return dict(report, status='preview')
    need(expected == report['txid'], '确认编号与已签交易不符')
    try:
        fd = os.open(record, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise Refused('该来源已有提交记录，禁止重发') from None
    with os.fdopen(fd, 'w', encoding='ascii') as f:
        def persist(state):
            f.write(expected+' '+state+'\n')
            f.flush()
            os.fsync(f.fileno())
        persist('reserved')
        d = os.open(chain, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(d)
        finally:
            os.close(d)
        try:
            need(rpc('sendrawtransaction', raw.hex()) == expected, '回执不符')
            persist('accepted')
        except Exception:
            raise Refused('提交结果不确定。该来源已封锁，请按交易编号核实，禁止重发') from None
    return dict(report, status='accepted')


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name, typ in [('datadir',Path), ('port',int), ('file',Path), ('recipient',str), ('amount',int), ('expiry',int)]:
        p.add_argument('--'+name, type=typ, required=True)
    p.add_argument('--submit-txid', help='仅明确指定预览中已核对的交易编号时提交')
    a = p.parse_args()
    with os.fdopen(os.open(a.file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        need(stat.S_ISREG(os.fstat(f.fileno()).st_mode), '需要普通交易文件')
        data = f.read(8195)
    need(len(data) <= 8194, '文件超限')
    raw = bytes.fromhex(data.decode('ascii').strip())
    rpc, chain = client(a.datadir, a.port)
    print(json.dumps(process(rpc, chain, raw, a.recipient, a.amount, a.expiry, a.submit_txid), ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Refused as e:
        sys.exit(str(e))
    except Exception:
        sys.exit('文件、节点或回执异常。请核对本机状态，不要重发。')
