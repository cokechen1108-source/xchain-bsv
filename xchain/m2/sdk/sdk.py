"""Local xChain PQ transaction and signing SDK. No network I/O or implicit broadcasting."""
import hashlib
import ipaddress
import re
import secrets
import struct
from urllib.parse import urlsplit

if __package__:
    from . import _openssl
else:
    import _openssl

if __package__ and '.' in __package__:
    from ..pq_network import CHAIN as network, GENESIS as genesis
else:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pq_network import CHAIN as network, GENESIS as genesis
TX_DOMAIN = (network + '/v1\0').encode() + bytes.fromhex(genesis)[::-1]
WEB_DOMAIN = (network + '/web/v1\0').encode() + bytes.fromhex(genesis)[::-1]
SPLIT_DOMAIN = (network + '/proportional/v1\0').encode() + bytes.fromhex(genesis)[::-1]
VAULT_DOMAIN = (network + '/wallet/v1\0' + genesis).encode()
MAX_MONEY = 2_100_000_000_000_000


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _hash(data):
    return hashlib.sha256(data).digest()


def _double(data):
    return _hash(_hash(data))


def _bytes(value, size):
    _check(type(value) is str and len(value) == size*2 and re.fullmatch('[0-9a-f]+', value),
           '十六进制编码错误')
    return bytes.fromhex(value)


def _fields(obj, *names):
    _check(type(obj) is dict and obj.keys() == set(names), '字段缺失或多余')


def _number(value, maximum=MAX_MONEY, minimum=1):
    _check(type(value) is int and minimum <= value <= maximum, '数值不在允许范围')
    return value


# The prefix is presentation only. All network tags have a fixed six-byte width.
_PREFIX = {
    'xchain-pq-v4': 'xccl',
    'xchain-pq-fast-v4': 'xcft',
    'xchain-pq-load-v4': 'xcld',
}[network]


def _address(payload):
    body = _PREFIX + ('1:' if len(payload) == 64 else '2:') + payload
    return body + _hash(body.encode()).hex()[:8]


def public_address(public_key):
    return _address(_hash(b'\x01' + _bytes(public_key, 1312)).hex())


def members(account):
    _check(type(account) is str and len(account) in (78, 142), '收款目标必须是本链抗量子单签或有序双签地址')
    _check(account[:6] == _PREFIX + ('1:' if len(account) == 78 else '2:'),
           '地址不属于当前网络或使用旧前缀，请向收款人重新核对地址')
    payload = account[6:-8]
    _bytes(payload, len(payload)//2)
    _check(_address(payload) == account, '网络或地址校验码错误')
    if len(payload) == 64:
        return [account]
    a, b = payload[:64], payload[64:]
    _check(a < b, '双签公钥摘要必须互不相同、严格按升序排列')
    return [_address(a), _address(b)]


def read_legacy_address(account):
    """Authenticated history only. Never fall back to this when parsing a new payment."""
    _check(type(account) is str and len(account) in (78, 142) and
           account[:6] == ('xcpq1:' if len(account) == 78 else 'xcpq2:') and
           account[-8:] == _hash(account[:-8].encode('ascii')).hex()[:8], '旧记录地址无效')
    current = _address(account[6:-8])
    members(current)
    return current


def joint_address(a, b):
    _check(len(members(a)) == len(members(b)) == 1 and a != b, '需要两个不同的单签地址')
    return _address(''.join(sorted([a[6:-8], b[6:-8]])))


def lock_hex(account):
    parties = members(account)
    return ''.join('76a820' + addr[6:-8] + ('88ac' if i+1 == len(parties) else '88ad')
                   for i, addr in enumerate(parties))


class _Wallet:
    __slots__ = ('_seed', '_key')

    def __init__(self, seed):
        self._seed = bytearray(seed)
        self._key = _openssl.Key(seed)

    @property
    def public_key(self):
        return self._key.public.hex()

    @property
    def address(self):
        return public_address(self.public_key)

    def close(self):
        self._key.close()
        self._seed[:] = bytes(len(self._seed))
        self._seed.clear()

    def __reduce__(self):
        raise TypeError('请使用加密备份导出钱包')


def create_wallet():
    return _Wallet(secrets.token_bytes(32))


def destroy_wallet(wallet):
    wallet.close()


def _vault_key(password, salt):
    _check(type(password) is str and len(password) >= 12 and len(password.encode()) <= 1024,
           '备份口令至少 12 个字符，且不超过 1024 字节')
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000, dklen=32)


