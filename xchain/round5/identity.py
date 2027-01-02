"""Closed lab identity checks. Independent paper records anchor the final digest."""
from getpass import getpass
from hashlib import sha256
import json
import os
import re
import stat
import sys

from ..round3.field.common import check

FIELDS = ('role','network','genesis','stamp','height','seal_sha256','observed')
MAX_BYTES = 2048
PREFIX = 'xchain-pq-v4/identity-pair/v1'


def fingerprint(value, name):
    check(isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value),
          f'{name}缺失或格式错误，须输入完整的 64 位小写十六进制指纹')
    return value


def compact(data):
    return json.dumps(data, ensure_ascii=True, separators=(',',':'), allow_nan=False).encode('ascii')


def attach(row):
    """Hash only the seven fields in fixed order, never the digest itself."""
    check(type(row) is dict and set(row)==set(FIELDS), '身份记录字段不全或存在多余字段，停止')
    data = {k:row[k] for k in FIELDS}
    return dict(**data, record_sha256=sha256(compact(data)).hexdigest())


def verified(path, role):
    """Read once. Enforce the exact on-disk encoding written by common.save()."""
    try:
        fd = os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise ValueError(f'{role} 机身份记录缺失或文件无效') from None
    with os.fdopen(fd,'rb') as src:
        check(stat.S_ISREG(os.fstat(fd).st_mode), f'{role} 机身份记录不是普通文件')
        raw = src.read(MAX_BYTES+1)
    check(0 < len(raw) <= MAX_BYTES,f'{role} 机身份记录文件大小无效')
    try:
        data = json.loads(raw.decode('ascii'))
        check(type(data) is dict and set(data)=={*FIELDS,'record_sha256'},
              f'{role} 机身份记录缺少指纹或字段不符，请重新导出')
        claimed = fingerprint(data.pop('record_sha256'),f'{role} 机附带记录指纹')
        actual = attach(data)
        digest = actual['record_sha256']
        check(claimed==digest,
              f'{role} 机记录指纹不一致，附带 {claimed}，重算 {digest}，停止联调')
        # Reject duplicate keys, reordered fields and encoding changes.
        check(raw == compact(actual)+b'\n',
              f'{role} 机记录编码与固定格式不一致，请核对原文件')
    except (UnicodeError,json.JSONDecodeError,RecursionError):
        raise ValueError(f'{role} 机身份记录编码无效，请核对原文件') from None
    return actual


def final_digest(a, b, seal, genesis):
    terms = [fingerprint(value,name) for value,name in zip(
        (a,b,seal,genesis), ('A 记录指纹','B 记录指纹','证明文件指纹','预期创世指纹'))]
    return sha256(('\n'.join([PREFIX,*terms])+'\n').encode('ascii')).hexdigest()


def prompt_pair():
    """Read from operators only. Never derive either comparison value from a local file."""
    check(sys.stdin.isatty(),'请两人携带各自独立抄录的最终指纹，在本机终端分别输入，禁止自动填入')
    try:
        return tuple(fingerprint(getpass(f'请{role}从独立记录输入最终指纹（不回显） '),
                                 f'{role}最终指纹') for role in ('甲','乙'))
    except EOFError:
        raise ValueError('未完成两人最终指纹录入，停止联调') from None


def verify_pair(expected, a, b, seal, genesis):
    check(isinstance(expected,(tuple,list)) and len(expected)==2,
          '缺少两人独立录入的最终指纹，停止联调')
    first, second = (fingerprint(value,person+'最终指纹') for person,value in zip(('甲','乙'),expected))
    check(first==second,f'两人最终指纹不同，甲 {first}，乙 {second}，停止联调')
    actual = final_digest(a,b,seal,genesis)
    check(actual==first,f'最终指纹不一致，两人记录 {first}，本机重算 {actual}，停止联调')
    return actual


def main():
    check(sys.stdin.isatty(),'请用本机终端从独立记录逐项录入')
    entries = []
    for name in ('A 记录指纹','B 记录指纹','证明文件指纹','预期创世指纹'):
        entries.append(fingerprint(input('手工输入'+name+' '),name))
    print('请独立记录最终指纹',final_digest(*entries))


if __name__ == '__main__':
    try:
        main()
    except (EOFError,ValueError) as exc:
        raise SystemExit(f'未完成指纹核对，停止联调。{exc}') from None
