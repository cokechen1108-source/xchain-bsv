"""Exercise XCAI records against two disposable local-v2 nodes, never public peers."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest

if __package__:
    from . import identity as x, localnet as net, tx
else:
    import identity as x
    import localnet as net
    import tx


class Account:
    def __init__(self):
        self.keys = {role: x.Key() for role in x.ROLES}
        self.daily = self.keys["daily"]
        self.lock = x.credential(**self.keys, delay=3)
        self.redeem = x.account_redeem(self.lock)

    def signers(self, *roles):
        return {r: self.keys[r] for r in roles or ("daily",)}


class Scenario:
    def __init__(self, rpc):
        self.rpc = rpc
        self.cash = x.Key()
        self.pay = tx.p2pk(self.cash.public)
        self.reward = tx.lock(self.pay)
        self.docs, self.events = {}, []
        self.index = x.Index()

    def bootstrap(self):
        for _ in range(100):
            net.mine(self.rpc, self.reward)
        h1 = tx.txid(net.coinbase(1, self.reward))
        self.change = tx.Source(h1, 0, 5_000_000_000, self.pay)
        x.sync(self.index, self.rpc)

    def wait(self, height, rpc=None, index=None, tag=b""):
        rpc, index = rpc or self.rpc, index or self.index
        while rpc("getblockcount") < height:
            net.mine(rpc, self.reward, reward=1000, tag=tag)
        x.sync(index, rpc)

    def post(self, kind, roles, fields, payments=(), *, src=None, key=None, mode=0,
             secret=b"", second=None, expiry=0, expected=None, rpc=None, index=None):
        """Sign the public descriptor and the actual funding transaction separately."""
        rpc, index = rpc or self.rpc, index or self.index
        coin = src or self.change
        script, doc = x.record(kind, roles, [f"{coin.txid}:{coin.index}"], expiry, **fields)
        ref = x.digest(doc)
        self.docs[ref] = doc
        index.supply(doc)
        outputs = [(amount, tx.lock(redeem)) for amount, redeem in payments]
        if src is None:
            outputs.append((coin.value - sum(v for v, _ in outputs) - 500, self.reward))
        spend = tx.Tx([coin], outputs, expiry, script[7:])
        wire = spend.signed(key or self.cash, mode, secret, second)
        net.mine(rpc, self.reward, [wire], reward=1000)
        x.sync(index, rpc)
        tid = tx.txid(wire)
        outcome = index.receipts[tid]
        entry = dict(height=index.height, block=index.tip, transaction=tid, event=kind,
                     result=outcome, descriptor=ref)
        self.events.append(entry)
        print(json.dumps(entry, sort_keys=True), flush=True)
        net.check(outcome == (expected or kind), f"{kind} returned {outcome}")
        if src is None:
            self.change = spend.output(wire, len(outputs)-1, self.pay)
        return ref, [spend.output(wire, i, r) for i, (_, r) in enumerate(payments)]

    def account_flow(self):
        a, b, c, d = [Account() for _ in range(4)]
        owner = x.lock_id(a.lock)
        epoch, (coin, retained) = self.post("register", a.keys, dict(lock=a.lock),
                                           [(100000, a.redeem), (8000, a.redeem)])
        for old, new, co_role in [(a, b, "spare"), (b, c, "recovery")]:
            fields = dict(owner=owner, epoch=epoch, source=coin.txid + ":0", target=new.lock)
            epoch, (coin,) = self.post("rotate", old.signers("daily", co_role), fields,
                                       [(coin.value-500, new.redeem)], src=coin, key=old.daily)
        for cancel in (True, False):
            fields = dict(owner=owner, epoch=epoch, source=coin.txid + ":0", target=d.lock)
            pending = tx.pending(c.redeem, d.redeem)
            epoch, (hold,) = self.post("request", c.signers("spare", "recovery"), fields,
                                       [(coin.value-500, pending)], src=coin,
                                       key=c.keys["spare"], mode=5, secret=tx.sha(d.redeem),
                                       second=c.keys["recovery"])
            due = self.index.height + c.lock["delay"]
            self.post("register", d.keys, dict(lock=d.lock), expected="rejected:lock_taken")
            fields = dict(owner=owner, epoch=epoch)
            if cancel:
                self.wait(due-2)
                epoch, (coin,) = self.post("cancel", c.signers(), fields,
                                           [(hold.value-500, c.redeem)], src=hold,
                                           key=c.daily, mode=6)
                net.check(self.index.height == due - 1, "cancellation boundary")
            else:
                self.wait(due-1)
                epoch, (coin,) = self.post("finish", d.signers(), fields,
                                           [(hold.value-500, d.redeem)], src=hold,
                                           key=d.daily, mode=7, secret=d.redeem)
                net.check(self.index.height == due, "completion boundary")
        # A late receipt to the original lock does not follow the rotation.
        _, (late,) = self.post("register", a.keys, dict(lock=a.lock), [(999, a.redeem)],
                               expected="rejected:lock_taken")
        funds = self.index.state["funds"]
        for src in (late, retained, coin):
            point = f"{src.txid}:{src.index}"
            net.check(funds[point]["amount"] == src.value, "balance mismatch")
            net.check(funds[point]["lock"] == tx.sha(src.redeem).hex(), "wrong lock")
            net.check(self.rpc("gettxout", src.txid, src.index) is not None, "UTXO missing")
        return d, dict(owner=owner, epoch=epoch)

    def order_flow(self, merchant, principal):
        pub, claim, delivery, platform = [x.Key() for _ in range(4)]
        # Disposable reveal value only. No private keys are stored in blocks.
        self.reveal = secrets.token_bytes(32)
        content, package, identifier = [secrets.token_bytes(32) for _ in range(3)]
        registration, _ = self.post("data", merchant.signers(), dict(
            principal, item=secrets.token_hex(32), version=1, content=content.hex()))
        self.terms = dict(registration=registration, price=10001, commission=300, fee=500,
                          payee=x.key_id(merchant.daily), platform=x.key_id(platform),
                          delivery=x.key_id(delivery), claim=x.key_id(claim),
                          content=content.hex(), package=package.hex(), order=identifier.hex(),
                          secret_hash=hashlib.sha256(self.reveal).hexdigest())
        self.grant, _ = self.post("grant", merchant.signers(), dict(
            principal, terms=self.terms, publisher=x.key_id(pub), uses=2, last=300))
        publish = dict(grant=self.grant, head=self.grant, terms=self.terms)
        self.post("publish", {"publisher": delivery}, publish, expected="rejected:authority")
        self.post("publish", {"publisher": pub}, dict(publish, terms=dict(self.terms, price=1)),
                  expected="rejected:terms")
        listing, _ = self.post("publish", {"publisher": pub}, publish)
        contract = tx.escrow(identifier, self.cash.public, claim.public, platform.public,
                             tx.sha(self.reveal), 9701, 300, 500, content, package,
                             merchant.daily.public)
        self.order, (self.locked,) = self.post(
            "lock", {"buyer": self.cash}, dict(listing=listing, buyer=x.key_id(self.cash)),
            [(10501, contract)])
        self.lock_height = self.index.height
        revoked, _ = self.post("revoke", merchant.signers(), dict(grant=self.grant, head=listing))
        self.post("publish", {"publisher": pub}, dict(publish, head=revoked),
                  expected="rejected:grant_expired_or_revoked")
        self.post("deliver", {"delivery": delivery}, dict(order=self.order))
        self.post("retire", merchant.signers(), principal)
        self.post("register", merchant.keys, dict(lock=merchant.lock), expected="rejected:lock_taken")
        net.check(self.index.state["accounts"][principal["owner"]]["retired"], "retirement")
        self.wait(self.lock_height + 5)
        self.claim = claim
        self.split = [(9701, tx.p2pk(merchant.daily.public)), (300, tx.p2pk(platform.public))]


@unittest.skipUnless(os.getenv("XCHAIN_DAEMON"), "set XCHAIN_DAEMON to an isolated v2 lab binary")
class TestIdentityNode(unittest.TestCase):
    def test_live_recovery_delegation_and_reorg(self):
        root = Path(tempfile.mkdtemp(prefix="identity-node-"))
        daemon = os.environ["XCHAIN_DAEMON"]
        print("Retained data", root, flush=True)
        with net.running(daemon, root/"a") as a, net.running(daemon, root/"b") as b:
            s = Scenario(a)
            s.bootstrap()
            s.order_flow(*s.account_flow())
            shared = s.index.tip
            net.relay(a, b)
            other = x.Index().supply(*(d for ref,d in s.docs.items() if ref != s.grant))
            x.sync(other, b)
            self.assertIn(s.grant, other.missing)
            self.assertFalse(other.can_publish(s.grant, other.height))
            other.supply(s.docs[s.grant])
            self.assertEqual(s.index.fingerprint(), other.fingerprint())
            s.post("claim", {"claim": s.claim}, dict(order=s.order), s.split, src=s.locked,
                   key=s.claim, mode=1, secret=s.reveal, expiry=s.lock_height+36)
            self.assertEqual(s.index.state["orders"][s.order]["settled"], "claim")
            self.assertEqual(s.index.height, s.lock_height+6)
            s.index.save(root/"claim.json")
            s.wait(s.lock_height + 36, b, other, b"refund-fork")
            s.post("refund", {"buyer": s.cash}, dict(order=s.order), [(10001, s.pay)],
                   src=s.locked, key=s.cash, mode=2, rpc=b, index=other)
            self.assertEqual(other.height, s.lock_height+37)
            relayed = net.relay(b, a)
            stats = x.sync(s.index.supply(*s.docs.values()), a)
            self.assertEqual(stats["detached"], 1)
            self.assertEqual(stats["connected"], relayed)
            self.assertEqual(s.index.fingerprint(), other.fingerprint())
            self.assertEqual(s.index.state["orders"][s.order]["settled"], "refund")
            self.assertTrue(s.index.state["grants"][s.grant]["revoked"])
            self.assertEqual(s.index.delivery_status(s.order), "disclosed_review")
            self.assertEqual(other.delivery_status(s.order), "refund")
            s.index.save(root/"active.json")
            print(json.dumps(dict(reorg=stats, ancestor=shared,
                                  local_disclosure=s.index.delivery_status(s.order),
                                  remote_disclosure=other.delivery_status(s.order))))
        for label in ("a", "b"):
            with net.running(daemon, root/label) as rpc:
                rebuilt = x.Index().supply(*s.docs.values())
                x.sync(rebuilt, rpc)
                journal = x.Index.load(root/"active.json", rpc("getbestblockhash"))
                self.assertEqual(rebuilt.fingerprint(), journal.fingerprint())
                self.assertEqual(journal.delivery_status(s.order), "disclosed_review")
                self.assertEqual(rebuilt.delivery_status(s.order), "refund")
                self.assertEqual(rebuilt.fingerprint(), s.index.fingerprint())
                print(json.dumps(dict(restarted=label, tip=rebuilt.tip, height=rebuilt.height,
                                      fingerprint=rebuilt.fingerprint(), events=len(s.events))))


if __name__ == "__main__":
    unittest.main(verbosity=2)
