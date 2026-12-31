"""Authenticated snapshots for the isolated Python reward wallet, not browser exports."""
import ctypes as c
import json
import os
import re
import secrets

from ..m2 import sdk
from ..m2.sdk import _openssl as evp
from ..m2.sdk.sdk import _vault_key
from ..m3.chain import _transaction
from ..round3.field.common import check, light, private_folder

LIMIT = 96 * 1024 * 1024
LEGACY = '旧版备份仅含种子，无法恢复防重签记录。请改用带签字记录的最新完整备份。'
LEGACY_FOLDER = ('这是第三轮格式的现场钱包目录。本机 encrypted.json 仅含种子，缺少第四轮要求的防重复签字记录，'
                 '本程序不能打开。现场尚未正式建过钱包，请在新目录里新建钱包。旧目录请原样保留，'
                 '不要删除、不要修改，也不要尝试把它改成可签字状态。')
LEGACY_TRACES = ('发现 .reserved 或 .signed 文件，说明这个钱包可能签过字，需要人工核对。'
                 '这些文件不能当作完整的防重复签字记录使用。')
INVALID = '口令错误、网络不符或完整备份已损坏，请停止操作。'


def crypt(key, iv, purpose, data, encrypt):
    """Use the SDK's OpenSSL EVP AES-256-GCM bindings for a variable-length payload."""
    check(purpose in ('local', 'export') and len(key) == 32 and len(iv) == 12, INVALID)
    aad = f'xchain/field-wallet/3/{purpose}/{sdk.network}/{sdk.genesis}'.encode()
    size = len(data) if encrypt else len(data) - 16
    check(0 < size <= LIMIT, '完整备份大小异常，请停止操作。')
    buf, n, final = c.create_string_buffer(size+16), c.c_int(), c.c_int()
    tag = c.create_string_buffer(data[size:], 16)
    ctx = evp.cipher_new()
    evp.require(ctx)
    try:
        evp.require(evp.cipher_init(ctx, evp.aes256gcm(), None, key, iv, int(encrypt)) == 1)
        evp.require(evp.cipher_update(ctx, None, c.byref(n), aad, len(aad)) == 1)
        evp.require(evp.cipher_update(ctx, buf, c.byref(n), data, size) == 1 and n.value == size)
        if not encrypt:
            evp.require(evp.cipher_ctrl(ctx, evp.SET_TAG, 16, tag) == 1)
        check(evp.cipher_final(ctx, c.byref(buf, size), c.byref(final)) == 1 and final.value == 0,
              INVALID)
        if encrypt:
            evp.require(evp.cipher_ctrl(ctx, evp.GET_TAG, 16, tag) == 1)
            return buf.raw[:size] + tag.raw
        return buf.raw[:size]
    finally:
        c.memset(buf, 0, len(buf))
        evp.cipher_free(ctx)


def empty_header():
    return dict(kind='verified-empty-history', network=sdk.network, genesis=sdk.genesis, count=0)


def seal(payload, password, purpose, *, initial=False):
    # Inner SDK seed backup is never exported by itself. The outer authenticated
    # encryption binds it to every record, this genesis and the intended use.
    if initial:
        # Only the wallet export path may attest an initial, reservation-free
        # history after checking its local vault and independent checkpoint.
        check(purpose == 'export' and set(payload) - {'receiptCheck'} == {'seed','records'}
              and payload['records'] == {}, INVALID)
        payload = dict(payload, initial=empty_header())
    elif purpose == 'export':
        check(payload['records'], '尚无签字记录，请使用现场钱包的完整导出命令。')
    salt, iv = secrets.token_bytes(16), secrets.token_bytes(12)
    raw = json.dumps(payload, separators=(',', ':')).encode()
    encrypted = crypt(_vault_key(password, salt), iv, purpose, raw, True)
    return dict(version=4 if initial else 3, kind=purpose, salt=salt.hex(), iv=iv.hex(), ciphertext=encrypted.hex())


def read(path, password, purpose):
    private_folder(path.parent)
    check(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid()
          and not path.stat().st_mode & 0o077 and path.stat().st_size <= LIMIT*2+1024,
          '请核对本人钱包文件、大小和权限')
    obj = json.loads(path.read_text())
    check(isinstance(obj, dict), INVALID)
    if obj.get('version') == 1:
        if purpose == 'local':
            # Inspect only names. Never interpret old sidecars as verified history.
            traces = any(p.name.endswith(('.reserved', '.signed')) for p in path.parent.iterdir())
            raise ValueError(LEGACY_FOLDER + (LEGACY_TRACES if traces else ''))
        raise ValueError(LEGACY)
    check(set(obj) == {'version','kind','salt','iv','ciphertext'} and obj['kind'] == purpose
          and type(obj['version']) is int and obj['version'] in (3, 4), '请使用本机现场钱包导出的完整备份，不能直接导入内部快照。')
    salt, iv, encrypted = (bytes.fromhex(obj[k]) for k in ('salt','iv','ciphertext'))
    check(len(salt) == 16 and len(iv) == 12, INVALID)
    payload = json.loads(crypt(_vault_key(password, salt), iv, purpose, encrypted, False))
    check(type(payload) is dict and type(payload.get('records')) is dict, INVALID)
    rows = payload['records']
    if obj['version'] == 4:
        # The version outside the ciphertext is never sufficient on its own.
        header = payload.pop('initial', None)
        check(purpose == 'export' and not rows and header == empty_header()
              and type(header['count']) is int, INVALID)
    elif purpose == 'export':
        check(rows, LEGACY)
    if 'unverifiedInitial' in payload:
        check(purpose == 'local' and not rows and payload['unverifiedInitial'] is True, INVALID)
    if 'unverifiedRestore' in payload:
        check(purpose == 'local' and payload['unverifiedRestore'] is True, INVALID)
    if 'receiptCheck' in payload:
        check((purpose == 'export' or payload.get('unverifiedRestore')) and
              isinstance(payload['receiptCheck'], str) and
              re.fullmatch('[0-9a-f]{64}', payload['receiptCheck']), INVALID)
    check(set(payload) - {'unverifiedInitial','unverifiedRestore','receiptCheck'} == {'seed','records'}, INVALID)
    for previous, record in rows.items():
        tx = record['signed']
        raw = bytes.fromhex(tx['hex'])
        inputs, _ = _transaction(raw)
        source = record['quote']['source']
        check(len(inputs) == 1 and inputs[0][0][::-1].hex() == previous == source['txid']
              and source['vout'] == inputs[0][1] == 0 and light.txid(raw) == tx['txid'], INVALID)
    return payload
