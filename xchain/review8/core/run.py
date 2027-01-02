"""Real local transport, simulated disconnects, read-only inventory and signing boundaries."""
import argparse
from contextlib import closing, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import time
import secrets
import subprocess
from unittest.mock import Mock, patch

from xchain.m2 import sdk
from xchain.review1.ops.gateway import signed
from xchain.review7.node.policy import no_override, lab
from xchain.review8.seller.check import Order
from xchain.round3.field import wallet
from . import inventory, pool, transport, small


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError('unexpected acceptance')


def terminal():
    previous = signal.getsignal(signal.SIGALRM)
    with patch.object(wallet.sys.stdin,'isatty',return_value=True), \
            patch('builtins.input', side_effect=lambda prompt: time.sleep(.4)):
        try:
            wallet.terminal_input('fixture',.015)
        except TimeoutError:
            assert signal.getsignal(signal.SIGALRM) == previous
            assert signal.getitimer(signal.ITIMER_REAL)[0] == 0
        else:
            raise AssertionError('unlocked wait')
    print(json.dumps(dict(idleSeconds=wallet.terminal_input.__defaults__[0],shortened=.015,
                          expired=True,timerRestored=True)),flush=True)


def sdk_boundary(base):
    target = base/'sdk.mjs'
    subprocess.run([Path(os.environ['NODE_PATH'])/'esbuild/bin/esbuild',Path(__file__).with_name('sdk.mjs'),
                    '--bundle','--platform=node','--format=esm','--outfile='+str(target)], check=True)
    subprocess.run(['node',target], check=True)
    assert [sdk.fee_check(1000, n, 1000)['low'] for n in (999,1000,1001)] == [True,False,False]
    assert [sdk.fee_check(1000, 900, r)['low'] for r in (1,10000,None)] == [False,True,True]
    assert sdk.node_rate(Mock(side_effect=TimeoutError())) is None
    assert sdk.fee_check(1000,900)['fallback']
    with closing(sdk.create_wallet()) as a, closing(sdk.create_wallet()) as b:
        source = dict(txid=secrets.token_hex(32),vout=0,address=a.address,value=1000000)
        plan = sdk.payment(source,b.address,10,1000)
        share = sdk.sign_plan(a,plan)
        valid = sdk.combine(plan,[share])
        assert signed(valid['hex']) == valid['txid']
        for amount in (0,1,9):
            reject(sdk.payment,source,b.address,amount,1000)
            plan['outputs'][0]['value'] = amount
            reject(sdk.sign_plan,a,plan)
            reject(sdk.combine,plan,[share])
            raw = bytearray.fromhex(valid['hex'])
            raw[-96:-88] = amount.to_bytes(8,'little')
            reject(signed,raw.hex())
        out = io.StringIO()
        with patch.object(wallet, 'funding',return_value=source), patch('builtins.input',return_value=''), \
                patch.object(sdk,'sign_plan') as sign, redirect_stdout(out):
            for amount in (0,1,9,1000):
                reject(wallet.sign_reward,Mock(side_effect=TimeoutError()),base,5,b.address,amount,
                       137,None,dict(records={}),a,Mock())
            sign.assert_not_called()
        assert '可能一直没人打包' in out.getvalue() and '默认' in out.getvalue()
        secret = secrets.token_hex(16)
        with patch.object(wallet,'getpass',return_value=secret), \
                patch.object(wallet,'load',side_effect=ValueError('fixture')):
            try:
                wallet.open_vault(base)
            except ValueError as exc:
                tb = exc.__traceback__
                while tb:
                    if tb.tb_frame.f_code.co_name=='open_vault':
                        assert 'password' not in tb.tb_frame.f_locals
                    tb = tb.tb_next
            else:
                raise AssertionError('failed password not detected')
    print(json.dumps(dict(python=True, cli=True, gateway=True, invalidRejected=[0,1,9],
                          fallback=True, cancelledSignatures=0, failedPasswordLocalCleared=True)), flush=True)


def local_files(base):
    with closing(sdk.create_wallet()) as a, closing(sdk.create_wallet()) as b:
        order = Order(a,b)
        order.receive(50000)
        order.rpc.height = order.deadline-3
        order.live.tick(order.coin)
        tx = order.refund['transaction']
        packet = base/'packet.json'
        packet.write_text(json.dumps(dict(network=sdk.network, transaction=tx)))
        damaged = base/'damaged'
        damaged.write_text('invalid-test')
        paths = [*order.snapshot(),packet,damaged,order.receipt,order.path]
        def state():
            return [hashlib.sha256(f.read_bytes()).digest() for f in paths]
        before = state()
        reads = []
        def rpc(name,*args):
            reads.append(name)
            if name=='getsettings':
                return dict(minminingtxfee='0.00010000')
            if name=='getrawmempool':
                return {}
            if name=='gettxout':
                return dict(confirmations=10)
            return order.rpc(name,*args)
        with patch.object(sdk,'sign_plan') as sign:
            result = inventory.inventory(rpc,order.root,[packet,damaged],True)
            sign.assert_not_called()
        assert state()==before and 'sendrawtransaction' not in reads
        assert len(result['incomplete']) == 1 and tx['hex'] not in json.dumps(result)
        rows = result['transactions']
        assert {'退款','付款'} <= {r['type'] for r in rows} and len(rows)==3
        assert all(r['low'] and r['status']=='已上链' for r in rows)
        print(json.dumps(dict(ledger=True, simulatedTip=True, payment=True, refund=True,
                              public=True, badInputs=1, inputsUnchanged=len(paths), signatures=0,
                              broadcasts=0),ensure_ascii=False),flush=True)


def actual(base):
    with closing(lab.Key()) as key, no_override(os.environ['DAEMON'],base/'node',lab.ports(1)[0]) as rpc:
        lock = lab.keylock(key)
        assert sdk.node_rate(rpc)==1000
        for _ in range(506):
            lab.mine(rpc,lock)
        raw = []
        for height,fee in [(5, 1000),(6,10000)]:
            coin = lab.double(lab.coinbase(height,lock))
            item = lab.signed_tx(key,[(coin,0,lab.REWARD)],[(lab.REWARD-fee,lock)])
            assert rpc('sendrawtransaction',item.hex())==lab.txid(item)
            raw.append(item)
        def read(name,*args):
            assert name in ('getsettings','getblockchaininfo','getblockhash','getrawmempool',
                            'getrawtransaction','gettxout')
            return rpc(name,*args)
        result = inventory.inventory(read,mempool=True)
        assert not result['incomplete'] and {r['low'] for r in result['transactions']}=={False,True}
        assert {r['fee'] for r in result['transactions']}=={1000,10000}
        lab.mine(rpc,lock,raw[1:])
        full = base/'public.json'
        full.write_text(json.dumps(dict(bytes=len(raw[1]), txid=lab.txid(raw[1]), hex=raw[1].hex(), fee=10000)))
        mark = hashlib.sha256(full.read_bytes()).digest()
        after = inventory.inventory(read,public=[full],mempool=True)
        assert hashlib.sha256(full.read_bytes()).digest()==mark
        assert not after['incomplete'] and {r['status'] for r in after['transactions']}=={'等待中','已上链'}
        print(json.dumps(dict(realFast=True, readOnly=True, statuses=after['transactions']),
                         ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--scratch',type=Path,required=True)
    root=parser.parse_args().scratch
    assert __debug__ and not lab.FIELD and lab.CHAIN==lab.FAST_CHAIN
    pool.run()
    transport.run(root)
    terminal()
    sdk_boundary(root)
    local_files(root)
    actual(root)
    small.run(root)


if __name__=='__main__':
    main()
