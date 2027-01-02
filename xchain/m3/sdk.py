"""Public M3 SDK. No signing, networking or database creation at import time."""
from decimal import Decimal
import json
import struct

from ..m2.sdk import sdk as pq
from .envelope import _unsigned, authenticate, canonical, encode_script, require, seal
from .local import LocalNode

create_wallet = pq.create_wallet
destroy_wallet = pq.destroy_wallet
backup_wallet = pq.backup_wallet
restore_wallet = pq.restore_wallet


def verify_record(source, envelope):
    """Verify the author's proof for this outpoint. This does not prove inclusion."""
    try:
        return (len(pq._input(source)) == 1 and
                authenticate(envelope, source['txid'], source['vout'], source['address']) == source['address'])
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return False


def _format(source, script, rate, *, wire_version=1):
    """Return the exact preimage and wire slices for one single-key change output and one memo."""
    require(len(pq._input(source)) == 1, 'single-key source required')
    pq._number(rate, 100_000_000)
    lock = pq._var(bytes.fromhex(pq.lock_hex(source['address'])))
    prev = bytes.fromhex(source['txid'])[::-1] + pq._u32(source['vout'])
    version, sequence, locktime = pq._u32(wire_version), b'\xff'*4, bytes(4)
    payload = bytes(8) + pq._var(script)
    # Same single-input serialization as M2. The 3-byte CompactSize precedes
    # the 3740-byte tagged ML-DSA-44 unlock.
    prefix = version + b'\x01' + prev
    size = len(prefix) + 3 + 3740 + 4 + 1 + 8 + len(lock) + len(payload) + 4
    fee = (size*rate+999)//1000
    change = source['value']-fee
    require(change > 0, 'insufficient fee balance')
    outputs = struct.pack('<Q', change) + lock + payload
    suffix = sequence + b'\x02' + outputs + locktime
    digest = pq._double(version + pq._double(prev) + pq._double(sequence) + prev +
                        lock + struct.pack('<Q', source['value']) + sequence +
                        pq._double(outputs) + locktime + pq._u32(0x41))
    return pq.TX_DOMAIN + digest, prefix, suffix, size, fee


def quote_record(source, record, rate):
    """No keys needed. Signature and public key widths are fixed for version 1."""
    # Construct a sizing envelope only, never exposed as a signed record.
    envelope = dict(_unsigned(record), auth={'publicKey': '00'*1312, 'signature': '00'*2420})
    _, _, _, size, fee = _format(source, encode_script(envelope), rate)
    require(source['value']-fee >= 10, 'DUST')
    return dict(bytes=size, fee=fee, rate=rate, change=source['value']-fee)


def build_record(wallet, source, record, rate):
    """Sign a new record, returning its complete transaction without broadcasting."""
    source = source.copy()
    quote_record(source, record, rate)  # Before signing the envelope.
    envelope = seal(wallet, source, record)
    require(verify_record(source, envelope), 'invalid envelope signature')
    message, prefix, suffix, size, fee = _format(source, encode_script(envelope), rate)
    proof = pq._sign(wallet, message)
    require(pq._verify(message, proof), 'invalid transaction signature')
    unlock = (pq._push(bytes.fromhex(proof['signature']) + b'\x41') +
              pq._push(b'\x01' + bytes.fromhex(proof['publicKey'])))
    raw = prefix + pq._var(unlock) + suffix
    require(len(raw) == size, 'fee calculation mismatch')
    return dict(hex=raw.hex(), txid=pq._double(raw)[::-1].hex(), bytes=size,
                fee=fee, envelope=envelope)


def verify_transaction(source, envelope, rate, raw_hex):
    """Reconstruct both outputs and verify the independent native transaction signature."""
    try:
        if not verify_record(source, envelope):
            return False
        # Only the verifier may reconstruct previously signed version 2 bytes.
        if type(raw_hex) is not str:
            return False
        message, prefix, suffix, size, _ = _format(
            source, encode_script(envelope), rate, wire_version=2 if raw_hex.startswith('02000000') else 1)
        wire = pq._bytes(raw_hex, size)
        key = envelope['auth']['publicKey']
        start = len(prefix) + 3 + 3
        signature = wire[start:start+2420]
        unlock = pq._push(signature+b'\x41') + pq._push(b'\x01'+bytes.fromhex(key))
        return (wire == prefix + pq._var(unlock) + suffix and
                pq._verify(message, dict(publicKey=key, signature=signature.hex())))
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return False


