"""Only generated test coins. Never reuse a previous node directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import localnet as net
from pq import Key
from tx import Source, Tx, address, lock, p2pk, txid
from wallet_submit import Refused, client, process


def denied(fn, name):
    try:
        fn()
    except (Refused,ValueError):
        print('PASS reject', name)
        return
    raise AssertionError(name)


def main():
    root = Path(tempfile.mkdtemp(prefix='wallet-submit-'))
    data = root / 'node'
    payer, recipient = Key(), Key()
    redeem = p2pk(payer.public)
    home = lock(redeem)
    destination = p2pk(recipient.public)
    target = address(destination)
    amount = 50000
    with net.running(os.environ['XCHAIN_DAEMON'],data) as node:
        rpc, chain = client(data, node.port)
        for _ in range(101):
            net.mine(node,home)
        def pay(height, fee=1000, expiry=110):
            src = Source(txid(net.coinbase(height,home)),0,5000000000,redeem)
            return Tx([src],[(amount,lock(destination)),(src.value-amount-fee,home)],expiry).signed(payer)
        raw = pay(1)
        path = root / 'payment.hex'
        path.write_text(raw.hex())
        args = [sys.executable,'-B',str(Path(__file__).with_name('wallet_submit.py')),
                '--file',str(path),'--datadir',str(data),'--port',str(node.port),
                '--amount',str(amount),'--recipient',target,'--expiry','110']
        def cli(*extra):
            return json.loads(subprocess.check_output(args+list(extra)))
        preview = cli()
        net.check(preview['status']=='preview' and preview['txid']==txid(raw) and
                  preview['change']==4999949000 and not node('getrawmempool') and
                  not list(chain.glob('.wallet-submit-*')), 'preview changed state')
        print('PASS preview without writes')
        def run(wire=raw, dst=target, value=amount, expiry=110, expected=None, fn=rpc):
            return process(fn,chain,wire,dst,value,expiry,expected)
        denied(lambda:run(dst=address(redeem)), 'wrong payee')
        denied(lambda:run(value=amount+1),'amount')
        denied(lambda:run(pay(1,fee=2000)),'fee')
        denied(lambda:run(expiry=109),'wrong expiry')
        denied(lambda:run(pay(1,expiry=101),expiry=101),'expired')
        denied(lambda:run(pay(3)),'immature')
        denied(lambda:run(expected='0'*64),'wrong txid')
        denied(lambda:run(raw[:1400]+bytes([raw[1400]^1])+raw[1401:]),'signature')
        denied(lambda:run(fn=lambda *x:dict(chain='wrong')),'foreign chain')
        calls=[]
        def lost(method,*args):
            if method=='sendrawtransaction':
                calls.append(method)
                raise TimeoutError()
            return rpc(method,*args)
        other=pay(2)
        for _ in range(2):
            denied(lambda:run(other,expected=txid(other),fn=lost),'uncertain receipt or previous reservation')
        net.check(len(calls)==1 and not node('getrawmempool'),'automatic retry')
        print('PASS timeout blocks a second send')
        ack=cli('--submit-txid',txid(raw))
        net.check(ack['status']=='accepted' and node('getrawmempool')==[txid(raw)],'not accepted')
        denied(lambda:run(expected=txid(raw)),'already in mempool')
        net.mine(node,home,[raw])
        net.check(node('gettxout',txid(raw),0)['scriptPubKey']['hex']==lock(destination).hex(),'missing payee')
        denied(lambda:run(expected=txid(raw)),'already in block')
        print('PASS single CLI send and mined payment',txid(raw))


if __name__=='__main__':
    main()
