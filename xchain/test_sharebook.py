"""Independent worker authorization, share credit and branch reconciliation."""
import json
import os
from pathlib import Path
import secrets
import tempfile
import subprocess
import sys

from localnet import running, mine, wait_tip, free_ports, check
from pq import Key
from sharebook import ShareBook
from stratum import serve
from stratum_miner import Miner
from tx import address, lock, p2pk


def main():
    d = os.environ['XCHAIN_DAEMON']
    root = Path(tempfile.mkdtemp(prefix='sharebook-'))
    accounts = {user:secrets.token_hex(24) for user in ('north','south')}
    path = root/'work.sqlite'
    book = ShareBook(path)
    own = p2pk(Key().public)
    reward = lock(own)
    first,second = free_ports(2)
    with running(d,root/'node',p2p=first) as a, running(d,root/'peer',p2p=second,peers=[first]) as b:
        with serve(a,reward,None,None,accounts=accounts,book=book) as (_,port), \
             Miner(port,'north') as north, Miner(port,'south') as south:
            north.login(accounts['north'])
            south.subscribe()
            south.request('mining.authorize',['south',accounts['north']],expect=24)
            south.request('mining.authorize',['south',accounts['south']])
            south.wait_next(None)
            one = north.solve('share')
            north.submit(one)
            north.submit(one,expect=22)
            south.submit(one,expect=24)
            south.submit(south.solve('share'))
            south.submit(south.solve())
            tip = a('getbestblockhash')
            wait_tip(b,tip)
            before = book.summary(a)
            check(before['workers']['north']==dict(shares=1,active_blocks=0,detached=0,pending=0)
                  and before['workers']['south']==dict(shares=1,active_blocks=1,detached=0,pending=0),
                  'wrong share credit')
            print(json.dumps(before,sort_keys=True))
        a('invalidateblock',tip)
        for _ in range(2):
            mine(a,reward,tag=b'reorg')
        wait_tip(b,a('getbestblockhash'))
        after = ShareBook(path).summary(b)
        check(after['workers']['south']==dict(shares=1,active_blocks=0,detached=1,pending=0),
              'detached reward credited')
        print(json.dumps(after,sort_keys=True))
    cli = subprocess.check_output([sys.executable,str(Path(__file__).with_name('stratum.py')),
                                   '--daemon',d,'--data',str(root/'node'),'--address',address(own),
                                   '--book',str(path),'--summary'],timeout=30)
    check(json.loads(cli)==after,'unstable reconstruction')
    print('PASS two workers, duplicate isolation, reorg and offline summary after restart')


if __name__=='__main__':
    main()