def _check_chain(rpc):
    require(rpc('getblockchaininfo')['chain'] == pq.network and
            rpc('getblockhash', 0) == pq.genesis, 'wrong network')


def publish(rpc, wallet, source, record, rate):
    """Check the local node's unspent output, sign once and submit once. No retry."""
    source = source.copy()
    # Preserve the caller's exact intent across callbacks and network I/O.
    record = json.loads(canonical(_unsigned(record)))
    record.pop('version')
    require(len(pq._input(source)) == 1 and source['address'] == wallet.address, 'wrong owner')
    _check_chain(rpc)
    coin = rpc('gettxout', source['txid'], source['vout'], True)
    require(coin is not None and coin['scriptPubKey']['hex'] == pq.lock_hex(wallet.address)
            and Decimal(str(coin['value']))*100_000_000 == source['value'], 'source mismatch')
    tx = build_record(wallet, source, record, rate)
    from ..m2.mining.standard import check_outputs
    check_outputs(bytes.fromhex(tx['hex']))
    require(rpc('sendrawtransaction', tx['hex']) == tx['txid'], 'unexpected transaction id')
    return tx


class Client:
    """Caller supplies a trusted loopback RPC function and an isolated SQLite file."""
    def __init__(self, rpc, database):
        from .index import Index
        self.rpc = rpc
        self._index = Index(database, readonly=rpc is None)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._index.close()

    def sync(self):
        require(self.rpc is not None, 'read only')
        return self._index.sync(self.rpc)

    def publish(self, wallet, source, record, rate):
        require(self.rpc is not None, 'read only')
        return publish(self.rpc, wallet, source, record, rate)

    def source(self, address, txid, vout):
        """Read a confirmed, unspent, single-key output from this isolated node."""
        require(self.rpc is not None, 'read only')
        pq._bytes(txid, 32)
        pq._number(vout, 0xfffffffe, 0)
        require(len(pq.members(address)) == 1, 'single-key address required')
        _check_chain(self.rpc)
        utxo = self.rpc('gettxout', txid, vout, True)
        require(utxo is not None and utxo['confirmations'] > 0 and
                utxo['scriptPubKey']['hex'] == pq.lock_hex(address), 'unavailable output')
        value = Decimal(str(utxo['value'])) * 100_000_000
        require(value == int(value), 'invalid amount')
        return dict(address=address, txid=txid, vout=vout, value=pq._number(int(value)))

    def settlement(self, lock_txid, vout=0):
        return self._index.settlement(lock_txid, vout)

    def lookup(self, txid, vout):
        return self._index.lookup(txid, vout)

    def rejected(self, txid):
        return self._index.rejected(txid)

    def get(self, txid):
        return self._index.get(txid)

    def history(self, address=None, namespace=None, kind=None, ref=None):
        return self._index.history(address=address, namespace=namespace, kind=kind, ref=ref)

    def identities(self, address):
        from .credit import NAMESPACE
        return [row for row in self.history(address=address, namespace=NAMESPACE)
                if row['type'] in ('identity', 'link', 'accept_link')]

    def reviews(self, address, kind=None):
        """Reviews about this subject. history(address) also finds reviews they wrote."""
        from .credit import NAMESPACE
        require(kind in (None, 'honest', 'fraud'), 'review type')
        return [row for row in self.history(address=address, namespace=NAMESPACE, kind=kind)
                if row['type'] in ('honest', 'fraud') and row['details']['subject'] == address]

    def disputes(self, address):
        """Statements involving either participant, separate from trade reviews."""
        from .credit import NAMESPACE
        return self.history(address=address, namespace=NAMESPACE, kind='refund_dispute')

    def snapshot(self):
        return self._index.snapshot()
