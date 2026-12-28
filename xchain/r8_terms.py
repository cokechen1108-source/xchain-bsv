"""Single pricing policy for the isolated sale service and both node adapters."""
import json
import re
from pq import verify
from tx import GENESIS

FEE = 1000


def validate_price(p):
    amount, payouts = p.get('amount'), p.get('payouts')
    if (type(amount) is not int or not 10000 <= amount <= 100000000 or
            not isinstance(payouts, list) or len(payouts) != 2 or
            not all(type(v) is int and v > 0 for v in payouts) or
            sum(payouts) != amount or payouts[1] * 2 > amount or
            type(p.get('fee', FEE)) is not int or p.get('fee', FEE) != FEE):
        raise ValueError('invalid local price, fee or settlement split')
    return amount, payouts[0], payouts[1]


def approval_bytes(listing, buyer=None, proof=None):
    # Same signed array as the wallet. Only integers and lowercase hex are accepted.
    action = 'publish' if buyer is None else 'authorize'
    words = [listing['fileHash'], listing['order']]
    keys = [listing[k] for k in ('sellerKey', 'payeeKey', 'platformKey')]
    if buyer is not None:
        words.extend([proof['packageHash'], proof['secretHash']])
        keys.append(buyer['buyerKey'])
    if (not all(isinstance(v, str) and re.fullmatch('[a-f0-9]{64}', v) for v in words) or
            not all(isinstance(v, str) and re.fullmatch('[a-f0-9]{2624}', v) for v in keys) or
            len(set(keys)) != len(keys)):
        raise ValueError('invalid order fields')
    payload = ['xchain-local-v2/offer/1', GENESIS, action, *words, *keys,
               *validate_price(listing), FEE, 6, 36, 37]
    return json.dumps(payload, separators=(',', ':')).encode('ascii')


def check_approval(listing, signature, buyer=None, proof=None):
    message = approval_bytes(listing, buyer, proof)
    if (not isinstance(signature, str) or not re.fullmatch('[a-f0-9]{4840}', signature) or
            not verify(bytes.fromhex(listing['payeeKey']), message, bytes.fromhex(signature))):
        raise ValueError('invalid signed sale terms')
