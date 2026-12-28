"""Native P2P identity reconstruction, explicit public data transfer and deep reorg."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import follower as f
import identity as x
import localnet as net
from test_identity_node import Scenario


def report(**fields):
    print(json.dumps(fields,sort_keys=True),flush=True)


def main():
    os.umask(0o077)
    d = os.environ['XCHAIN_DAEMON']
    root = Path(tempfile.mkdtemp(prefix='history-'))
    one, two, three = net.free_ports(3)
    with net.running(d,root/'A',p2p=one) as a:
        s = Scenario(a)
        s.bootstrap()
        with net.running(d,root/'B',p2p=two,peers=[one]) as b:
            net.wait_tip(b,s.index.tip)
            snap = root/'height100.json'
            # Invoke the public CLI in a separate process at the shared checkpoint.
            subprocess.run([sys.executable, str(Path(f.__file__)), '--data',str(root/'B'),
                            '--rpcport',str(b.port),'--save',str(snap)],check=True)
            with net.running(d,root/'C',p2p=three,peers=[one]) as c:
                net.wait_tip(c,s.index.tip)
            s.order_flow(*s.account_flow())
            net.wait_tip(b,s.index.tip)
            public = f.bundle(s.index,after=100)
            packet = root/'terms.json'
            packet.write_bytes(public)
            docs = json.loads(public)
            incomplete = x.canon(dict(docs,documents=[doc for doc in docs['documents']
                                                     if x.digest(doc)!=s.grant]))
            other, stats = f.update(b,snap,[incomplete])
            net.check(s.grant in other.missing and not other.can_publish(s.grant, other.height),
                      'missing grant should suspend publication')
            report(missing=stats['missing'],increment=stats['connected'],height=stats['height'])
            tampered = json.loads(public)
            tampered['documents'][0]['body']['expiry'] += 1
            for wrong in [dict(docs,network='other'),tampered,
                          dict(docs,documents=docs['documents']*2)]:
                before = other.fingerprint()
                try:
                    f.import_packet(other,x.canon(wrong))
                    raise AssertionError('accepted invalid packet')
                except x.Invalid:
                    net.check(before==other.fingerprint(),'non-atomic packet validation')
            f.import_packet(other,public)
            net.check(other.fingerprint()==s.index.fingerprint(),'catch-up mismatch')
            other.save(root/'paired.json')
            report(caught_up=other.fingerprint(),records=len(docs['documents']))
        s.post("claim", {"claim":s.claim},dict(order=s.order),s.split,src=s.locked,
               key=s.claim,mode=1,secret=s.reveal,expiry=s.lock_height+36)
        s.index.save(root/'claim.json')
        with net.running(d,root/'B',p2p=two) as b:
            other = x.Index.load(root/'paired.json',b('getbestblockhash'))
            s.wait(s.lock_height+36,b,other,b'refund')
            s.post("refund",{"buyer":s.cash},dict(order=s.order),[(10001,s.pay)],src=s.locked,
                   key=s.cash,mode=2,rpc=b,index=other)
            public = f.bundle(other)
        with net.running(d,root/'B',p2p=two,peers=[one]) as b:
            net.wait_tip(a,other.tip)
            synced, stats = f.update(a,root/'claim.json',[public])
            fresh,_ = f.update(b,None,[public])
            net.check(stats['detached']==1 and synced.fingerprint()==fresh.fingerprint() and
                      synced.delivery_status(s.order)=='disclosed_review' and
                      fresh.delivery_status(s.order)=='refund','disclosure lost')
            net.check(synced.state['grants'][s.grant]['revoked'],'revocation lost')
            report(refund_fork=stats,disclosed=synced.delivery_status(s.order))
            synced.save(root/'refund.json')
        with net.running(d,root/'C',p2p=three) as c:
            while c('getblockcount')<=synced.height:
                net.mine(c,s.reward,tag=b'before-identity')
            winning=c('getbestblockhash')
        with net.running(d,root/'C',p2p=three,peers=[one]) as c:
            net.wait_tip(a,winning)
            clean, stats = f.update(a,root/'refund.json')
            empty,_ = f.update(c)
            net.check(stats['detached']==synced.height-100 and
                      clean.fingerprint()==empty.fingerprint() and
                      not any(clean.state[k] for k in ('orders','accounts','grants','listings','funds')),
                      'orphaned identity or order survived')
            report(deep_reorg=stats,full_replay_match=True)


if __name__=='__main__':
    main()
