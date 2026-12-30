"""Append-only xchain.credit statements over already authenticated XCAI records.

An index constructs State in active-chain order. The payment lookup is local
confirmed chain data, never a claim supplied inside an envelope.
"""
import re

from ..m2 import sdk

NAMESPACE = 'xchain.credit'


def _require(valid, reason):
    if not valid:
        raise ValueError(reason)


def _hash(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _identity(value):
    return type(value) is str and len(sdk.members(value)) == 1


# Each predecessor identifies the required type of the referenced transaction.
# The empty reference is reserved for records without a predecessor.
_SCHEMA = {
    'identity': ('', {'profile_hash': _hash}),
    'link': ('', {'other': _identity}),
    'accept_link': ('link', {'accept': lambda x: type(x) is int and x == 1}),
    'promise': ('', {'buyer': _identity, 'data_hash': _hash,
                     'amount': lambda x: type(x) is int and 0 < x <= 2_100_000_000_000_000}),
    'paid': ('promise', {'payment_txid': _hash,
                         'vout': lambda x: type(x) is int and 0 <= x <= 0xfffffffe}),
    'deliver': ('paid', {'data_hash': _hash}),
    'honest': ('deliver', {'evidence_hash': _hash}),
    'fraud': ('paid', {'evidence_hash': _hash}),
}


def _validate(kind, ref, content):
    _require(type(kind) is str and kind in _SCHEMA, 'credit-type')
    previous, fields = _SCHEMA[kind]
    _require(_hash(ref) if previous else ref == '', 'credit-ref')
    _require(type(content) is dict and content.keys() == fields.keys(), 'credit-fields')
    for key, check in fields.items():
        _require(check(content[key]), 'credit-' + key)
    return previous


def _record(kind, ref='', **content):
    _validate(kind, ref, content)
    return dict(namespace=NAMESPACE, type=kind, ref=ref, content=content)


def identity(profile_hash):
    return _record('identity', profile_hash=profile_hash)


def link(other):
    return _record('link', other=other)


def accept_link(request_txid):
    return _record('accept_link', request_txid, accept=1)


def promise(buyer, data_hash, amount):
    return _record('promise', buyer=buyer, data_hash=data_hash, amount=amount)


def paid(promise_txid, payment_txid, vout=0):
    return _record('paid', promise_txid, payment_txid=payment_txid, vout=vout)


def deliver(paid_txid, data_hash):
    return _record('deliver', paid_txid, data_hash=data_hash)


def honest(deliver_txid, evidence_hash):
    return _record('honest', deliver_txid, evidence_hash=evidence_hash)


def fraud(paid_txid, evidence_hash):
    return _record('fraud', paid_txid, evidence_hash=evidence_hash)


def _position(output):
    _require(type(output) is dict, 'credit-missing-output')
    pos = output.get('position')
    _require(type(pos) is list and len(pos) == 2 and
             all(type(i) is int and i >= 0 for i in pos), 'credit-position')
    return pos


class State:
    """Derived credit facts on one branch. Discard and replay after a rollback."""

    def __init__(self):
        self._events = {}
        self._profiles = {}
        self._requests = set()
        self._accepted = set()
        self._payments = set()
        self._funded = set()
        self._delivered = set()
        self._reviewed = set()

    def _derive(self, txid, author, kind, ref, data, lookup):
        previous = _validate(kind, ref, data)
        if kind == 'identity':
            _require(self._profiles.get(author) != data['profile_hash'], 'credit-same-profile')
            return dict(profile_hash=data['profile_hash']), [author]
        _require(author in self._profiles, 'credit-unregistered')
        if kind == 'link':
            other = data['other']
            _require(other in self._profiles and other != author, 'credit-link-target')
            _require((author, other) not in self._requests, 'credit-repeat-link')
            _require(tuple(sorted((author, other))) not in self._accepted, 'credit-already-linked')
            return dict(requester=author, other=other, confirmed=False), [author, other]
        if kind == 'promise':
            buyer = data['buyer']
            _require(buyer in self._profiles and buyer != author, 'credit-buyer')
            return dict(data, seller=author, promise_txid=txid), [author, buyer]

        parent, facts = self._events.get(ref, (None, None))
        _require(parent == previous, 'credit-unknown-predecessor')
        if kind == 'accept_link':
            _require(author == facts['other'], 'credit-wrong-invitee')
            parties = [facts['requester'], author]
            _require(tuple(sorted(parties)) not in self._accepted, 'credit-already-linked')
            return dict(facts, confirmed=True), parties

        buyer, seller = facts['buyer'], facts['seller']
        _require(author == (seller if kind == 'deliver' else buyer), 'credit-wrong-signer')
        if kind == 'paid':
            payment = data['payment_txid'], data['vout']
            _require(payment not in self._payments and ref not in self._funded,
                     'credit-repeat-payment')
            out = lookup(*payment)
            _require(_position(lookup(ref, 0)) < _position(out) < _position(lookup(txid, 0)),
                     'credit-payment-order')
            joint = out.get('payer') == sdk.joint_address(buyer, seller)
            _require((out.get('payer') == buyer or joint) and out.get('payee') == seller and
                     type(out.get('value')) is int and out['value'] > 0,
                     'credit-payment-mismatch')
            result = dict(facts, paid_txid=txid, **data)
            settled = out.get('settlement') if joint else None
            if settled:
                _require(settled['kind'] in ('full', 'partial') and data['vout'] == 0 and
                         (settled['buyer'], settled['seller']) == (buyer, seller) and
                         settled['seller_amount'] == out['value'], 'credit-settlement')
                result.update(amount=out['value'], promised_amount=facts['amount'],
                              amount_mismatch=out['value'] != facts['amount'],
                              settlement_kind=settled['kind'], lock_txid=settled['lock_txid'],
                              lock_vout=settled['lock_vout'])
            else:
                _require(out['value'] == facts['amount'], 'credit-payment-mismatch')
            if joint:
                result['joint_address'] = out['payer']
            return result, [buyer, seller]
        if kind == 'deliver':
            _require(ref not in self._delivered, 'credit-repeat-delivery')
            _require(data['data_hash'] == facts['data_hash'], 'credit-wrong-delivery-hash')
            return dict(facts, delivery_txid=txid), [buyer, seller]

        # The two remaining types are buyer statements, never a factual verdict.
        _require(facts['paid_txid'] not in self._reviewed, 'credit-repeat-review')
        return dict(facts, reviewer=buyer, subject=seller, **data), [buyer, seller]

    def apply(self, txid, author, kind, ref, content, lookup):
        """Accept one verified record or raise ValueError without changing state.

        lookup(txid, vout) must provide a confirmed output with a single-key
        payee, a direct or joint payer, value and [height, transaction_index]
        position, or None. The payer of a release is the actual joint address.
        An unspent-only view cannot serve as the source of historical payments.
        """
        _require(_hash(txid) and txid not in self._events, 'credit-event-id')
        _require(_identity(author), 'credit-author')
        facts, parties = self._derive(txid, author, kind, ref, content, lookup)
        participants = sorted(set(parties))
        # No caller-supplied mutable containers are retained.
        if kind == 'identity':
            self._profiles[author] = facts['profile_hash']
        elif kind == 'link':
            self._requests.add((author, facts['other']))
        elif kind == 'accept_link':
            self._accepted.add(tuple(participants))
        elif kind == 'paid':
            self._payments.add((facts['payment_txid'], facts['vout']))
            self._funded.add(ref)
        elif kind == 'deliver':
            self._delivered.add(ref)
        elif kind in ('honest', 'fraud'):
            self._reviewed.add(facts['paid_txid'])
        self._events[txid] = kind, facts
        return dict(facts, participants=participants)
