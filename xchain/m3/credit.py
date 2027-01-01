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
    'honest': ('paid', {'evidence_hash': _hash}),
    'fraud': ('paid', {'evidence_hash': _hash}),
    'refund_dispute': ('refund', {'evidence_hash': _hash}),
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


def honest(paid_txid=None, evidence_hash=None, *, deliver_txid=None):
    """Prefer a paid record. Preserve old buyers' deliver_txid keyword."""
    _require((paid_txid is None) != (deliver_txid is None), 'credit-ref')
    ref = deliver_txid if paid_txid is None else paid_txid
    return _record('honest', ref, evidence_hash=evidence_hash)


def fraud(paid_txid, evidence_hash):
    return _record('fraud', paid_txid, evidence_hash=evidence_hash)


def refund_dispute(refund_txid, evidence_hash):
    return _record('refund_dispute', refund_txid, evidence_hash=evidence_hash)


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
        self._disputed = set()

    def _derive(self, txid, author, kind, ref, data, lookup, refund_lookup):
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
        if kind == 'refund_dispute':
            # A confirmed delayed return has no seller payment to rate.
            fact = refund_lookup(ref) if refund_lookup else None
            _require(fact and fact['txid'] == ref and fact['kind'] == 'refund' and
                     fact.get('refund_height') and fact['refund_height'] <= fact['height'] and
                     [fact['height'], fact['pos']] < _position(lookup(txid, 0)),
                     'credit-unconfirmed-refund')
            buyer, seller = fact['buyer'], fact['seller']
            _require(author in (buyer, seller) and buyer != seller and
                     fact['joint_address'] == sdk.joint_address(buyer, seller) and
                     fact['buyer_amount'] > 0 and fact['seller_amount'] == 0, 'credit-refund')
            _require((ref, author) not in self._disputed, 'credit-repeat-dispute')
            return dict(data, buyer=buyer, seller=seller, reporter=author, refund_txid=ref,
                        lock_txid=fact['lock_txid'], lock_vout=fact['lock_vout']), [buyer, seller]

        parent, facts = self._events.get(ref, (None, None))
        legacy = kind == 'honest' and parent == 'deliver'
        _require(parent == previous or legacy, 'credit-unknown-predecessor')
        if kind == 'accept_link':
            _require(author == facts['other'], 'credit-wrong-invitee')
            parties = [facts['requester'], author]
            _require(tuple(sorted(parties)) not in self._accepted, 'credit-already-linked')
            return dict(facts, confirmed=True), parties

        buyer, seller = facts['buyer'], facts['seller']
        if kind == 'paid':
            _require(author == buyer, 'credit-wrong-signer')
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
                _require(settled['kind'] in ('full', 'partial') and
                         (settled['buyer'], settled['seller']) == (buyer, seller) and
                         data['vout'] < len(settled['outputs']) and
                         settled['outputs'][data['vout']] == dict(address=seller, value=out['value']) and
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
            _require(author == seller, 'credit-wrong-signer')
            _require(ref not in self._delivered, 'credit-repeat-delivery')
            _require(data['data_hash'] == facts['data_hash'], 'credit-wrong-delivery-hash')
            return dict(facts, delivery_txid=txid), [buyer, seller]

        # Legacy delivery-based praise was buyer-only. Both paths share one
        # review per signer and actual seller output, regardless of opinion.
        _require(author in (buyer, seller) and (not legacy or author == buyer),
                 'credit-wrong-signer')
        _require((facts['payment_txid'], facts['vout'], author) not in self._reviewed,
                 'credit-repeat-review')
        subject = seller if author == buyer else buyer
        return dict(facts, reviewer=author, subject=subject, **data), [buyer, seller]

    def apply(self, txid, author, kind, ref, content, lookup, refund_lookup=None):
        """Accept one verified record or raise ValueError without changing state.

        lookup(txid, vout) must provide a confirmed output with a single-key
        payee, a direct or joint payer, value and [height, transaction_index]
        position, or None. The payer of a release is the actual joint address.
        An unspent-only view cannot serve as the source of historical payments.
        refund_lookup(txid) reads the confirmed joint spend separately. Never
        expose a return to the buyer as an eligible payment.
        """
        _require(_hash(txid) and txid not in self._events, 'credit-event-id')
        _require(_identity(author), 'credit-author')
        facts, parties = self._derive(txid, author, kind, ref, content, lookup, refund_lookup)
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
            self._reviewed.add((facts['payment_txid'], facts['vout'], author))
        elif kind == 'refund_dispute':
            self._disputed.add((ref, author))
        self._events[txid] = kind, facts
        return dict(facts, participants=participants)
