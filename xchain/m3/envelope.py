"""Version 1. A single OP_FALSE OP_RETURN push, independent of consensus."""
import json
import re
import struct

from ..m2.sdk import sdk as pq

MARKER = b'XCAI'
DOMAIN = (pq.network + '/xcai/v1\0').encode('ascii') + bytes.fromhex(pq.genesis)[::-1]
HEADER = b'\x00\x6a\x4d'
LABEL = re.compile(r'[a-z][a-z0-9_.-]{0,63}', re.ASCII)
KEY = re.compile(r'[a-zA-Z][a-zA-Z0-9_.-]{0,63}', re.ASCII)
FIELDS = ('version', 'namespace', 'type', 'ref', 'content')
MAX_CONTENT = 8192
MAX_PUSH = 16384


def require(valid, error):
    if not valid:
        raise ValueError(error)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def _value(obj, depth=0):
    require(depth <= 8, 'content depth')
    if type(obj) is dict:
        for key, value in obj.items():
            require(type(key) is str and KEY.fullmatch(key), 'content key')
            _value(value, depth+1)
    elif type(obj) is list:
        for item in obj:
            _value(item, depth+1)
    elif type(obj) is int:
        require(abs(obj) <= 2**53-1, 'integer range')
    else:
        require(type(obj) is str and len(obj) <= MAX_CONTENT, 'content value')


def _unsigned(record):
    pq._fields(record, 'namespace', 'type', 'ref', 'content')
    for k in ('namespace', 'type'):
        require(type(record[k]) is str and LABEL.fullmatch(record[k]), 'label')
    if record['ref'] != '':
        pq._bytes(record['ref'], 32)
    obj = record['content']
    require(type(obj) is dict and obj, 'nonempty object required')
    _value(obj)
    require(len(canonical(obj)) <= MAX_CONTENT, 'content length')
    return dict(version=1, **record)


def _auth_bytes(first, txid, vout):
    return DOMAIN + pq._bytes(txid, 32)[::-1] + pq._u32(pq._number(vout, 0xfffffffe, 0)) + canonical(first)


def _validate(envelope):
    pq._fields(envelope, *FIELDS, 'auth')
    pq._number(envelope['version'], 1)
    first = _unsigned({k: envelope[k] for k in FIELDS[1:]})
    proof = envelope['auth']
    pq._fields(proof, 'publicKey', 'signature')
    pq._bytes(proof['publicKey'], 1312)
    pq._bytes(proof['signature'], 2420)
    return first


def seal(wallet, source, record):
    require(len(pq._input(source)) == 1 and wallet.address == source['address'], 'wrong owner')
    # Snapshot caller-owned nested data before signing.
    unsigned = json.loads(canonical(_unsigned(record)))
    proof = pq._sign(wallet, _auth_bytes(unsigned, source['txid'], source['vout']))
    return dict(unsigned, auth=proof)


class AuthorMismatch(ValueError):
    """A valid record signed by someone other than the first input owner."""


def authenticate(envelope, source_txid, vout, expected_author):
    first = _validate(envelope)
    msg = _auth_bytes(first, source_txid, vout)
    require(pq._verify(msg, envelope['auth']), 'bad identity signature')
    author = pq.public_address(envelope['auth']['publicKey'])
    if type(expected_author) is not str or author != expected_author:
        raise AuthorMismatch('identity does not match first input owner')
    return author


def encode_script(envelope):
    """Serialize a shaped envelope. Authentication additionally needs the input outpoint."""
    _validate(envelope)
    payload = MARKER + canonical(envelope)
    require(len(payload) <= MAX_PUSH, 'push length')
    return HEADER + struct.pack('<H', len(payload)) + payload


def parse_script(script, source_txid, vout, expected_author):
    require(type(script) is bytes and 9 < len(script) <= 5 + MAX_PUSH and
            script.startswith(HEADER) and script[5:9] == MARKER and
            int.from_bytes(script[3:5], 'little') == len(script)-5, 'invalid XCAI framing')
    try:
        data = json.loads(script[9:].decode('utf-8'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('invalid JSON') from exc
    # Exact bytes also exclude duplicate keys, trailing fields, alternate number
    # spellings and over-escaped Unicode accepted by permissive JSON parsers.
    require(encode_script(data) == script, 'noncanonical envelope')
    authenticate(data, source_txid, vout, expected_author)
    return data
