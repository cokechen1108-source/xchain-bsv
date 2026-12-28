"""XCAI v1 public records for xchain-local-v2. Input blocks must be node-validated.

The chain carries a fixed digest. Public, signed descriptors are distributed
separately. This index enforces application policy, not node consensus.
"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
from struct import pack

if __package__:
    from .pq import Key, verify
else:
    from pq import Key, verify

NETWORK = "xchain-local-v2"
VERSION = 1
TYPES = {"register": 1, "grant": 2, "revoke": 3, "rotate": 4, "request": 5,
         "cancel": 6, "finish": 7, "retire": 8, "spend": 9, "data": 0x20,
         "lock": 0x21, "claim": 0x22, "publish": 0x23, "refund": 0x24, "deliver": 0x25}
ROLES = ("daily", "spare", "recovery")
ZERO = "0" * 64
U32 = 2**32 - 1
MAX_VALUE = 2**63 - 1


class Invalid(ValueError):
    """Malformed descriptor or forbidden transition."""


def need(test, reason):
    if not test:
        raise Invalid(reason)


def schema(obj, *names):
    need(type(obj) is dict and obj.keys() == set(names), "schema")


def number(value, low=0, high=U32):
    need(type(value) is int and low <= value <= high, "range")
    return value


def raw(value, size=32):
    need(type(value) is str and len(value) == size * 2 and
         re.fullmatch("[a-f0-9]+", value), "hex")
    return bytes.fromhex(value)


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(obj):
    return sha256(canon(obj)).hexdigest()


def key_id(key):
    return sha256(key.public).hexdigest()


def payment(key_hash):
    """BSV local v2 output script for the ordinary ML-DSA-44 redeem type."""
    return b"\x20" + sha256(b"\x01" + raw(key_hash)).digest() + b"\x75\x51"


def credential(daily, spare, recovery, delay):
    return dict(daily=key_id(daily), spare=key_id(spare),
                recovery=key_id(recovery), delay=number(delay, 1))


def account_redeem(lock):
    schema(lock, *ROLES, "delay")
    keys = b"".join(raw(lock[r]) for r in ROLES)
    need(len(set(lock[r] for r in ROLES)) == 3, "role_reuse")
    return bytes([6]) + keys + pack("<I", number(lock["delay"], 1))


def lock_id(lock):
    return sha256(account_redeem(lock)).hexdigest()


def script_for(commitment):
    return bytes([32]) + raw(commitment) + bytes([0x75, 0x51])


def pending_id(old, target):
    r = (bytes([7]) + raw(old["daily"]) + raw(lock_id(old)) + raw(lock_id(target))
         + pack("<I", old["delay"]))
    return sha256(r).hexdigest()


def escrow_script(terms, buyer):
    """Rebuild the full v2 order template, including the independent seller payee."""
    seller = terms["price"] - terms["commission"]
    r = (bytes([2]) + raw(terms["order"]) + raw(buyer) + raw(terms["claim"])
         + raw(terms["platform"]) + raw(terms["secret_hash"])
         + pack("<QQQ", seller, terms["commission"], terms["fee"])
         + raw(terms["content"]) + raw(terms["package"]) + raw(terms["payee"]))
    return script_for(sha256(r).hexdigest())


def references(inputs):
    need(isinstance(inputs, (list, tuple)) and 1 <= len(inputs) <= 64, "inputs")
    for entry in inputs:
        need(type(entry) is str and re.fullmatch(r"[a-f0-9]{64}:(0|[1-9][0-9]{0,9})", entry),
             "outpoint")
        number(int(entry[65:]))
    need(len(inputs) == len(set(inputs)), "duplicate_input")
    return list(inputs)


_FIELDS = {
    "register": "lock", "rotate": "owner epoch target source",
    "request": "owner epoch target source", "cancel": "owner epoch",
    "finish": "owner epoch", "retire": "owner epoch", "spend": "owner epoch source to",
    "data": "owner epoch item version content", "grant": "owner epoch publisher terms uses last",
    "publish": "grant head terms", "revoke": "grant head", "lock": "listing buyer",
    "deliver": "order", "claim": "order", "refund": "order",
}
_TERMS = ("registration", "price", "payee", "platform", "commission", "fee",
          "delivery", "claim", "content", "package", "order", "secret_hash")
_SIGNERS = {*ROLES, "buyer", "publisher", "claim", "delivery"}


def public_fields(kind, fields):
    """Restrict signed metadata to the protocol's public identifiers and numbers."""
    need(type(kind) is str and kind in _FIELDS, "kind")
    schema(fields, *_FIELDS[kind].split())
    for name, value in fields.items():
        if name in ("lock", "target"):
            lock_id(value)
        elif name == "source":
            references([value])
        elif name in ("version", "uses", "last"):
            number(value)
        elif name == "terms":
            schema(value, *_TERMS)
            for field, item in value.items():
                if field in ("price", "fee", "commission"):
                    number(item, 0, MAX_VALUE)
                else:
                    raw(item)
        else:
            raw(value)


