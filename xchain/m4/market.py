"""Public listing records for one application. No storage, delivery, signing or RPC."""
import re
from urllib.parse import urlsplit

from xchain.m2.sdk.sdk import MAX_MONEY
from xchain.m3.envelope import _unsigned, require
from xchain.m3.sdk import verify_record

NAMESPACE = 'xchain.market'
FIELDS = {'description', 'price', 'fingerprint', 'path', 'token'}


def _check(content):
    require(type(content) is dict and content.keys() == FIELDS, '挂单正文只允许五项')
    for key in FIELDS - {'price'}:
        require(type(content[key]) is str, '挂单文本格式不符')
    require(content['description'].strip(), '缺少描述')
    require(type(content['price']) is int and 10 <= content['price'] <= MAX_MONEY,
            '价格须为整数，最低收款额为 10，且不得超过总量')
    require(re.fullmatch(r'[0-9a-f]{64}', content['fingerprint']), '数据指纹格式不符')
    # Reject common credential-bearing links. Arbitrary text cannot be classified as safe.
    path = content['path']
    require(path.strip() and '?' not in path and '#' not in path and '@' not in urlsplit(path).netloc,
            '请使用不含账号、查询参数和片段的公开路径')


def listing(*, description, price, fingerprint, path, public_token=''):
    """Prepare a public, unsigned XCAI request. Never pass a buyer-specific token."""
    content = dict(description=description, price=price, fingerprint=fingerprint,
                   path=path, token=public_token)
    _check(content)
    request = dict(namespace=NAMESPACE, type='listing', ref='', content=content)
    _unsigned(request)  # Apply the existing XCAI encoding and size limits before signing.
    return request


def read_listing(source, envelope):
    """Check a seller's signed listing against a known source. Inclusion is checked separately."""
    require(verify_record(source, envelope), '挂单来源或签名不符')
    require(envelope['namespace'] == NAMESPACE and envelope['type'] == 'listing'
            and envelope['ref'] == '', '非本应用挂单')
    _check(envelope['content'])
    return envelope['content'].copy()
