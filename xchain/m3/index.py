"""Deterministic local XCAI projection of the active, confirmed chain."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from ..m2 import sdk
from . import credit
from .chain import read_block, refund_height, scan, settlement
from .envelope import AuthorMismatch, parse_script


_SCHEMA = """
CREATE TABLE metadata (schema_version INTEGER, network TEXT, genesis TEXT);
CREATE TABLE blocks (height INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL);
CREATE TABLE payments (
    txid TEXT, vout INTEGER, payer TEXT, payee TEXT, value INTEGER,
    height INTEGER REFERENCES blocks ON DELETE CASCADE, pos INTEGER,
    PRIMARY KEY (txid, vout)
);
CREATE INDEX payments_order ON payments(height, pos, vout);
CREATE TABLE joint_locks (
    txid TEXT, vout INTEGER, address TEXT, value INTEGER, buyer TEXT,
    height INTEGER REFERENCES blocks ON DELETE CASCADE, PRIMARY KEY (txid, vout)
);
CREATE TABLE joint_spends (
    lock_txid TEXT, lock_vout INTEGER, txid TEXT, height INTEGER REFERENCES blocks ON DELETE CASCADE,
    pos INTEGER, body TEXT NOT NULL, PRIMARY KEY (lock_txid, lock_vout),
    FOREIGN KEY (lock_txid,lock_vout) REFERENCES joint_locks ON DELETE CASCADE
);
CREATE INDEX spend_id ON joint_spends(txid);
CREATE TABLE records (
    txid TEXT PRIMARY KEY, height INTEGER REFERENCES blocks ON DELETE CASCADE, pos INTEGER,
    namespace TEXT, kind TEXT, ref TEXT, body TEXT NOT NULL, UNIQUE (height, pos)
);
CREATE INDEX records_filter ON records(namespace, kind, ref);
CREATE TABLE participants (
    address TEXT, txid TEXT REFERENCES records ON DELETE CASCADE, PRIMARY KEY (address, txid)
);
CREATE INDEX participant_tx ON participants(txid);
CREATE TABLE rejected (
    txid TEXT PRIMARY KEY, height INTEGER REFERENCES blocks ON DELETE CASCADE,
    pos INTEGER, reason TEXT, UNIQUE (height, pos)
);
"""


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Index:
    """A single-threaded connection. Open a separate readonly instance for independent queries."""

    def __init__(self, path, readonly=False):
        self.readonly = readonly
        self._cache = None
        name = Path(path).absolute().as_uri() + "?mode=ro" if readonly else str(path)
        self._db = sqlite3.connect(name, uri=readonly, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA trusted_schema=OFF")
            self._db.execute("PRAGMA foreign_keys=ON")
            # v1 omitted multi-input and joint payments. Its missing rows cannot
            # be recovered by just replaying accepted application records.
            identity = (2, sdk.network, sdk.genesis)
            with self._transaction(write=not readonly):
                present = self._db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
                if not present and not readonly:
                    for statement in _SCHEMA.strip().rstrip(";").split(";"):
                        self._db.execute(statement)
                    self._db.execute("INSERT INTO metadata VALUES (?,?,?)", identity)
                    self._db.execute("PRAGMA user_version=2")
                verified = self._db.execute("SELECT schema_version,network,genesis FROM metadata").fetchall()
                if len(verified) != 1 or tuple(verified[0]) != identity:
                    raise ValueError("索引版本或网络不匹配")
                # The record format stays v2. Pre-mutual-review projections
                # lack refund timing and previously rejected valid statements.
                if self._db.execute("PRAGMA user_version").fetchone()[0] != 2:
                    raise ValueError("索引缺共签历史或互评记录，请保留原库，在新路径从完整节点重建")
        except BaseException:
            self.close()
            raise

    def close(self):
        self._cache = None
        self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def _transaction(self, write=False):
        if write and self.readonly:
            raise PermissionError("只读索引不接受同步")
        with self._db:
            self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield

    def _tip(self):
        row = self._db.execute("SELECT height,hash FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        return tuple(row) if row else (-1, None)

    def lookup(self, txid, vout):
        """Return the confirmed output as paid originally, even if subsequently spent."""
        if type(vout) is not int or not 0 <= vout < 0xffffffff or type(txid) is not str:
            return None
        row = self._db.execute("SELECT * FROM payments WHERE txid=? AND vout=?", (txid, vout)).fetchone()
        return None if not row else dict(payer=row["payer"], payee=row["payee"], value=row["value"],
                                         position=[row["height"], row["pos"]])

    def settlement(self, lock_txid, vout=0):
        if type(vout) is not int or not 0 <= vout < 0xffffffff or type(lock_txid) is not str:
            return None
        row = self._db.execute("SELECT body FROM joint_spends WHERE lock_txid=? AND lock_vout=?",
                               (lock_txid, vout)).fetchone()
        return json.loads(row[0]) if row else None

    def rejected(self, txid):
        row = self._db.execute("SELECT reason FROM rejected WHERE txid=?", (txid,)).fetchone()
        return row[0] if row else None

    def get(self, txid):
        row = self._db.execute("SELECT body FROM records WHERE txid=?", (txid,)).fetchone()
        return json.loads(row[0]) if row else None

    def history(self, address=None, namespace=None, kind=None, ref=None):
        """Chronological events authored by or verified to involve this address."""
        statement = "SELECT r.body FROM records r WHERE 1"
        args = []
        if address is not None:
            statement += " AND EXISTS(SELECT 1 FROM participants p WHERE p.txid=r.txid AND p.address=?)"
            args.append(address)
        for column, value in (("namespace", namespace), ("kind", kind), ("ref", ref)):
            if value is not None:
                statement += " AND r." + column + "=?"
                args.append(value)
        statement += " ORDER BY r.height,r.pos"
        return [json.loads(row[0]) for row in self._db.execute(statement, args)]

    def snapshot(self):
        """Logical rows in stable order, read from one SQLite snapshot."""
        def rows(query):
            return [dict(r) for r in self._db.execute(query)]

        with self._transaction():
            height, tip = self._tip()
            metadata = self._db.execute("SELECT * FROM metadata").fetchone()
            return dict(metadata, height=height, tip=tip,
                        blocks=rows("SELECT * FROM blocks ORDER BY height"),
                        payments=rows("SELECT * FROM payments ORDER BY height,pos,vout"),
                        joint_locks=rows("SELECT * FROM joint_locks ORDER BY height,txid,vout"),
                        settlements=[json.loads(r[0]) for r in self._db.execute(
                            "SELECT body FROM joint_spends ORDER BY height,pos,lock_txid,lock_vout")],
                        records=self.history(),
                        participants=rows("SELECT * FROM participants ORDER BY address,txid"),
                        rejected=rows("SELECT * FROM rejected ORDER BY height,pos"))

    def _apply(self, state, record):
        # A replayed prefix must have the same visibility as at first inclusion.
        def joint_spend(txid):
            row = self._db.execute("SELECT body FROM joint_spends WHERE txid=?", (txid,)).fetchone()
            return json.loads(row[0]) if row else None

        def lookup(txid, vout):
            output = self.lookup(txid, vout)
            if output and output["position"] <= record["position"]:
                if len(sdk.members(output['payer'])) == 2:
                    output['settlement'] = joint_spend(txid)
                return output
            return None

        return state.apply(record["txid"], record["author"], record["type"],
                           record["ref"], record["content"], lookup, joint_spend)

    def _restore(self):
        state = credit.State()
        rows = self._db.execute("SELECT body FROM records WHERE namespace=? ORDER BY height,pos",
                                (credit.NAMESPACE,))
        for row in rows:
            record = json.loads(row[0])
            if self._apply(state, record) != record["details"]:
                raise ValueError("索引与已确认事件不一致，需单独重建")
        return state

    def _record(self, state, block, position, txid, candidate):
        height, pos = position
        if candidate == "shape":
            return "shape"
        author, prev, n, script = candidate
        try:
            env = parse_script(script, prev, n, author)
        except AuthorMismatch:
            return "author"
        except ValueError:
            return "envelope"
        event = dict(env, txid=txid, author=author, height=height, blockhash=block,
                     position=position, participants=[author], details={})
        if event["namespace"] == credit.NAMESPACE:
            try:
                details = self._apply(state, event)
            except ValueError:
                return "credit"
            event.update(details=details, participants=details["participants"])
        self._db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?)",
                         (txid, height, pos, event["namespace"], event["type"],
                          event["ref"], _canonical(event)))
        self._db.executemany("INSERT INTO participants VALUES(?,?)",
                             ((address, txid) for address in event["participants"]))
        return None

    def _insert(self, rpc, state, height, previous):
        block_id, txs = read_block(rpc, height, previous)
        self._db.execute("INSERT INTO blocks VALUES(?,?)", (height, block_id))
        accepted = rejected = 0
        for pos, (txid, raw) in enumerate(txs[1:], 1):  # ignore block rewards
            (payments, candidate), inputs, outs, locks = scan(raw)
            self._db.executemany("INSERT INTO joint_locks VALUES(?,?,?,?,?,?)",
                                 ((txid, *lock, height) for lock in locks))
            for prev, vout, _ in inputs:
                lock = self._db.execute("SELECT * FROM joint_locks WHERE txid=? AND vout=?",
                                        (prev[::-1].hex(), vout)).fetchone()
                if lock:
                    fact = dict(settlement(lock, inputs, outs), txid=txid,
                                height=height, pos=pos, blockhash=block_id)
                    if fact['kind'] == 'refund':
                        earliest = refund_height(raw)
                        if earliest and lock['height'] < earliest <= height:
                            fact['refund_height'] = earliest
                    self._db.execute("INSERT INTO joint_spends VALUES(?,?,?,?,?,?)",
                                     (lock['txid'], vout, txid, height, pos, _canonical(fact)))
                    # Keep every output in settlement(). Only the seller's
                    # payment may fund credit, never change, split or refund.
                    payments = []
                    if fact['kind'] in ('full', 'partial'):
                        seller_vout = next(i for i, o in enumerate(fact['outputs'])
                                           if o['address'] == fact['seller'])
                        payments.append((seller_vout, lock['address'], fact['seller'], fact['seller_amount']))
            self._db.executemany("INSERT INTO payments VALUES(?,?,?,?,?,?,?)",
                                 ((txid, *out, height, pos) for out in payments))
            if candidate:
                reason = self._record(state, block_id, [height, pos], txid, candidate)
                if reason:
                    self._db.execute("INSERT INTO rejected VALUES(?,?,?,?)", (txid, height, pos, reason))
                    rejected += 1
                else:
                    accepted += 1
        return block_id, accepted, rejected

    def _revision(self):
        # data_version changes on commits by other connections, total_changes
        # also detects writes by this connection that bypassed sync().
        return self._db.execute("PRAGMA data_version").fetchone()[0], self._db.total_changes

    def sync(self, rpc):
        """Reconcile one branch atomically. Pin the end block, allow a growing tip."""
        # Take exclusive ownership of the mutable projection. Never expose an
        # uncommitted state on a failed RPC, rollback, or failed SQLite commit.
        cache, self._cache = self._cache, None
        with self._transaction(write=True):
            info = rpc("getblockchaininfo")
            if info["chain"] != sdk.network or rpc("getblockhash", 0) != sdk.genesis:
                raise ValueError("节点网络或创世块不匹配")
            target, expected = info["blocks"], info["bestblockhash"]
            if type(target) is not int or target < 0:
                raise ValueError("节点高度无效")
            current, tip = self._tip()
            fork = min(current, target)
            while fork >= 0:
                old = self._db.execute("SELECT hash FROM blocks WHERE height=?", (fork,)).fetchone()
                if old and old[0] == rpc("getblockhash", fork):
                    break
                if fork == 0:
                    raise ValueError("索引创世块不匹配")
                fork -= 1
            if fork < current:
                self._db.execute("DELETE FROM blocks WHERE height>?", (fork,))
                _, tip = self._tip()
            if cache is not None and fork == current and cache[:3] == (current, tip, self._revision()):
                state, records, rejected = cache[3:]
            else:
                state = self._restore()
                records = self._db.execute("SELECT count(*) FROM records").fetchone()[0]
                rejected = self._db.execute("SELECT count(*) FROM rejected").fetchone()[0]
            for h in range(fork + 1, target + 1):
                tip, ok, bad = self._insert(rpc, state, h, tip)
                records += ok
                rejected += bad
            # One RPC snapshot can be overtaken by a new tip. Only commit
            # when the pinned end block is still on the node's active branch.
            if tip != rpc("getbestblockhash"):
                latest = rpc("getblockchaininfo")
                if latest["chain"] != sdk.network or latest["blocks"] <= target:
                    raise ValueError("链头不一致，本次更新已撤销，请重试")
            if tip != expected or tip != rpc("getblockhash", target):
                raise ValueError("同步期间结束块被替换，本次更新已撤销，请重试")
            revision = self._revision()
        self._cache = target, tip, revision, state, records, rejected
        return dict(height=target, tip=tip, added=target-fork, removed=current-fork,
                    records=records, rejected=rejected)