def message(body, role):
    return b"XCAI/sign/v1\0" + canon([role, body])


def anchor(doc):
    body = doc["body"]
    return (b"\x00\x6a\x2b" + pack("<I", number(body["expiry"])) + b"XCAI" +
            bytes([VERSION, TYPES[body["kind"]], 0]) + raw(digest(doc)))


def record(kind, signers, inputs, expiry=0, **fields):
    """Return (full zero-value data output script, detached public descriptor)."""
    public_fields(kind, fields)
    need(0 < len(signers) <= 3 and set(signers) <= _SIGNERS, "type")
    body = dict(network=NETWORK, version=VERSION, kind=kind, inputs=references(inputs),
                expiry=number(expiry), fields=deepcopy(fields))
    proofs = {role: [key.public.hex(), key.sign(message(body, role)).hex()]
              for role, key in signers.items()}
    doc = dict(body=body, proofs=proofs)
    return anchor(doc), doc


def authenticate(script, doc, inputs, height):
    schema(doc, "body", "proofs")
    body, proofs = doc["body"], doc["proofs"]
    schema(body, "network", "version", "kind", "inputs", "expiry", "fields")
    need(body["network"] == NETWORK and number(body["version"]) == VERSION, "domain")
    need(type(body["kind"]) is str and body["kind"] in TYPES, "kind")
    need(body["inputs"] == references(inputs), "input_binding")
    need(anchor(doc) == script, "anchor")
    need(body["expiry"] == 0 or height <= body["expiry"], "expired")
    need(type(proofs) is dict and len(proofs) <= 3, "proofs")
    identities = {}
    for role, proof in proofs.items():
        need(type(role) is str and type(proof) is list and len(proof) == 2, "proof")
        public, signature = raw(proof[0], 1312), raw(proof[1], 2420)
        need(verify(public, message(body, role), signature), "signature")
        identities[role] = sha256(public).hexdigest()
    return body["kind"], body["fields"], identities


def owner_for(fields, signed):
    schema(fields, "lock")
    lock = fields["lock"]
    owner = lock_id(lock)
    need(signed == {r: lock[r] for r in ROLES}, "registration_proofs")
    return owner


def make_sample(expiry=0, inputs=None):
    """Create a fresh public registration only. Pass the actual ordered outpoints."""
    keys = {r: Key() for r in ROLES}
    return record("register", keys, inputs, expiry, lock=credential(**keys, delay=3))


def verify_sample(script, doc, txid, height, inputs=None):
    """Verify an extracted registration and bind it to its observed block location."""
    raw(txid)
    kind, fields, signed = authenticate(script, doc, inputs, number(height))
    need(kind == "register", "not_registration")
    return dict(network=NETWORK, identity=owner_for(fields, signed),
                txid=txid, height=height, descriptor=digest(doc))


def transaction(txid, inputs, outputs):
    """Convert a verified transaction's ordered inputs and (satoshis, bytes) outputs."""
    raw(txid)
    return dict(txid=txid, inputs=references(inputs) if inputs else [],
                outputs=[[number(v, 0, MAX_VALUE), script.hex()] for v, script in outputs])


def account_keys(lock, roles):
    return {r: lock[r] for r in roles}