def backup_wallet(wallet, password):
    _check(len(wallet._seed) == 32, '请先解锁钱包')
    salt, iv = secrets.token_bytes(16), secrets.token_bytes(12)
    cipher = _openssl.vault(_vault_key(password, salt), iv, VAULT_DOMAIN,
                            bytes(wallet._seed), encrypt=True)
    return dict(network=network, version=1, salt=salt.hex(), iv=iv.hex(), ciphertext=cipher.hex())


def restore_wallet(data, password):
    _fields(data, 'network', 'version', 'salt', 'iv', 'ciphertext')
    _check(data['network'] == network and _number(data['version'], 1), '备份网络或版本不符')
    salt, iv, cipher = _bytes(data['salt'], 16), _bytes(data['iv'], 12), _bytes(data['ciphertext'], 48)
    return _Wallet(_openssl.vault(_vault_key(password, salt), iv, VAULT_DOMAIN, cipher, encrypt=False))


def _sign(wallet, message):
    return dict(publicKey=wallet.public_key, signature=wallet._key.sign(message).hex())


def _verify(message, proof):
    _fields(proof, 'publicKey', 'signature')
    return _openssl.verify(_bytes(proof['publicKey'], 1312), message, _bytes(proof['signature'], 2420))


def _u32(n):
    return struct.pack('<I', n)


def _web_bytes(origin, message):
    _check(type(origin) is str and len(origin) <= 255 and
           re.fullmatch(r'https?://[a-z0-9.-]+(:[0-9]+)?', origin), '网页来源错误')
    url = urlsplit(origin)
    host, port = url.hostname, url.port
    _check(host and (url.scheme == 'https' or host in ('127.0.0.1', 'localhost')) and
           all(re.fullmatch('[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?', label)
               for label in host.split('.')), '网页来源须使用规范化 HTTPS 或本机地址')
    if re.fullmatch(r'(?:[0-9]+|0x[0-9a-f]*)', host.split('.')[-1]):
        _check(str(ipaddress.IPv4Address(host)) == host, '非规范 IP')
    _check(port != 0 and port != (80 if url.scheme == 'http' else 443) and
           url.netloc == (host if port is None else f'{host}:{port}'), '端口错误')
    _check(type(message) is str and 0 < len(message.encode()) <= 16384, '消息长度错误')
    o, m = origin.encode(), message.encode()
    return WEB_DOMAIN + _u32(len(o)) + o + _u32(len(m)) + m


def sign_message(wallet, origin, message):
    return _sign(wallet, _web_bytes(origin, message))


def verify_message(origin, message, proof):
    try:
        return _verify(_web_bytes(origin, message), proof)
    except (TypeError, ValueError, RuntimeError, KeyError):
        return False


def _input(source):
    _fields(source, 'txid', 'vout', 'value', 'address')
    _bytes(source['txid'], 32)
    _number(source['vout'], 0xfffffffe, 0)
    _number(source['value'])
    return members(source['address'])


def _script(account):
    return bytes.fromhex(lock_hex(account))


def _price(source, targets, rate):
    return _cost(len(_input(source)), [len(_script(a)) for a in targets], rate)


def _fee(size, rate):
    _check(type(rate) is int and 1 <= rate <= 100_000_000, 'FEE_RATE')
    return (size*rate + 999)//1000


def _cost(owners, lengths, rate):
    size = 10 + 36 + 3 + 3740*owners + 4 + sum(9+n for n in lengths)
    return dict(bytes=size, rate=rate, fee=_fee(size, rate))


def _output_value(value):
    _number(value)
    _check(value >= 10, 'DUST')
    return value


def _plan(source, outputs, rate):
    for out in outputs:
        _fields(out, 'address', 'value')
        _output_value(out['value'])
        lock_hex(out['address'])
    return dict(network=network, source=source.copy(), outputs=outputs, rate=rate)


def payment(source, to, amount, rate):
    _check(len(_input(source)) == 1, '直付必须使用单签来源')
    members(to)
    return _pay(source, to, amount, rate, source['address'])


def _pay(source, to, amount, rate, change_address):
    outputs = [dict(address=to, value=_output_value(amount))]
    left = source['value'] - amount
    if left != _price(source, [to], rate)['fee']:
        change = left - _price(source, [to, change_address], rate)['fee']
        _check(change > 0, '余额不足以支付金额及手续费')
        outputs.append(dict(address=change_address, value=change))
    return _plan(source, outputs, rate)


