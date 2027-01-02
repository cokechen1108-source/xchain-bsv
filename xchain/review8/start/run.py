"""Round-eight startup checks. Real nodes are always fast, loopback and disposable."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from xchain.review5.blocks import check, lab, log
from xchain.round3.field.common import MiningPaused
from xchain.round3.field.pool import guarded_mining_rpc
from .permit import process_identity


def pause_probe(source, peer, lock):
    """Synthetic mining pause on the receiver only. Both fast nodes and reads are real."""
    def paused():
        raise MiningPaused('模拟暂停出块')

    stamp = peer('getblockheader', lab.GENESIS)['time']
    read = guarded_mining_rpc(peer, stamp, gate=paused)
    for height in (6, 7):
        try:
            read('getblocktemplate')
        except MiningPaused:
            pass
        else:
            raise AssertionError('paused receiver acquired a template')
        txid = lab.double(lab.coinbase(height, lock))[::-1].hex()
        coin = read('gettxout', txid, 0, False)
        check(read('getblockcount') == height and coin and coin['confirmations'] == 1,
              'paused receiver must still read the local test reward')
        if height == 6:
            tip = lab.mine(source, lock)
            lab.wait(lambda: read('getbestblockhash') == tip, 'paused receiver must sync')
    log('fast-mining-pause', gate='simulated', transport='loopback', heights=[6, 7],
        blockedTemplates=2, confirmedRewardReads=2, sameTip=True)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--scratch', type=Path, required=True)
    args = cli.parse_args()
    os.umask(0o077)
    check(__debug__ and not lab.FIELD and lab.LOAD == '0' and lab.HOST == '127.0.0.1',
          'isolated fast nodes only')
    base = args.scratch.resolve(strict=True)
    check(base == args.scratch and base.stat().st_uid == os.getuid() and
          not base.stat().st_mode & 0o077, 'private scratch only')
    root = Path(tempfile.mkdtemp(prefix='startup-', dir=base))
    daemon = Path(os.environ['DAEMON']).resolve(strict=True)
    subprocess.run([sys.executable, '-B', '-m', 'xchain.review8.start.checks'],
                   env=dict(os.environ, XCHAIN_FIELD_GENESIS='1'.zfill(64),
                            TMPDIR=str(root)), check=True)
    first, second = lab.ports(2)
    with closing(lab.Key()) as key, lab.node(daemon, root/'first', first) as source:
        lab.EPOCH = int(time.time()) - 120*7
        for _ in range(6):
            tip = lab.mine(source, lab.keylock(key))
        check(source('getblockcount') == 6 and source('getconnectioncount') == 0,
              'source must already have six blocks, no peer yet')
        blank = root/'joining'
        blank.mkdir(mode=0o700)
        check(not any(blank.iterdir()), 'joining data must start empty')
        started = time.monotonic()
        with lab.node(daemon, blank, second, first) as peer:
            lab.wait(lambda: peer('getbestblockhash') == tip, 'join by local P2P only')
            for data in (root/'first', blank):
                pid = int((data/lab.CHAIN/'bitcoind.pid').read_text().strip())
                check(process_identity(pid, daemon)['supervisor'] == os.getpid(),
                      'expected a live fast child of this test')
            info = peer('getblockchaininfo')
            check(peer('getconnectioncount') == 1 and source('getconnectioncount') == 1
                  and info['blocks'] == info['headers'] == source('getblockcount') == 6
                  and peer('getblockhash', 0) == source('getblockhash', 0) == lab.GENESIS
                  and peer('getblockhash', 1) == source('getblockhash', 1)
                  and info['bestblockhash'] == source('getbestblockhash') == tip,
                  'chain mismatch')
            log('fast-join', binary=sha256(daemon.read_bytes()).hexdigest(), chain=lab.CHAIN,
                sourceBeforeJoin=6, originalPeers=0, verifiedChildren=2, joiningDirectoryEmpty=True,
                connected=1, headers=info['headers'], blocks=info['blocks'], sameGenesis=True,
                sameFirstBlock=True, sameTip=tip, joinSeconds=round(time.monotonic()-started, 3))
        # Verify that the data survived stopping the joining process. Start a
        # fresh process on the same directory without resubmitting any block.
        with lab.node(daemon, blank, second, first) as restarted:
            lab.wait(lambda: restarted('getconnectioncount') == 1, 'restart peer')
            template = restarted('getblocktemplate')
            check(restarted('getbestblockhash') == template['previousblockhash'] == tip
                  and restarted('getblockcount') == 6 and template['height'] == 7,
                  'reopened node cannot build on the synchronized tip')
            log('fast-restart', sameDirectory=True, blocks=6, templateHeight=template['height'],
                templateBuildsOnSyncedTip=True)
            pause_probe(source, restarted, lab.keylock(key))
    log('shutdown', cleanExit=True, nodes=2, processes=3)


if __name__ == '__main__':
    main()