def transition(state, tx, height, ref, expiry, kind, fields, proofs):
    """Validate one signed record. No calls to a wallet or mutable external index."""
    accounts, history, reserved = state["accounts"], state["history"], state["reserved"]
    funds, grants, orders = state["funds"], state["grants"], state["orders"]
    f = fields
    need(type(f) is dict, "fields")

    def exactly(*names):
        schema(f, *names)

    def signed(lock, *roles):
        need(proofs == account_keys(lock, roles), "authority")

    def clean_lock(lock):
        target = lock_id(lock)
        need(target not in history and target not in reserved, "lock_taken")
        need(all(lock[r] not in state["delegates"] for r in ROLES), "delegated_account_key")
        return target

    def activate(owner, lock):
        target = lock_id(lock)
        history[target] = owner
        state["locks"][target] = lock
        accounts[owner] = dict(current=target, epoch=ref, pending=None, retired=False)

    def output(value, script):
        # Index 0 is the contracted output. Additional inputs may pay fees.
        need(tx["outputs"][0] == [value, script.hex()], "payment_output")

    if kind == "register":
        owner = owner_for(f, proofs)
        clean_lock(f["lock"])
        activate(owner, f["lock"])
        return

    if kind in ("deliver", "claim", "refund"):
        exactly("order")
        raw(f["order"])
        order = orders.get(f["order"])
        need(order and not order["settled"], "inactive_order")
        # An order keeps its own signed terms even after revocation or rotation.
        terms = order["terms"]
        source = order["outpoint"]
        need(source not in state["spent_orders"], "order_spent")
        if kind == "deliver":
            signed(terms, "delivery")
            need(not order["delivered"] and height <= order["last"], "delivery_closed")
            need(source not in tx["inputs"], "spent_on_delivery")
            order["delivered"] = True
            return
        need(tx["inputs"] == [source], "order_source")
        if kind == "claim":
            signed(terms, "claim")
            need(order["first"] <= height <= order["last"], "claim_window")
            need(height <= expiry <= order["last"], "claim_expiry")
            output(terms["price"] - terms["commission"], payment(terms["payee"]))
            need(len(tx["outputs"]) == 3 and tx["outputs"][1] ==
                 [terms["commission"], payment(terms["platform"]).hex()], "split")
        else:
            signed(order, "buyer")
            need(height > order["last"], "refund_window")
            need(len(tx["outputs"]) == 2, "refund_outputs")
            output(terms["price"], payment(order["buyer"]))
        order.update(settled=kind, settlement=tx["txid"])
        return

    if kind == "lock":
        exactly("listing", "buyer")
        raw(f["listing"])
        raw(f["buyer"])
        listing = state["listings"].get(f["listing"])
        need(listing is not None, "listing")
        grant = available(state, listing, height)
        signed(f, "buyer")
        terms = grant["terms"]
        need(terms["claim"] not in state["claimed_keys"], "claim_key_reuse")
        need(f["buyer"] not in {terms[r] for r in ("claim","payee","platform","delivery")},
             "same_buyer")
        output(terms["price"] + terms["fee"], escrow_script(terms, f["buyer"]))
        state["claimed_keys"][terms["claim"]] = ref
        orders[ref] = dict(terms=terms, buyer=f["buyer"], listing=f["listing"],
                           first=height + 6, last=height + 36,
                           outpoint=tx["txid"] + ":0", delivered=False, settled=None)
        state["order_coins"][orders[ref]["outpoint"]] = ref
        return

    if kind in ("publish", "revoke"):
        item = f.get("grant")
        raw(item)
        g = grants.get(item)
        need(g is not None and g["head"] == f.get("head"), "grant_head")
        need(not g["revoked"], "grant_expired_or_revoked")
        if kind == "publish":
            exactly("grant", "head", "terms")
            available(state, item, height)
            signed(g, "publisher")
            need(canon(f["terms"]) == canon(g["terms"]), "terms")
            need(g["remaining"] > 0, "exhausted")
            g["remaining"] -= 1
            state["listings"][ref] = item
        else:
            exactly("grant", "head")
            issuer = accounts[g["owner"]]
            signed(state["locks"][issuer["current"]], "daily")
            g["revoked"] = True
        g["head"] = ref
        return

    owner = f.get("owner")
    raw(owner)
    a = accounts.get(owner)
    need(a and not a["retired"], "inactive_owner")
    need(f.get("epoch") == a["epoch"], "stale_epoch")
    old = state["locks"][a["current"]]
    pending = a["pending"]

    def selected(source):
        need(type(source) is str and source in funds, "unknown_coin")
        coin = funds[source]
        need(coin["lock"] == a["current"], "wrong_lock")
        return coin

    def transfer(source, amount, script):
        need(tx["inputs"] == [source] and len(tx["outputs"]) == 2, "selected_only")
        value, destination = tx["outputs"][0]
        need(0 < value <= amount and amount - value <= 1000, "migration_fee")
        need(destination == script.hex(), "payment_output")
        return value

    if kind in ("cancel", "finish"):
        exactly("owner", "epoch")
        need(pending is not None, "no_request")
        source = pending["outpoint"]
        need(not pending.get("spent_elsewhere"), "pending_spent")
        if kind == "cancel":
            signed(old, "daily")
            need(height < pending["due"], "late_cancel")
            transfer(source, pending["amount"], script_for(a["current"]))
            a.update(pending=None, epoch=ref)
        else:
            signed(pending["target"], "daily")
            need(height >= pending["due"], "early_finish")
            transfer(source, pending["amount"], script_for(lock_id(pending["target"])))
            activate(owner, pending["target"])
        del reserved[lock_id(pending["target"])]
        del state["waiting_coins"][source]
        return

    if kind == "spend":
        exactly("owner", "epoch", "source", "to")
        signed(old, "daily")
        need(not pending or pending["source"] != f["source"], "reserved_funds")
        transfer(f["source"], selected(f["source"])["amount"], payment(f["to"]))
        return

    need(not pending, "recovery_pending")
    if kind in ("rotate", "request"):
        exactly("owner", "epoch", "target", "source")
        target = clean_lock(f["target"])
        coin = selected(f["source"])
        if kind == "rotate":
            signed(old, "daily", "spare" if "spare" in proofs else "recovery")
            transfer(f["source"], coin["amount"], script_for(target))
            activate(owner, f["target"])
        else:
            signed(old, "spare", "recovery")
            destination = script_for(pending_id(old, f["target"]))
            value = transfer(f["source"], coin["amount"], destination)
            point = tx["txid"] + ":0"
            reserved[target] = owner
            state["waiting_coins"][point] = owner
            a.update(epoch=ref, pending=dict(source=f["source"], amount=value, outpoint=point,
                                            target=f["target"], due=height + old["delay"]))
        return

    signed(old, "daily")
    if kind == "retire":
        exactly("owner", "epoch")
        a.update(retired=True, epoch=ref)
    elif kind == "data":
        exactly("owner", "epoch", "item", "version", "content")
        raw(f["item"])
        raw(f["content"])
        number(f["version"], 1)
        state["data"][ref] = f
    elif kind == "grant":
        exactly("owner", "epoch", "publisher", "terms", "uses", "last")
        terms = f["terms"]
        schema(terms, *_TERMS)
        raw(terms["registration"])
        data = state["data"].get(terms["registration"])
        need(data and data["owner"] == owner, "wrong_item")
        number(terms["price"], 1, MAX_VALUE)
        number(terms["commission"], 1, terms["price"] - 1)
        number(terms["fee"], 0, MAX_VALUE - terms["price"])
        need(terms["content"] == data["content"], "file_hash")
        for field in ("package", "order", "secret_hash", "platform"):
            raw(terms[field])
        need(terms["payee"] == old["daily"], "unspecified_payee")
        keys = {"publisher": f["publisher"], "delivery": terms["delivery"],
                "claim": terms["claim"]}
        masters = {lock[r] for lock in state["locks"].values() for r in ROLES}
        for pending_owner in reserved.values():
            masters.update(accounts[pending_owner]["pending"]["target"][r] for r in ROLES)
        for role, key in keys.items():
            raw(key)
            need(key not in masters and state["delegates"].get(key, role) == role, "key_scope")
        need(len(set(keys.values()) | {terms["platform"], terms["payee"]}) == 5, "role_reuse")
        grants[ref] = dict(owner=owner, epoch=a["epoch"], terms=terms, publisher=f["publisher"],
                           remaining=number(f["uses"], 1), last=number(f["last"], height),
                           revoked=False, head=ref)
        state["delegates"].update({v: k for k, v in keys.items()})
    else:
        raise Invalid("unknown")


