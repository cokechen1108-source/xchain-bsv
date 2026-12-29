"""Select a fixed, isolated signing context once per local process."""
import os
import re

FAST_NAME = 'xchain-pq-fast-v3'
FAST_HASH = '12c005dcf35279c1142671e6d71ea8401604b4891f470848478647ed33d47f58'
LOAD_NAME = 'xchain-pq-load-v3'
LOAD_HASH = '1845a3b9de88546f9de0b5a4c91d906cba9782be2eaf68f81e34c37dbc9f828f'
FIELD_BITS = 0x1a0290ef
FIELD = 'XCHAIN_FIELD_GENESIS' in os.environ
LOAD = os.environ.get('XCHAIN_BENCH8336', '0')
if LOAD not in ('0', '1') or (FIELD and LOAD != '0'):
    raise ValueError('不能混用封闭调难网与回环压测网')
if FIELD:
    CHAIN, GENESIS = 'xchain-pq-v3', os.environ['XCHAIN_FIELD_GENESIS']
    if not (re.fullmatch('[0-9a-f]{64}', GENESIS) and
            0 < int(GENESIS, 16) <= (FIELD_BITS & 0x7fffff) << (8*((FIELD_BITS >> 24)-3))):
        raise ValueError('请提供已核实的封闭网创世块哈希')
elif LOAD == '1':
    CHAIN, GENESIS = LOAD_NAME, LOAD_HASH
else:
    CHAIN, GENESIS = FAST_NAME, FAST_HASH
BITS = FIELD_BITS if FIELD else 0x201fffff
POW_LIMIT = ((FIELD_BITS & 0x7fffff) << (8*((FIELD_BITS >> 24)-3)+4)) if FIELD else (1 << 253)-1
