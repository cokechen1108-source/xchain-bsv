"""Offline acceptance tests 12-16, synthetic keys and real ML-DSA-44 signatures."""
import secrets
import tempfile
from copy import deepcopy
from pathlib import Path
import unittest

if __package__:
    from . import identity as x, tx
else:
    import identity as x
    import tx


def uid():
    return secrets.token_hex(32)


def roles():
    return {r: x.Key() for r in x.ROLES}


def subset(keys, *which):
    return {r: keys[r] for r in which}


def source():
    return uid() + ":0"


def protected(lock):
    return x.script_for(x.lock_id(lock))


class TestIndex(unittest.TestCase):
    def setUp(self):
        self.i = x.Index()
        self.a, self.b = roles(), roles()
        self.old, self.new = x.credential(**self.a, delay=3), x.credential(**self.b, delay=6)
        self.daily = subset(self.a, "daily")
        self.recover = subset(self.a, "spare", "recovery")
        self.owner = x.lock_id(self.old)
        self.initial, self.registration = self.emit(
            "register", self.a, lock=self.old,
            payments=[(20000, protected(self.old)), (5000, protected(self.old))])
        self.first, self.second = [self.initial["txid"] + ":" + str(i) for i in (0, 1)]
        self.block([self.initial], ["register"])
        self.base = self.i.tip

    def emit(self, kind, signers, inputs=None, payments=None, expiry=0, **fields):
        inputs = inputs or [source()]
        script, descriptor = x.record(kind, signers, inputs, expiry, **fields)
        self.i.supply(descriptor)
        payments = payments or [(100, x.payment(uid()))]
        return (x.transaction(uid(), inputs, payments + [(0, script)]), x.digest(descriptor))

    def block(self, rows, statuses):
        result = self.i.connect(uid(), self.i.tip, rows)
        self.assertEqual(result, statuses)

    def wait(self, target):
        while self.i.height < target:
            self.block([], [])

    def principal(self, **data):
        return dict(owner=self.owner, epoch=self.i.state["accounts"][self.owner]["epoch"], **data)

    def test_12_anchored_wire_registration(self):
        ordinary = x.Key()
        src = tx.Source(uid(), 17, 2000, tx.p2pk(ordinary.public))
        ins = [src.txid + ":17"]
        script, doc = x.make_sample(7, ins)
        wire = tx.Tx([src], [(1900, tx.lock(src.redeem))], 7, script[7:]).signed(ordinary)
        obs = x.parse_tx(wire)
        self.assertEqual(obs["txid"], tx.txid(wire))
        self.assertEqual(obs["inputs"], ins)
        self.assertEqual(obs["outputs"][-1], [0, script.hex()])
        result = x.verify_sample(script, doc, obs["txid"], 7, ins)
        self.i.supply(doc)
        self.block([obs], ["register"])
        self.assertIn(result["identity"], self.i.state["history"])
        for bad in (wire[:-1], wire + bytes(1), wire[:4] + b"\xfd\x01\x00" + wire[5:]):
            with self.assertRaises(x.Invalid):
                x.parse_tx(bad)
        for height, refs in [(8, ins), (7, [source()])]:
            with self.assertRaises(x.Invalid):
                x.verify_sample(script, doc, obs["txid"], height, refs)
        tampered = deepcopy(doc)
        tampered["proofs"]["daily"][1] = "00" * 2420
        with self.assertRaisesRegex(x.Invalid, "signature"):
            x.verify_sample(x.anchor(tampered), tampered, obs["txid"], 7, ins)
        tampered["body"]["network"] = "different-network"
        with self.assertRaisesRegex(x.Invalid, "domain"):
            x.verify_sample(x.anchor(tampered), tampered, obs["txid"], 7, ins)

    def test_12_public_schema_and_block_corruption(self):
        script, doc = x.make_sample(0, [source()])
        tamper = deepcopy(doc)
        tamper["body"]["fields"]["download_url"] = "synthetic-restricted-location"
        with self.assertRaisesRegex(x.Invalid, "schema"):
            self.i.supply(doc, tamper)
        self.assertNotIn(x.digest(doc), self.i.documents)
        with self.assertRaisesRegex(x.Invalid, "schema"):
            x.record("register", self.a, [source()], lock=self.old, private="synthetic")
        expired, _ = self.emit("register", self.b, expiry=1, lock=self.new)
        self.block([expired], ["rejected:expired"])
        self.assertNotIn(x.lock_id(self.new), self.i.state["accounts"])
        with self.assertRaisesRegex(x.Invalid, "parent"):
            self.i.connect(uid(), uid(), [])
        if __package__:
            from . import localnet
        else:
            import localnet
        block_hash, encoded = localnet.block(1, x.raw(x.GENESIS)[::-1], protected(self.old))
        wire = bytes.fromhex(encoded)
        self.assertEqual(x.parse_block(wire, block_hash[::-1].hex())[0], x.GENESIS)
        with self.assertRaisesRegex(x.Invalid, "merkle_root"):
            x.parse_block(wire[:-1] + bytes([1]), block_hash[::-1].hex())
        with self.assertRaisesRegex(x.Invalid, "block_hash"):
            x.parse_block(wire, uid())

    def test_12_unknown_types_missing_material_and_restart(self):
        g, terms = self.grant()
        publish, listing = self.publish(g, terms)
        self.block([publish], ["publish"])
        script = bytearray.fromhex(publish["outputs"][-1][1])
        script[12] = 0xff
        unknown = x.transaction(uid(), [source()], [(0, bytes(script))])
        self.block([unknown], ["unknown"])
        self.assertIn(unknown["txid"], self.i.unknown)
        other = x.Index()
        other.supply(*(doc for ref, doc in self.i.documents.items() if ref != g))
        for b in self.i.blocks:
            other.connect(b["hash"], b["parent"], b["txs"])
        self.assertIn(g, other.missing)
        self.assertFalse(other.can_publish(g, other.height))
        self.assertNotIn(listing, other.state["listings"])
        other.supply(self.i.documents[g])
        self.assertEqual(other.fingerprint(), self.i.fingerprint())
        job = tempfile.mkdtemp(prefix="reindex-")
        journal = Path(job) / "public.json"
        other.save(journal)
        with self.assertRaises(FileExistsError):
            other.save(journal)
        restored = x.Index.load(journal, self.i.tip)
        self.assertEqual(restored.fingerprint(), self.i.fingerprint())
        with self.assertRaises(x.Invalid):
            x.Index.load(journal, uid())
        self.assertNotRegex(journal.read_text(), r"https?://|private|seed|cookie|password")
        print("Public replay journal", journal)

    def test_13_full_lock_rotation_retirement_and_reorg(self):
        self.assertNotEqual(self.owner, x.lock_id(dict(self.old, delay=4)))
        swapped = dict(self.old, spare=self.old["recovery"], recovery=self.old["spare"])
        self.assertNotEqual(self.owner, x.lock_id(swapped))
        duplicate, _ = self.emit("register", self.a, lock=self.old)
        self.block([duplicate], ["rejected:lock_taken"])
        for second in ("spare", "recovery"):
            self.i.rewind(self.base)
            change, _ = self.emit("rotate", subset(self.a, "daily", second),
                                  [self.first], [(19990, protected(self.new))],
                                  **self.principal(source=self.first, target=self.new))
            self.block([change], ["rotate"])
            fresh = change["txid"] + ":0"
            reuse, _ = self.emit("rotate", subset(self.b, "daily", second),
                                 [fresh], [(19980, protected(self.old))],
                                 **self.principal(source=fresh, target=self.old))
            self.block([reuse], ["rejected:lock_taken"])
            retire, _ = self.emit("retire", subset(self.b, "daily"), **self.principal())
            retry, _ = self.emit("register", self.b, lock=self.new)
            self.block([retire, retry], ["retire", "rejected:lock_taken"])
            self.assertTrue(self.i.state["accounts"][self.owner]["retired"])
            self.assertEqual(self.i.state["history"][x.lock_id(self.new)], self.owner)
        self.i.rewind(self.base)
        self.assertNotIn(x.lock_id(self.new), self.i.state["history"])
        self.block([retry], ["register"])

    def test_13_another_identity_cannot_reuse_a_retired_historical_lock(self):
        retire, _ = self.emit("retire", self.daily, **self.principal())
        register, epoch = self.emit("register", self.b, lock=self.new,
                                    payments=[(3000, protected(self.new))])
        self.block([retire, register], ["retire", "register"])
        point = register["txid"] + ":0"
        fraud, _ = self.emit("rotate", subset(self.b, "daily", "recovery"), [point],
                             [(2900, protected(self.old))], owner=x.lock_id(self.new),
                             epoch=epoch, target=self.old, source=point)
        self.block([fraud], ["rejected:lock_taken"])
        self.assertEqual(self.i.state["history"][self.owner], self.owner)

    def test_14_account_roles_and_offline_reconstruction(self):
        with self.assertRaisesRegex(x.Invalid, "role_reuse"):
            x.lock_id(dict(self.old, spare=self.old["daily"]))
        target = uid()
        for role in ("spare", "recovery", "daily"):
            self.i.rewind(self.base)
            spend, _ = self.emit("spend", subset(self.a, role), [self.first],
                                 [(19990, x.payment(target))],
                                 **self.principal(source=self.first, to=target))
            self.block([spend], ["spend" if role == "daily" else "rejected:authority"])
        seeds = {r: secrets.token_bytes(32) for r in x.ROLES}
        device1 = {r: x.Key(s) for r, s in seeds.items()}
        device2 = {r: x.Key(s) for r, s in seeds.items()}
        lock = x.credential(**device1, delay=5)
        self.assertEqual(lock, x.credential(**device2, delay=5))
        a = tx.account(*(device2[r].public for r in x.ROLES), 5)
        self.assertEqual(x.account_redeem(lock), a)
        self.assertEqual(protected(lock), tx.lock(a))
        reg, _ = self.emit("register", device1, lock=lock, payments=[(7000, protected(lock))])
        self.block([reg], ["register"])
        restored = x.Index().supply(*self.i.documents.values())
        for b in self.i.blocks:
            restored.connect(b["hash"], b["parent"], b["txs"])
        self.assertEqual(restored.state["funds"][reg["txid"] + ":0"], dict(
            lock=x.lock_id(x.credential(**device2, delay=5)), amount=7000))

    def request(self, point=None, target=None):
        target = target or self.new
        point = point or self.first
        hold = x.script_for(x.pending_id(self.old, target))
        value = self.i.state["funds"][point]["amount"] - 1
        return self.emit("request", self.recover, [point], [(value, hold)],
                         **self.principal(source=point, target=target))

    def test_15_first_eligible_request_and_fork_order(self):
        req1, r1 = self.request()
        another = x.credential(**roles(), delay=2)
        req2, r2 = self.request(self.second, another)
        for first, later, winner in ((req1,req2,r1), (req2,req1,r2)):
            self.i.rewind(self.base)
            self.block([first, later], ["request", "rejected:stale_epoch"])
            self.assertEqual(self.i.state["accounts"][self.owner]["epoch"], winner)
            self.assertEqual(len(self.i.state["reserved"]), 1)

    def test_15_wait_boundaries_cancellation_and_late_refund(self):
        self.assertEqual(self.i.migration(self.owner, self.first),
                         dict(selected=self.first, amount=20000, retained=[self.second]))
        req, _ = self.request()
        pending_redeem = tx.pending(x.account_redeem(self.old), x.account_redeem(self.new))
        self.assertEqual(req["outputs"][0][1], tx.lock(pending_redeem).hex())
        self.block([req], ["request"])
        ins = [req["txid"] + ":0"]
        cancel, _ = self.emit("cancel", self.daily, ins, [(19998, protected(self.old))],
                              **self.principal())
        finish, _ = self.emit("finish", subset(self.b, "daily"), ins,
                              [(19998, protected(self.new))], **self.principal())
        claim, _ = self.emit("register", self.b, lock=self.new)
        self.block([claim], ["rejected:lock_taken"])
        before = self.i.tip
        self.block([finish], ["rejected:early_finish"])  # S+D-1
        self.i.rewind(before)
        self.block([cancel], ["cancel"])
        self.assertFalse(self.i.state["reserved"])
        self.assertNotIn(x.lock_id(self.new), self.i.state["history"])
        again, _ = self.emit("register", self.b, lock=self.new)
        self.block([again], ["register"])
        self.i.rewind(before)
        self.block([], [])
        boundary = self.i.tip
        self.block([cancel], ["rejected:late_cancel"])  # S+D
        self.i.rewind(boundary)
        wrong = deepcopy(finish)
        wrong["outputs"][0][1] = protected(self.old).hex()
        self.block([wrong], ["rejected:payment_output"])
        self.i.rewind(boundary)
        self.block([finish], ["finish"])
        refund = x.transaction(uid(), [source()], [(9, protected(self.old))])
        self.block([refund], ["transfer"])
        funds = self.i.state["funds"]
        self.assertEqual(funds[finish["txid"] + ":0"]["lock"], x.lock_id(self.new))
        self.assertEqual(funds[self.second]["lock"], self.owner)
        self.assertEqual(funds[refund["txid"] + ":0"]["lock"], self.owner)
        self.assertNotIn(self.first, funds)
        self.assertFalse(self.i.state["reserved"])

    def grant(self, uses=2, last=100):
        self.pub, self.claim, self.delivery, self.buyer, self.platform = [x.Key() for _ in range(5)]
        content = uid()
        data, registration = self.emit("data", self.daily, **self.principal(
            item=uid(), version=2, content=content))
        self.block([data], ["data"])
        terms = dict(registration=registration, price=10001, commission=300,
                     content=content, package=uid(), order=uid(), secret_hash=uid(), fee=10,
                     platform=x.key_id(self.platform), claim=x.key_id(self.claim),
                     delivery=x.key_id(self.delivery), payee=self.old["daily"])
        grant, g = self.emit("grant", self.daily, **self.principal(
            publisher=x.key_id(self.pub), terms=terms, uses=uses, last=last))
        self.block([grant], ["grant"])
        return g, terms

    def publish(self, g, terms):
        return self.emit("publish", {"publisher": self.pub}, grant=g, terms=terms,
                         head=self.i.state["grants"][g]["head"])

    def test_16_scope_expiry_final_use_and_race(self):
        g, terms = self.grant(1, 4)
        self.assertTrue(self.i.can_publish(g, 4))
        self.assertFalse(self.i.can_publish(g, 5))
        before = self.i.tip
        for field, replacement in [("price", 100), ("registration", uid()), ("payee", uid())]:
            invalid, _ = self.publish(g, dict(terms, **{field: replacement}))
            self.block([invalid], ["rejected:terms"])
            self.i.rewind(before)
        spend, _ = self.emit("spend", {"daily": self.pub}, [self.first],
                             [(19990, x.payment(uid()))], **self.principal(
                                 source=self.first, to=uid()))
        self.block([spend], ["rejected:authority"])
        self.i.rewind(before)
        pub, _ = self.publish(g, terms)
        revoke, _ = self.emit("revoke", self.daily, grant=g, head=g)
        self.block([pub, revoke], ["publish", "rejected:grant_head"])
        self.assertEqual(self.i.state["grants"][g]["remaining"], 0)
        self.i.rewind(before)
        self.block([revoke, pub], ["revoke", "rejected:grant_head"])
        self.assertTrue(self.i.state["grants"][g]["revoked"])
        self.i.rewind(before)
        self.block([], [])
        self.block([pub], ["rejected:grant_expired_or_revoked"])

    def test_16_lock_revoke_deliver_settle_and_rebuild(self):
        g, t = self.grant(1)
        pub, listing = self.publish(g, t)
        self.block([pub], ["publish"])
        again, _ = self.publish(g, t)
        self.block([again], ["rejected:exhausted"])
        buyer = x.key_id(self.buyer)
        script = x.escrow_script(t, buyer)
        independent = tx.escrow(x.raw(t["order"]), self.buyer.public, self.claim.public,
                                self.platform.public, x.raw(t["secret_hash"]), 9701, 300, 10,
                                x.raw(t["content"]), x.raw(t["package"]), self.a["daily"].public)
        self.assertEqual(script, tx.lock(independent))
        def lock():
            return self.emit("lock", {"buyer": self.buyer}, payments=[(10011, script)],
                             listing=listing, buyer=buyer)
        init, order = lock()
        self.block([init], ["lock"])
        start = self.i.height
        replay, _ = lock()
        self.block([replay], ["rejected:claim_key_reuse"])
        revoke, _ = self.emit("revoke", self.daily, grant=g, head=listing)
        self.block([revoke], ["revoke"])
        blocked, _ = lock()
        self.block([blocked], ["rejected:grant_expired_or_revoked"])
        spoof, _ = self.emit("deliver", {"delivery": self.pub}, order=order)
        ok, _ = self.emit("deliver", {"delivery": self.delivery}, order=order)
        self.block([spoof, ok], ["rejected:authority", "deliver"])
        ins = [init["txid"] + ":0"]
        split = [(9701, x.payment(t["payee"])), (300, x.payment(t["platform"]))]
        bad, _ = self.emit("claim", {"claim": self.pub}, order=order)
        fake, _ = self.emit("claim", {"claim": self.claim}, order=order)
        self.block([bad, fake], ["rejected:order_source", "rejected:order_source"])
        checkpoint = self.i.tip
        for witness, paid, reason in [(self.pub, split, "authority"),
                                      (self.claim, split[::-1], "payment_output")]:
            invalid, _ = self.emit("claim", {"claim": witness}, ins, paid, start + 36, order=order)
            self.block([invalid], ["rejected:" + reason])
            self.i.rewind(checkpoint)
        settle, _ = self.emit("claim", {"claim": self.claim}, ins, split, start + 36, order=order)
        self.block([settle], ["claim"])
        self.assertEqual(self.i.state["orders"][order]["settled"], "claim")
        follower = x.Index().supply(*self.i.documents.values())
        for b in self.i.blocks:
            follower.connect(b["hash"], b["parent"], b["txs"])
        self.assertEqual(self.i.fingerprint(), follower.fingerprint())
        self.i.rewind(checkpoint)
        self.wait(start + 36)
        refund, _ = self.emit("refund", {"buyer": self.buyer}, ins,
                              [(10001, x.payment(buyer))], order=order)
        self.block([refund], ["refund"])
        follower.supply(*self.i.documents.values())
        follower.rewind(checkpoint)
        for b in self.i.blocks[follower.height:]:
            follower.connect(b["hash"], b["parent"], b["txs"])
        self.assertEqual(self.i.fingerprint(), follower.fingerprint())
        self.assertEqual(follower.state["orders"][order]["settled"], "refund")
        self.assertTrue(follower.state["grants"][g]["revoked"])
        self.assertEqual(follower.delivery_status(order), "disclosed_review")


if __name__ == "__main__":
    unittest.main(verbosity=2)
