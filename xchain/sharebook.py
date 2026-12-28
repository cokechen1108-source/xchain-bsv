"""Test pool accounting. Shares are work records, never a payout instruction."""
from contextlib import closing
from pathlib import Path
import sqlite3
import os

import localnet as net
from light import require


class ShareBook:
    def __init__(self, path):
        self.path = Path(path)
        parent = self.path.parent
        require(parent.is_dir() and parent.stat().st_uid == os.getuid()
                and not parent.stat().st_mode & 0o077 and not self.path.is_symlink(),
                'use a dedicated private accounting directory')
        if self.path.exists():
            require(self.path.is_file() and self.path.stat().st_uid==os.getuid() and
                    not self.path.stat().st_mode & 0o077,'unexpected share database')
        else:
            os.close(os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS shares(
                        digest TEXT PRIMARY KEY, worker TEXT NOT NULL, job TEXT NOT NULL,
                        parent TEXT NOT NULL, height INTEGER NOT NULL,
                        status TEXT NOT NULL CHECK(status IN ('pending','block','share')))""")

    def add(self, digest, worker, job, parent, height, is_block):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO shares VALUES(?,?,?,?,?,?)',
                       (digest,worker,job,parent,height,'pending' if is_block else 'share'))

    def confirm(self, digest):
        with closing(sqlite3.connect(self.path)) as db, db:
            result = db.execute("UPDATE shares SET status='block' WHERE digest=? AND status='pending'",
                                (digest,))
            require(result.rowcount==1,'unknown candidate')

    def summary(self, rpc):
        """Re-evaluate against a stable active branch. Never count ambiguous submissions twice."""
        info = rpc('getblockchaininfo')
        require(info['chain']==net.CHAIN and rpc('getblockhash',0)==net.GENESIS, 'wrong chain')
        hashes = {}
        def active(height):
            if height > info['blocks']:
                return None
            if height not in hashes:
                hashes[height] = rpc('getblockhash',height)
            return hashes[height]
        workers = {}
        with closing(sqlite3.connect(self.path)) as db:
            for digest,user,parent,height,state in db.execute(
                    'SELECT digest,worker,parent,height,status FROM shares ORDER BY rowid'):
                row = workers.setdefault(user,dict(shares=0,active_blocks=0,detached=0,pending=0))
                if state=='share':
                    label = 'shares' if active(height-1)==parent else 'detached'
                elif active(height)==digest:
                    label = 'active_blocks'
                else:
                    label = 'pending' if state=='pending' else 'detached'
                row[label] += 1
        require(rpc('getbestblockhash')==info['bestblockhash'],'tip changed, refresh summary')
        return dict(workers=workers,height=info['blocks'],tip=info['bestblockhash'])
