"""Read the local node's confirmed blocks. This adapter relies on full-node validation."""
from ..m2 import sdk
from ..m2.mining.light import hash256
from ..m2.sdk.sdk import _address
from .local import LocalNode


def _check(ok):
    if not ok:
        raise ValueError("区块与节点当前主链不一致，请重新同步")


def read_block(rpc, height, previous):
    """Check chain continuity and RPC completeness before interpreting any data."""
    block_id = rpc("getblockhash", height)
    # Avoid materializing millions of verbose output dictionaries in the
    # local index. Other RPC adapters retain the original detailed response.
    local = isinstance(rpc, LocalNode)
    block = rpc("getblock", block_id, 1 if local else 2)
    _check(block["hash"] == block_id and block["height"] == height and
           block.get("previousblockhash") == previous and block["confirmations"] > 0)
    txs = block["tx"]
    _check(txs and len(txs) == block["num_tx"])
    decoded, layer = [], []
    if local:
        body = bytes.fromhex(rpc("getblock", block_id, 0))
        _check(len(body) == block["size"] and hash256(body[:80])[::-1].hex() == block_id)
        _check(body[36:68][::-1].hex() == block["merkleroot"])
        records = _raw_records(body, txs)
    else:
        records = ((tx["txid"], bytes.fromhex(tx["hex"])) for tx in txs)
    for txid, raw in records:
        digest = hash256(raw)
        _check(digest[::-1].hex() == txid)
        decoded.append((txid, raw))
        layer.append(digest)
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [hash256(a+b) for a, b in zip(layer[::2], layer[1::2])]
    _check(layer[0][::-1].hex() == block["merkleroot"])
    if local:
        _check(rpc("getblockhash", height) == block_id)
    return block_id, decoded


def _signer(unlock):
    if (len(unlock) != 3740 or unlock[:3] != b"\x4d\x75\x09" or
            unlock[2423:2428] != b"\x41\x4d\x21\x05\x01"):
        return None
    return sdk.public_address(unlock[2428:].hex())


def _reader(raw, offset=0):
    """Share canonical sizing rules between block framing and transaction parsing."""

    def take(size):
        nonlocal offset
        if size > len(raw) - offset:
            raise ValueError('truncated transaction')
        start = offset
        offset += size
        return raw[start:offset]

    def number(width):
        return int.from_bytes(take(width), 'little')

    def compact():
        marker = number(1)
        if marker < 253:
            return marker
        width, minimum = {253:(2, 253), 254:(4, 1 << 16), 255:(8, 1 << 32)}[marker]
        value = number(width)
        if value < minimum:
            raise ValueError('noncanonical size')
        return value

    return take, number, compact, lambda: offset


def _raw_records(raw, txids):
    take, _, compact, position = _reader(memoryview(raw), 80)
    _check(compact() == len(txids))
    for txid in txids:
        start = position()
        take(4)
        for _ in range(compact()):
            take(36)
            take(compact())
            take(4)
        for _ in range(compact()):
            take(8)
            take(compact())
        take(4)
        yield txid, raw[start:position()]
    _check(position() == len(raw))


def _transaction(raw):
    take, number, compact, position = _reader(raw)
    take(4)  # version
    inputs = []
    for _ in range(compact()):
        inputs.append((take(32), number(4), take(compact())))
        take(4)  # sequence
    outs = [(number(8), take(compact())) for _ in range(compact())]
    take(4)  # lock time
    if position() != len(raw):
        raise ValueError('trailing bytes')
    return inputs, outs


def refund_height(raw):
    """Earliest block for the SDK's delayed return, after scan() checked framing.

    Only called for a single-input, two-signer return to the original funder.
    The chain cannot prove when the parties signed or why they returned funds.
    """
    take, number, compact, _ = _reader(raw)
    if number(4) != 1 or compact() != 1:
        return None
    take(36)
    take(compact())
    if number(4) != 0xfffffffe:
        return None
    locktime = int.from_bytes(raw[-4:], 'little')
    return locktime + 1 if 37 <= locktime < 500_000_000 else None


