"""Offline RPC fixtures. Native input validity is separately exercised on the M2 node."""
from pathlib import Path
import sqlite3
from tempfile import mkdtemp
import unittest

from xchain.m2 import sdk
from xchain.m2.mining.light import hash256, txid
from xchain.m3 import credit
from xchain.m3.index import Index
from xchain.m3.sdk import build_record


class Branch:
    """Deterministic RPC fixture with synthetic block ids and real transaction bytes."""
    def __init__(self):
        self.blocks = []
        self.add()

    def add(self, *records):
        height = len(self.blocks)
        raws = [height.to_bytes(4, "little"), *records]
        digests = [hash256(raw) for raw in raws]
        while len(digests) > 1:
            if len(digests) % 2:
                digests.append(digests[-1])
            digests = [hash256(left+right) for left, right in zip(digests[::2], digests[1::2])]
        root = digests[0][::-1].hex()
        prev = self.blocks[-1]["hash"] if height else None
        ident = txid((prev+root).encode()) if height else sdk.genesis
        self.blocks.append(dict(hash=ident, height=height, previousblockhash=prev,
                                confirmations=1, merkleroot=root, num_tx=len(raws),
                                tx=[dict(txid=txid(raw), hex=raw.hex()) for raw in raws]))
        return self

    def __call__(self, method, *args):
        tip = self.blocks[-1]["hash"]
        if method == "getblockchaininfo":
            return dict(chain=sdk.network, blocks=len(self.blocks)-1, bestblockhash=tip)
        if method == "getblockhash":
            return self.blocks[args[0]]["hash"]
        if method == "getbestblockhash":
            return tip
        if method == "getblock" and args[1] == 2:
            return next(block for block in self.blocks if block["hash"] == args[0])
        raise AssertionError(method)


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.index = Index(":memory:")
        self.addCleanup(self.index.close)
        self.a, self.b = sdk.create_wallet(), sdk.create_wallet()
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)

    def source(self, owner, n):
        return dict(txid=f"{n:064x}", vout=0, address=owner.address, value=10_000_000)

    def event(self, n, owner, data):
        tx = build_record(owner, self.source(owner, n), data, 1000)
        return bytes.fromhex(tx["hex"])

    def test_same_height_reorg_shortening_and_fresh_replay(self):
        a, b = self.a, self.b
        one = self.event(1, a, credit.identity("11"*32))
        two = self.event(2, b, credit.identity("22"*32))
        offer = self.event(3, a, credit.promise(b.address, "33"*32, 12345))
        plan = sdk.payment(self.source(b, 4), a.address, 12345, 1000)
        payment = bytes.fromhex(sdk.combine(plan, [sdk.sign_plan(b, plan)])["hex"])
        paid = self.event(5, b, credit.paid(txid(offer), txid(payment)))
        original = Branch().add(one, two).add(offer, payment, paid)
        result = self.index.sync(original)
        self.assertEqual((result["records"], result["rejected"]), (4, 0))
        self.assertEqual(self.index.lookup(txid(payment), 0),
                         dict(payer=b.address, payee=a.address, value=12345, position=[2, 2]))
        self.assertEqual(self.index.history(a.address, credit.NAMESPACE, "paid", txid(offer)),
                         [self.index.get(txid(paid))])
        self.assertEqual(len(self.index.history(b.address)), 3)
        self.assertEqual(self.index.sync(original)["added"], 0)
        # Same transfers, but a payment preceding the commitment cannot attest to it.
        wrong_order = Branch().add(one, two).add(payment, offer, paid)
        changed = self.index.sync(wrong_order)
        self.assertEqual((changed["removed"], changed["added"], changed["rejected"]), (1, 1, 1))
        self.assertIsNone(self.index.get(txid(paid)))
        self.assertFalse(self.index.history(b.address, kind="paid"))
        self.assertEqual(self.index.snapshot()["rejected"][0]["reason"], "credit")
        with Index(":memory:") as fresh:
            fresh.sync(wrong_order)
            self.assertEqual(fresh.snapshot(), self.index.snapshot())
        # A branch returning to the common ancestor drops every stale derived row.
        self.assertEqual(self.index.sync(Branch().add(one, two))["removed"], 1)
        self.assertIsNone(self.index.lookup(txid(payment), 0))
        self.assertEqual(self.index.snapshot()["rejected"], [])
        self.index.sync(original)
        with Index(":memory:") as fresh:
            fresh.sync(original)
            self.assertEqual(fresh.snapshot(), self.index.snapshot())

    def test_atomic_failure_after_detach_and_partial_attach(self):
        self.index.sync(Branch().add(self.event(1, self.a, credit.identity("11"*32))))
        before = self.index.snapshot()
        new = Branch().add(self.event(2, self.b, credit.identity("22"*32))).add()

        def disconnected(method, *args):
            if method == "getblock" and args[0] == new.blocks[-1]["hash"]:
                raise ConnectionError("test interruption")
            return new(method, *args)

        def moving_tip(method, *args):
            return "ef"*32 if method == "getbestblockhash" else new(method, *args)

        for failing, error in [(disconnected, ConnectionError), (moving_tip, ValueError)]:
            with self.assertRaises(error):
                self.index.sync(failing)
            self.assertEqual(self.index.snapshot(), before)
        self.assertEqual(self.index.sync(new)["removed"], 1)
        self.assertFalse(self.index.history(self.a.address))

    def test_invalid_application_event_does_not_block_valid_sibling(self):
        claim = self.event(1, self.a, credit.link(self.b.address))
        profile = self.event(2, self.a, credit.identity("11"*32))
        status = self.index.sync(Branch().add(claim, profile))
        self.assertEqual((status["records"], status["rejected"]), (1, 1))
        self.assertIsNone(self.index.get(txid(claim)))
        self.assertEqual(self.index.history(self.b.address), [])
        self.assertEqual(self.index.history(self.a.address)[0]["txid"], txid(profile))
        self.assertEqual(self.index.snapshot()["schema_version"], 2)

    def test_wrong_network_incomplete_or_inconsistent_block(self):
        for field, value in [("num_tx", 2), ("confirmations", -1), ("previousblockhash", "ff"*32),
                             ("merkleroot", "00"*32), ("height", 7), ("tx", [])]:
            with self.subTest(field=field):
                rpc = Branch().add()
                rpc.blocks[-1][field] = value
                with self.assertRaises(ValueError):
                    self.index.sync(rpc)
                self.assertEqual(self.index.snapshot()["blocks"], [])
        wrong = Branch()
        wrong.blocks[0]["hash"] = "ff"*32
        with self.assertRaises(ValueError):
            self.index.sync(wrong)

    def test_readonly_reopen_filters_and_foreign_database(self):
        root = Path(mkdtemp(prefix="index-qa-"))
        db = root/"新库 #1.db"
        with self.assertRaises(sqlite3.OperationalError):
            Index(db, readonly=True)
        self.assertFalse(db.exists())
        item = dict(namespace="lab.events", type="receipt", ref="", content={"note": "合成样例"})
        data = self.event(1, self.a, item)
        with Index(db) as writer:
            writer.sync(Branch().add(data))
            before = writer.snapshot()
        with Index(db, readonly=True) as reader:
            self.assertEqual(reader.snapshot(), before)
            self.assertEqual(reader.get(txid(data))["content"], item["content"])
            self.assertFalse(reader.history(self.b.address))
            self.assertFalse(reader.history(namespace="unrelated"))
            with self.assertRaises(PermissionError):
                reader.sync(Branch())
        foreign = root/"foreign.db"
        conn = sqlite3.connect(foreign)
        conn.execute("CREATE TABLE unrelated (name TEXT)")
        conn.close()
        original = foreign.read_bytes()
        with self.assertRaises(sqlite3.DatabaseError):
            Index(foreign)
        self.assertEqual(original, foreign.read_bytes())


if __name__ == "__main__":
    unittest.main()
