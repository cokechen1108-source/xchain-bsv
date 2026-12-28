"""Read the local node's confirmed blocks. This adapter relies on full-node validation."""
from ..m2 import sdk
from ..m2.mining.light import hash256, outputs
from ..m2.sdk.sdk import _address


def _check(ok):
    if not ok:
        raise ValueError("区块与节点当前主链不一致，请重新同步")


def read_block(rpc, height, previous):
    """Check chain continuity and RPC completeness before interpreting any data."""
    block_id = rpc("getblockhash", height)
    block = rpc("getblock", block_id, 2)
    _check(block["hash"] == block_id and block["height"] == height and
           block.get("previousblockhash") == previous and block["confirmations"] > 0)
    txs = block["tx"]
    _check(txs and len(txs) == block["num_tx"])
    decoded, layer = [], []
    for tx in txs:
        raw = bytes.fromhex(tx["hex"])
        digest = hash256(raw)
        _check(digest[::-1].hex() == tx["txid"])
        decoded.append((tx["txid"], raw))
        layer.append(digest)
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [hash256(a+b) for a, b in zip(layer[::2], layer[1::2])]
    _check(layer[0][::-1].hex() == block["merkleroot"])
    return block_id, decoded


def _source(raw):
    # Exactly one native M2 single-key input. Avoid assigning one party to joint spends.
    if raw[4:5] != b"\x01" or raw[41:44] != b"\xfd\x9c\x0e":
        return None
    unlock = raw[44:44+3740]
    if (len(unlock) != 3740 or unlock[:3] != b"\x4d\x75\x09" or
            unlock[2423:2428] != b"\x41\x4d\x21\x05\x01"):
        return None
    return (sdk.public_address(unlock[2428:].hex()),
            raw[5:37][::-1].hex(), int.from_bytes(raw[37:41], "little"))


def classify(raw):
    """Extract signed payments and candidate scripts from raw bytes, never RPC floats."""
    source = _source(raw)
    payments, candidates = [], []
    outs = outputs(raw)
    for n, (amount, script) in enumerate(outs):
        if (source and amount and len(script) == 37 and
                script[:3] == b"\x76\xa8\x20" and script[-2:] == b"\x88\xac"):
            payments.append((n, source[0], _address(script[3:35].hex()), amount))
        if script.startswith(b"\x00\x6a") and b"XCAI" in script[2:11]:
            candidates.append((n, amount, script))
    if not candidates:
        return payments, None
    # One change output returning to the signer, then precisely one zero-valued record.
    if (not source or len(outs) != 2 or len(candidates) != 1 or
            candidates[0][:2] != (1, 0) or not payments or
            payments[0][0] != 0 or payments[0][2] != source[0]):
        return payments, "shape"
    return payments, (*source, candidates[0][2])