def _joint_signers(script):
    if len(script) != 7480:
        return None
    high, low = _signer(script[:3740]), _signer(script[3740:])
    if high and low and high != low:
        joint = sdk.joint_address(low, high)
        if sdk.members(joint) == [low, high]:
            return joint


def _recipient(script):
    if len(script) == 37 and script[:3] == b"\x76\xa8\x20" and script[-2:] == b"\x88\xac":
        return _address(script[3:35].hex())
    if len(script) == 74:
        a, b = script[3:35], script[40:72]
        if a < b:
            joint = _address((a+b).hex())
            if script.hex() == sdk.lock_hex(joint):
                return joint
    return None


def settlement(lock, inputs, outs):
    """Use the funding signer to bind roles. Never guess from joint key order."""
    buyer, joint = lock['buyer'], lock['address']
    pair = sdk.members(joint)
    seller = next((a for a in pair if a != buyer), None) if buyer in pair else None
    recipients = [_recipient(script) for _, script in outs]
    values = [amount for amount, _ in outs]
    kind = 'unknown'
    if (seller and len(inputs) == 1 and _joint_signers(inputs[0][2]) == joint and
            values and min(values) >= 10 and sum(values) <= lock['value']):
        if recipients == [seller]:
            kind = 'full'
        elif recipients == [buyer]:
            kind = 'refund'
        elif recipients == pair and values[1]-values[0] in (0, 1):
            # sdk.split pays the odd unit to the second ordered member.
            kind = 'split'
        elif recipients in ([seller, buyer], [buyer, seller]):
            kind = 'partial'

    def amount(address):
        if kind != 'unknown':
            return sum(v for a, v in zip(recipients, values) if a == address)

    return dict(kind=kind, lock_txid=lock['txid'], lock_vout=lock['vout'],
                joint_address=joint, buyer=buyer, seller=seller,
                buyer_amount=amount(buyer), seller_amount=amount(seller),
                outputs=[dict(address=a, value=v) for a, v in zip(recipients, values)])


def _payer(inputs):
    # Native validity (including the signature budget) comes from the trusted
    # full node. A payment is never attributed by input #0 alone.
    owner = None
    for _, _, script in inputs:
        if len(script) == 7480 and len(inputs) == 1:
            return _joint_signers(script)
        signer = _signer(script)
        if not signer or (owner is not None and owner != signer):
            return None
        owner = signer
    return owner


def classify(raw):
    """Extract signed payments and candidate scripts from raw bytes, never RPC floats."""
    return scan(raw)[0]


def scan(raw):
    inputs, outs = _transaction(raw)
    payer = _payer(inputs)
    locks = []
    for n, (value, script) in enumerate(outs):
        if len(script) == 74:
            joint = _recipient(script)
            if joint:
                locks.append((n, joint, value, payer if payer in sdk.members(joint) else None))
    # Without a funding row preserve only the historical single-output
    # release. A two-output spend always needs the lock to establish roles.
    if payer and len(sdk.members(payer)) == 2 and (
            len(outs) != 1 or _recipient(outs[0][1]) not in sdk.members(payer)):
        payer = None
    return _classify(inputs, outs, payer), inputs, outs, locks


def _classify(inputs, outs, payer):
    payments, candidates = [], []
    for n, (amount, script) in enumerate(outs):
        if (payer and amount and len(script) == 37 and
                script[:3] == b"\x76\xa8\x20" and script[-2:] == b"\x88\xac"):
            payments.append((n, payer, _address(script[3:35].hex()), amount))
        if script.startswith(b"\x00\x6a") and b"XCAI" in script[2:11]:
            candidates.append((n, amount, script))
    if not candidates:
        return payments, None
    # One change output returning to the signer, then precisely one zero-valued record.
    if (not payer or len(inputs) != 1 or len(outs) != 2 or len(candidates) != 1 or
            candidates[0][:2] != (1, 0) or not payments or
            payments[0][0] != 0 or payments[0][2] != payer):
        return payments, "shape"
    prev, index, _ = inputs[0]
    return payments, (payer, prev[::-1].hex(), index, candidates[0][2])