def available(state, ref, height):
    grant = state["grants"][ref]
    a = state["accounts"][grant["owner"]]
    need(not grant["revoked"] and height <= grant["last"], "grant_expired_or_revoked")
    need(a["epoch"] == grant["epoch"] and not a["retired"] and not a["pending"], "issuer_changed")
    return grant


GENESIS = "552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976"
_TABLES = ("accounts", "history", "reserved", "locks", "funds", "data", "delegates",
           "grants", "listings", "orders", "order_coins", "spent_orders", "claimed_keys", "waiting_coins")


def descriptors(tx):
    result = []
    for sats, encoded in tx["outputs"]:
        script = bytes.fromhex(encoded)
        if script.startswith(b"\x00\x6a\x2b") and script[7:11] == b"XCAI":
            need(len(script) == 46 and sats == 0 and [sats, encoded] == tx["outputs"][-1], "anchor_format")
            result.append(script)
    need(len(result) <= 1, "ambiguous_anchor")
    return result


class Index:
    """Append in block order, roll back to a common ancestor, replay public data.

    Supply outputs from a verified active chain, including plain spends and
    late payments. Headers, source scripts and signatures of the transactions
    themselves are authenticated by the node, not inferred from metadata.
    """
    def __init__(self, origin=GENESIS, height=0):
        raw(origin)
        self.origin = origin
        self.start = number(height)
        self.blocks = []
        self.documents = {}
        # Local observations survive rewinds but do not change active-chain consensus.
        self.disclosures = {}
        self._reset()

    def _reset(self):
        self.tip, self.height = self.origin, self.start
        self.state = {name: {} for name in _TABLES}
        self.locations, self.receipts, self.missing, self.unknown = {}, {}, {}, {}

    def supply(self, *docs):
        """Install only signed public descriptors needed for a known or future record."""
        additions = {}
        for doc in docs:
            schema(doc, "body", "proofs")
            body, proofs = doc["body"], doc["proofs"]
            schema(body, "network", "version", "kind", "inputs", "expiry", "fields")
            need(body["network"] == NETWORK and number(body["version"]) == VERSION, "domain")
            references(body["inputs"])
            number(body["expiry"])
            public_fields(body["kind"], body["fields"])
            need(type(proofs) is dict and 0 < len(proofs) <= 3 and
                 proofs.keys() <= _SIGNERS, "proof_format")
            for pair in proofs.values():
                need(type(pair) is list and len(pair) == 2, "proof_format")
                raw(pair[0], 1312)
                raw(pair[1], 2420)
            encoded = canon(doc)
            need(len(encoded) <= 65536, "oversize_descriptor")
            additions[sha256(encoded).hexdigest()] = json.loads(encoded)
        self.documents.update(additions)
        if additions.keys() & self.missing.keys():
            self._replay()
        return self

    def _apply(self, tx, script):
        if (script[11] != VERSION or script[12] not in TYPES.values() or script[13] != 0):
            self.unknown[tx["txid"]] = script.hex()
            return "unknown"
        ref = script[-32:].hex()
        if ref not in self.documents:
            self.missing[ref] = self.height
            return "missing"
        if self.missing:
            return "pending"
        need(ref not in self.locations, "duplicate_record")
        signed = authenticate(script, self.documents[ref], tx["inputs"], self.height)
        transition(self.state, tx, self.height, ref, self.documents[ref]["body"]["expiry"], *signed)
        self.locations[ref] = [self.height, tx["txid"]]
        return signed[0]

    def _observe(self, tx):
        txid = tx["txid"]
        try:
            scripts = descriptors(tx)
            result = self._apply(tx, scripts[0]) if scripts else "transfer"
        except Invalid as e:
            result = "rejected:" + str(e)
        self.receipts[txid] = result
        # Observe real UTXOs even when a metadata claim was rejected. An
        # unauthorised claim cannot restore spent money or manufacture a receipt.
        state = self.state
        for point in tx["inputs"]:
            state["funds"].pop(point, None)
            if point in state["order_coins"]:
                state["spent_orders"][point] = txid
                order = state["orders"][state["order_coins"][point]]
                # A node-validated type-02 claim has the two specified payments,
                # even if the attached public receipt is absent or unrelated.
                terms = order["terms"]
                expected = [[terms["price"] - terms["commission"], payment(terms["payee"]).hex()],
                            [terms["commission"], payment(terms["platform"]).hex()]]
                if tx["outputs"][:2] == expected:
                    self.disclosures.setdefault(terms["order"], set()).add(txid)
            if point in state["waiting_coins"]:
                a = state["accounts"][state["waiting_coins"][point]]
                a["pending"]["spent_elsewhere"] = txid
        for i, (amount, script) in enumerate(tx["outputs"]):
            commitment = script[2:66]
            if (amount and commitment in state["history"] and
                    script == script_for(commitment).hex()):
                state["funds"][f"{txid}:{i}"] = dict(lock=commitment, amount=amount)

    def _append(self, block):
        self.height += 1
        self.tip = block["hash"]
        for tx in block["txs"]:
            self._observe(tx)

    def connect(self, block_hash, parent, txs):
        """Use the exact transaction order. Return one disposition per transaction."""
        raw(block_hash)
        need(self.tip == parent, "parent")
        need(block_hash != self.origin and all(b["hash"] != block_hash for b in self.blocks),
             "duplicate_block")
        new = set()
        txs = list(txs)
        for tx in txs:
            schema(tx, "txid", "inputs", "outputs")
            raw(tx["txid"])
            need(tx["txid"] not in new and tx["txid"] not in self.receipts, "duplicate_tx")
            new.add(tx["txid"])
            if tx["inputs"]:
                references(tx["inputs"])
            for amount, script in tx["outputs"]:
                number(amount, 0, MAX_VALUE)
                need(type(script) is str and re.fullmatch(r"(?:[0-9a-f]{2})*", script), "script")
        block = {"hash": block_hash, "parent": parent, "txs": deepcopy(txs)}
        self._append(block)
        self.blocks.append(block)
        return [self.receipts[tx["txid"]] for tx in txs]

    def _replay(self):
        self._reset()
        for block in self.blocks:
            self._append(block)

    def rewind(self, ancestor):
        ids = [self.origin] + [b["hash"] for b in self.blocks]
        need(ancestor in ids, "unknown_parent")
        self.blocks = self.blocks[:ids.index(ancestor)]
        self._replay()

    def can_publish(self, grant, height):
        if self.missing or grant not in self.state["grants"]:
            return False
        try:
            return available(self.state, grant, number(height, self.height))["remaining"] > 0
        except Invalid:
            return False

    def delivery_status(self, ref):
        """Conservative local policy; never treat a settled claim as proof of file quality."""
        order = self.state["orders"].get(ref)
        if not order or self.missing:
            return "pending_material"
        exposed = order["terms"]["order"] in self.disclosures
        if exposed and order["settled"] != "claim":
            return "disclosed_review"
        if order["settled"]:
            return order["settled"]
        if order["outpoint"] in self.state["spent_orders"]:
            return "unmatched_spend"
        if self.height > order["last"]:
            return "expired"
        return "delivered" if order["delivered"] else "awaiting_delivery"

    def migration(self, owner, selected):
        """Show which tracked funds move and which still need their old keys."""
        a = self.state["accounts"][owner]
        funds = self.state["funds"]
        need(not self.missing and selected in funds and funds[selected]["lock"] == a["current"],
             "unknown_coin")
        return dict(selected=selected, amount=funds[selected]["amount"],
                    retained=sorted(p for p, c in funds.items()
                                    if p != selected and self.state["history"][c["lock"]] == owner))

    def fingerprint(self):
        return digest([self.tip, self.height, self.state, self.receipts, self.missing, self.unknown])

    def save(self, path):
        """Create a new public replay journal. No private keys or account seeds."""
        relevant = {script[-32:].hex() for b in self.blocks for tx in b["txs"]
                    for _, out in tx["outputs"] for script in (bytes.fromhex(out),)
                    if len(script) == 46 and script[7:11] == b"XCAI"}
        journal = dict(network=NETWORK, origin=self.origin, start=self.start, blocks=self.blocks,
                       docs=[self.documents[r] for r in sorted(relevant & self.documents.keys())],
                       disclosures={k: sorted(v) for k, v in self.disclosures.items()},
                       fingerprint=self.fingerprint())
        with Path(path).open("xb") as stream:
            stream.write(canon(journal))

    @classmethod
    def load(cls, path, expected_tip):
        data = json.loads(Path(path).read_bytes())
        need(data["network"] == NETWORK, "wrong_network")
        index = cls(data["origin"], data["start"]).supply(*data["docs"])
        for b in data["blocks"]:
            index.connect(b["hash"], b["parent"], b["txs"])
        need(index.tip == expected_tip and index.fingerprint() == data["fingerprint"], "journal")
        for tag, transactions in data.get("disclosures", {}).items():
            raw(tag)
            for tid in transactions:
                raw(tid)
                index.disclosures.setdefault(tag, set()).add(tid)
        return index


