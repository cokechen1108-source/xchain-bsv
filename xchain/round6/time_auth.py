"""One-use clock measurement authentication. Never persist the shared secret."""
from getpass import GetPassWarning, getpass
import hmac
import ipaddress
import re
import struct
import sys
import warnings

from ..round3.field.common import check

METHOD = 'xchain-pq-v4/clock/hmac-sha256/v1'
TAG_SIZE = 32
DENIED = '对时报文认证失败，停止启动。双方请使用新的临时密钥重新测量。'


def prompt():
    check(sys.stdin.isatty(), '请在隔离本机终端输入一次性对时密钥，禁止自动填入')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            value = getpass('从现场独立离线设备手工输入一次性对时密钥（64 位小写十六进制，不回显） ')
    except (EOFError, GetPassWarning):
        raise ValueError('无法安全读取对时密钥，停止测量') from None
    check(re.fullmatch('[a-f0-9]{64}', value), '一次性对时密钥格式错误')
    return bytearray.fromhex(value)


def context(a, b, port):
    return (METHOD.encode('ascii') + b'\0' + ipaddress.IPv4Address(a).packed
            + ipaddress.IPv4Address(b).packed + struct.pack('!H',port))


def frame(key, phase, transcript, body):
    check(len(key) == TAG_SIZE and len(phase) == 1, DENIED)
    # Each phase has a fixed wire length. The transcript includes the ordered
    # peer addresses and all preceding authenticated frame bodies.
    return body + hmac.digest(key,phase+transcript+body,'sha256')


def verify(key, phase, transcript, packet):
    body = packet[:-TAG_SIZE]
    check(hmac.compare_digest(frame(key, phase, transcript, body),packet), DENIED)
    return body