def release(source, to, rate):
    who = _input(source)
    _check(len(who) == 2 and to in who, '放款地址须为双方之一')
    amount = _number(source['value'] - _price(source, [to], rate)['fee'])
    return _plan(source, [dict(address=to, value=amount)], rate)


def split(source, rate):
    who = _input(source)
    _check(len(who) == 2, '需要双方签名来源')
    net = source['value'] - _price(source, who, rate)['fee']
    first = _number(net//2)
    return _plan(source, [dict(address=who[0], value=first),
                          dict(address=who[1], value=net-first)], rate)


def proportional(source, buyer, seller_bps, rate):
    """One native transaction. Seller receives floor(net * bps / 10000), buyer gets the rest."""
    who = _input(source)
    _check(len(who) == 2 and buyer in who, '买家须为共签双方之一')
    _check(type(seller_bps) is int and 1 <= seller_bps <= 9999, '卖家比例须为 1 到 9999 的整数万分比')
    seller, = [owner for owner in who if owner != buyer]
    net = source['value'] - _price(source, who, rate)['fee']
    _check(net > 0, '余额不足以支付手续费')
    amount = net * seller_bps // 10000
    _check(amount >= 10 and net-amount >= 10, 'DUST')
    outputs = [dict(address=buyer, value=net-amount), dict(address=seller, value=amount)]
    return dict(_plan(source, outputs, rate), kind='proportional', buyer=buyer, sellerBps=seller_bps,
                version=1, sequence=0xffffffff, locktime=0)


def _refund_locktime(expected_height, margin):
    """Height locks must stay below LOCKTIME_THRESHOLD (timestamp interpretation)."""
    locktime = _number(expected_height, 499_999_999) + _number(margin, 499_999_999, 0) + 36
    _check(locktime < 500_000_000, '退款高度越界')
    return locktime


def refund(source, buyer, rate, expected_height, margin=6):
    locktime = _refund_locktime(expected_height, margin)
    return dict(release(source, buyer, rate), kind='refund', buyer=buyer,
                expectedHeight=expected_height, margin=margin, version=1,
                sequence=0xfffffffe, locktime=locktime)


def cumulative_quote(value, rate):
    """Inclusive seller net ranges for a joint lock. None means no such amount."""
    _number(value)
    one = len(_script(_address('00'*32)))
    full = value - _cost(2, [one], rate)['fee']
    high = value - _cost(2, [one, one], rate)['fee'] - 10
    low_gap = max(10, high + 1)
    return dict(withChange=[10, high] if high >= 10 else None,
                full=full if full >= 10 else None,
                gap=[low_gap, full-1] if low_gap < full else None)


def cumulative(source, seller, amount, rate):
    who = _input(source)
    _check(len(who) == 2 and seller in who, '卖家须为共签双方之一')
    buyer, = [a for a in who if a != seller]
    return dict(_pay(source, seller, amount, rate, buyer), kind='cumulative',
                seller=seller, version=1, sequence=0xffffffff, locktime=0)


def refund_window(plan, height, pause=30):
    quote(plan)
    _check(plan.get('kind') == 'refund', '需要退款计划')
    earliest = plan['locktime'] + 1
    remaining = earliest - _number(height, 0x7fffffff, 0)
    return dict(earliest=earliest, remaining=remaining, paused=remaining < _number(pause, 499_999_999))


def quote(plan):
    common = ('network', 'source', 'outputs', 'rate')
    _check(type(plan) is dict, '交易格式错误')
    if 'kind' in plan:
        by_kind = {'refund': ('buyer', 'expectedHeight', 'margin'),
                   'cumulative': ('seller',), 'proportional': ('buyer', 'sellerBps')}
        _check(type(plan['kind']) is str and plan['kind'] in by_kind, '未知交易计划')
        extra = by_kind[plan['kind']]
        _fields(plan, *common, 'kind', 'version', 'sequence', 'locktime', *extra)
        mismatch = '版本、输入标记或高度不匹配'
        try:
            _number(plan['version'], 1)
            _number(plan['sequence'], 0xffffffff)
            _number(plan['locktime'], 499_999_999, 0)
            if plan['kind'] == 'refund':
                _refund_locktime(plan['expectedHeight'], plan['margin'])
        except ValueError as error:
            raise ValueError(mismatch) from error
    else:
        _fields(plan, *common)
    source, outputs, rate = plan['source'], plan['outputs'], plan['rate']
    _check(plan['network'] == network and type(outputs) is list and len(outputs) in (1, 2),
           '交易网络或输出数量错误')
    for out in outputs:
        _fields(out, 'address', 'value')
        _output_value(out['value'])
    if plan.get('kind') == 'refund':
        wanted = refund(source, plan['buyer'], rate, plan['expectedHeight'], plan['margin'])
    elif plan.get('kind') == 'cumulative':
        wanted = cumulative(source, plan['seller'], outputs[0]['value'], rate)
    elif plan.get('kind') == 'proportional':
        wanted = proportional(source, plan['buyer'], plan['sellerBps'], rate)
    elif len(_input(source)) == 1:
        wanted = payment(source, outputs[0]['address'], outputs[0]['value'], rate)
    else:
        wanted = release(source, outputs[0]['address'], rate) if len(outputs) == 1 else split(source, rate)
    if 'kind' in plan:
        _check(all(wanted[k] == plan[k] for k in ('version', 'sequence', 'locktime')), mismatch)
    _check(wanted == plan, '收款、找零或手续费错误')
    return _price(source, [out['address'] for out in outputs], rate)


def _var(data):
    length = len(data)
    return (bytes([length]) if length < 253 else b'\xfd' + struct.pack('<H', length)) + data


def _tx(plan, unlock=None, *, wire_version=1):
    quote(plan)
    source, outputs = plan['source'], plan['outputs']
    prev = bytes.fromhex(source['txid'])[::-1] + _u32(source['vout'])
    pay = b''.join(struct.pack('<Q', o['value']) + _var(_script(o['address'])) for o in outputs)
    _check('kind' not in plan or wire_version == 1, '订单仅支持版本 1')
    version = _u32(wire_version)
    seq, locktime = _u32(plan.get('sequence', 0xffffffff)), _u32(plan.get('locktime', 0))
    if unlock is not None:
        return version + b'\x01' + prev + _var(unlock) + seq + bytes([len(outputs)]) + pay + locktime
    digest = _double(version + _double(prev) + _double(seq) + prev +
                     _var(_script(source['address'])) + struct.pack('<Q', source['value']) +
                     seq + _double(pay) + locktime + _u32(0x41))
    return TX_DOMAIN + digest


def _approval(plan, message, signature):
    # Different percentages may round to identical wire amounts. Bind each
    # approval to this exact native signature as well as the displayed terms.
    return (SPLIT_DOMAIN + _u32(plan['sellerBps']) + _u32(plan['rate']) +
            message + _bytes(signature, 2420))


def sign_plan(wallet, plan):
    message = _tx(plan)
    _check(wallet.address in members(plan['source']['address']), '钱包不是此输入的持钥人')
    proof = _sign(wallet, message)
    if plan.get('kind') == 'proportional':
        proof['approval'] = _sign(wallet, _approval(plan, message, proof['signature']))['signature']
    return proof


def verify_archived_payment(plan, old, share, transaction):
    """Read-only pre-round-six R8 single-payment verification. No signing or transmission."""
    try:
        fields = dict(old, source=dict(old['source'], address=read_legacy_address(old['source']['address'])),
                      outputs=[dict(o, address=read_legacy_address(o['address'])) for o in old['outputs']])
        if fields != plan or len(members(plan['source']['address'])) != 1:
            return False
        fees = quote(plan)
        if (public_address(share['publicKey']) != plan['source']['address'] or
                not _verify(_tx(plan, wire_version=2), share)):
            return False
        unlock = (_push(bytes.fromhex(share['signature']) + b'\x41') +
                  _push(b'\x01' + bytes.fromhex(share['publicKey'])))
        raw = _tx(plan, unlock, wire_version=2)
        return transaction == dict(hex=raw.hex(), txid=_double(raw)[::-1].hex(),
                                   fee=fees['fee'], bytes=len(raw))
    except (TypeError, ValueError, KeyError, RuntimeError):
        return False


def verify_share(plan, proof):
    try:
        if public_address(proof['publicKey']) not in members(plan['source']['address']):
            return False
        message = _tx(plan)
        if plan.get('kind') == 'proportional':
            _fields(proof, 'publicKey', 'signature', 'approval')
            terms = _approval(plan, message, proof['signature'])
            if not _verify(terms, dict(publicKey=proof['publicKey'], signature=proof['approval'])):
                return False
            proof = dict(publicKey=proof['publicKey'], signature=proof['signature'])
        return _verify(message, proof)
    except (TypeError, ValueError, KeyError, RuntimeError):
        return False


def _push(data):
    return b'\x4d' + struct.pack('<H', len(data)) + data


def combine(plan, shares):
    costs = quote(plan)
    who = members(plan['source']['address'])
    _check(type(shares) in (list, tuple) and len(shares) == len(who), '签名数量错误')
    pairs = {}
    for proof in shares:
        _check(verify_share(plan, proof), '签名不匹配')
        owner = public_address(proof['publicKey'])
        _check(owner not in pairs, '签名人重复')
        pairs[owner] = (_push(bytes.fromhex(proof['signature']) + b'\x41') +
                        _push(b'\x01' + bytes.fromhex(proof['publicKey'])))
    raw = _tx(plan, b''.join(pairs[account] for account in reversed(who)))
    _check(len(raw) == costs['bytes'], '签名后体积不匹配')
    return dict(hex=raw.hex(), txid=_double(raw)[::-1].hex(), fee=costs['fee'], bytes=len(raw))


def verify_transaction(plan, shares, transaction):
    """Rebuild every wire byte and verify both the signature set and stored receipt."""
    try:
        _fields(transaction, 'hex', 'txid', 'fee', 'bytes')
        _number(transaction['fee'])
        _number(transaction['bytes'])
        return transaction == combine(plan, shares)
    except (TypeError, ValueError, KeyError, RuntimeError):
        return False

# Off-chain notices have their own purpose and never reuse a transaction or website preimage.
_SELLER_NOTICES = {'freeze', 'refund-only'}
_BUYER_NOTICES = {'ack', 'higher', 'payment', 'split', 'refund-request', 'refund-ack', 'device'}


def order_digest(value):
    """Canonical hash of the strictly validated order/plan fields (ASCII, integer amounts)."""
    import json
    return _hash(json.dumps(value, sort_keys=True, ensure_ascii=False,
                            separators=(',', ':'), allow_nan=False).encode()).hex()


def _order_bytes(body, kind, source, buyer, seller):
    _fields(body, 'network', 'genesis', 'kind', 'lockId', 'buyer', 'seller', 'amount', 'item', 'reply', 'device')
    _check(kind in _SELLER_NOTICES | _BUYER_NOTICES and
           body['network'] == network and body['genesis'] == genesis and body['kind'] == kind and
           body['lockId'] == source['txid'] and body['buyer'] == buyer and body['seller'] == seller and
           source['vout'] == 0 and source['address'] == joint_address(buyer, seller), '订单身份不符')
    _input(source)
    priced = kind in ('freeze', 'ack', 'higher', 'payment', 'split')
    if priced:
        _number(body['amount'], source['value'], 10)
        _bytes(body['item'], 32)
    else:
        _number(body['amount'], 0, 0)
        _check(body['item'] == '', '通知包含无关交易')
    if kind in ('ack', 'higher', 'refund-ack') or (kind == 'refund-only' and body['reply'] != ''):
        _bytes(body['reply'], 32)
    else:
        _check(body['reply'] == '', '通知用途不符')
    _number(body['device'], 0 if kind in _SELLER_NOTICES else 2**53-1, 0)
    return ('xchain/order/v1/' + kind + '\0' + order_digest([body, source])).encode()


def order_message(wallet, kind, source, buyer, seller, *, amount=0, item='', reply='', device=0):
    body = dict(kind=kind, network=network, genesis=genesis, lockId=source['txid'], buyer=buyer,
                seller=seller, amount=amount, item=item, reply=reply, device=device)
    raw = _order_bytes(body, kind, source, buyer, seller)
    _check(wallet.address == (seller if kind in _SELLER_NOTICES else buyer), '订单签署人不符')
    return dict(body, proof=_sign(wallet, raw))


def verify_order_message(message, kind, source, buyer, seller):
    try:
        _check(type(message) is dict, '无效订单消息')
        body = message.copy()
        proof = body.pop('proof')
        return (_verify(_order_bytes(body, kind, source, buyer, seller), proof) and
                public_address(proof['publicKey']) == (seller if kind in _SELLER_NOTICES else buyer))
    except (ValueError, TypeError, RuntimeError, KeyError, OverflowError, AttributeError):
        return False