class _Reader:
    def __init__(self, wire):
        need(type(wire) is bytes and len(wire) <= 33_000_000, "wire_length")
        self.wire = wire
        self.pos = 0

    def take(self, n):
        need(self.pos + n <= len(self.wire), "truncated")
        self.pos += n
        return self.wire[self.pos-n:self.pos]

    def little(self, n):
        return int.from_bytes(self.take(n), "little")

    def compact(self, limit):
        head = self.little(1)
        if head < 253:
            return number(head, 0, limit)
        size, floor = {253: (2, 253), 254: (4, 65536), 255: (8, 2**32)}[head]
        return number(self.little(size), floor, limit)

    def read_tx(self):
        start = self.pos
        version = self.little(4)
        inputs = []
        for _ in range(self.compact(64)):
            inputs.append(self.take(32)[::-1].hex() + ":" + str(self.little(4)))
            self.take(self.compact(8192))
            self.take(4)
        outputs = [(self.little(8), self.take(self.compact(65545))) for _ in range(self.compact(129))]
        self.take(4)
        coinbase = inputs == [ZERO + ":" + str(U32)]
        need(inputs and outputs and (coinbase or version == 2), "transaction")
        txid = _double(self.wire[start:self.pos])[::-1].hex()
        return transaction(txid, [] if coinbase else inputs, outputs)


def _double(data):
    return sha256(sha256(data).digest()).digest()


def parse_tx(wire):
    """Read one node-validated v2 transaction. Skip witnesses and never save them."""
    reader = _Reader(wire)
    result = reader.read_tx()
    need(reader.pos == len(wire), "trailing_tx")
    return result


def parse_block(wire, expected_hash):
    """Cross-check a trusted node's block hash, transaction order and Merkle root."""
    reader = _Reader(wire)
    header = reader.take(80)
    need(_double(header)[::-1].hex() == expected_hash, "block_hash")
    txs = [reader.read_tx() for _ in range(reader.compact(len(wire) // 60))]
    need(reader.pos == len(wire) and txs, "block_length")
    layer = [raw(t["txid"])[::-1] for t in txs]
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [_double(a+b) for a, b in zip(layer[::2], layer[1::2])]
    need(layer[0] == header[36:68], "merkle_root")
    return header[4:36][::-1].hex(), txs


def sync(index, rpc):
    """Read a stable node snapshot. Rewind divergent suffixes before appending."""
    info = rpc("getblockchaininfo")
    need(info["chain"] == NETWORK and rpc("getblockhash", 0) == GENESIS, "wrong_network")
    head, last = info["bestblockhash"], info["blocks"]
    need(last >= index.start and rpc("getblockhash", index.start) == index.origin, "checkpoint")
    shared = min(last, index.height)
    while shared > index.start:
        if index.blocks[shared - index.start - 1]["hash"] == rpc("getblockhash", shared):
            break
        shared -= 1
    rolled_back = index.height - shared
    if rolled_back:
        index.rewind(rpc("getblockhash", shared))
    for h in range(shared + 1, last + 1):
        anchor_hash = rpc("getblockhash", h)
        parent, txs = parse_block(bytes.fromhex(rpc("getblock", anchor_hash, 0)), anchor_hash)
        index.connect(anchor_hash, parent, txs)
    need(index.tip == head == rpc("getbestblockhash"), "tip_changed_resync")
    return dict(detached=rolled_back, connected=last-shared, height=index.height, tip=head)
