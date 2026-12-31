"""No public services. Test-only wallets, synthetic credits, no broadcast."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
import secrets
from unittest.mock import patch
import uuid

from xchain.m2 import sdk
from xchain.m4.r8.session import pairing_pipe
from xchain.pr1.wallet.guard import guard, HOST, PORT
from xchain.round3.field import wallet


def rejected(call, code=None):
    try:
        call()
    except (ValueError, TypeError) as err:
        if code:
            assert str(err) == code
    else:
        raise AssertionError('expected refusal')


def signing(buyer, seller):
    to = seller.address
    source = dict(txid='01'*32, vout=0, value=1_000_000, address=buyer.address)
    joint = dict(source, address=sdk.joint_address(buyer.address, to))

    def pay(amount):
        return sdk.payment(source, to, amount, 1000)

    fee = sdk.quote(pay(10))['fee']
    assert fee == sdk.quote(pay(10))['bytes']
    for plan in (pay(10), sdk.refund(joint,buyer.address,1000,508),
                 sdk.cumulative(joint,to,1000,1000), sdk.split(joint,1000), sdk.release(joint,to,1000)):
        rejected(lambda: sdk.sign_plan(buyer, dict(plan,version=2)))
        rejected(lambda: sdk.sign_plan(buyer, plan, 2))
        shares = [sdk.sign_plan(buyer, plan)]
        if plan['source']['address'] != buyer.address:
            shares.append(sdk.sign_plan(seller, plan))
        assert sdk.combine(plan,shares)['hex'].startswith('01000000')

    state = {'records': {}}
    # Exercise the real CLI signing path, replacing only local I/O and synthetic funding.
    def issue(amount):
        return wallet.sign_reward(None, None, 5, to, amount, 1000, None, state, buyer, lambda _: None)
    with patch.object(wallet, 'funding', return_value=source), patch('builtins.input') as approve:
        for n in range(1,10):
            for value in (n,source['value']-fee-n):
                rejected(lambda: pay(value), 'DUST')
                rejected(lambda: issue(value), 'DUST')
        assert not state['records'] and not approve.called
        approve.return_value = 'PAY'
        with patch('builtins.print'), patch.object(wallet,'save'), patch.object(wallet.os,'fsync'):
            for n, amount in enumerate((10,source['value']-fee-10)):
                source['txid'] = f'{n+1:064x}'
                result, tx = wallet.sign_reward(None, wallet.Path('.'), 5, to, amount, 1000,
                                                None, state, buyer, lambda _: None)
                assert tx['hex'].startswith('01000000') and result['outputs'][n]['value'] == 10
        assert approve.call_count == 2
    return dict(pythonSDK=True,cliSignReward=True,cliIO='mock',CLIapprovals=2,rate=1000,fee=fee,
                recipientAndChangeRefused=list(range(1,10)),accepted=10,
                versionTwoRefused=['pay','refund','cumulative','release','split'],
                extraArgumentRefused=True,wire=1)


def access():
    calls = []
    origin = 'chrome-extension://'+'a'*32
    extension = origin.split('//')[1]
    def rpc(method,*args):
        calls.append(method)
        return {'getblockchaininfo': dict(chain=sdk.network), 'getblockhash': sdk.genesis,
                'gettxout': None}[method]
    def request(token=None, extra=None, path='/source', method='POST', add=None):
        headers = {'Content-Type':'application/json','X-Wallet':extension,'Origin':origin}
        if token:
            headers['Authorization'] = 'Bearer '+token
        headers.update(extra or {})
        body = dict(nonce=str(uuid.uuid4()),txid='00'*32,vout=0,**(add or {}))
        with closing(HTTPConnection(HOST,PORT,timeout=3)) as conn:
            conn.request(method,path,json.dumps(body),headers)
            response = conn.getresponse()
            raw = response.read()
            assert not token or token.encode() not in raw
            assert not token or token not in repr(response.getheaders())
            if response.status == 200:
                assert json.loads(raw) == dict(source=None,nonce=body['nonce'],network=sdk.network,
                                               genesis=sdk.genesis)
            return response.status
    with guard(rpc,extension) as previous:
        assert request(previous) == 200
    calls.clear()
    with guard(rpc,extension) as token:
        assert len(token) == 64 and token != previous
        for bad in (None,previous,secrets.token_hex(32)):
            assert request(bad) == 401
        assert request(token,path='/write') == 401
        assert request(token,{'Origin':'http://127.0.0.1:39566'}) == 401
        assert request(token,{'Host':'127.0.0.1:39566'}) == 401
        assert request(token,{'X-Wallet':'b'*32}) == 400
        assert request(token,add={'method':'write'}) == 400
        headers = {'Access-Control-Request-Method':'POST',
                   'Access-Control-Request-Headers':'authorization,content-type,x-wallet'}
        assert request(extra=headers,method='OPTIONS') == 204
        assert request(extra=dict(headers,Origin='null'),method='OPTIONS') == 403
        assert not calls
        r,w = os.pipe()
        try:
            pairing_pipe(w)(token)
            assert os.read(r,65) == token.encode()
        finally:
            os.close(r)
        for fd in (0,1,2):
            rejected(lambda: pairing_pipe(fd))
        with open(__file__,'rb') as regular:
            rejected(lambda: pairing_pipe(regular.fileno()))
        assert request(token) == 200 and calls == ['getblockchaininfo','getblockhash','gettxout']
    return dict(missingWrongRestarted=401,wrongHostOriginRoute=401,wrongExtensionExtraField=400,
                preflight=[204,403],unauthorizedQueries=0,valid=200,allowedCalls=calls,
                noTokenEcho=True,anonymousPipe=True,consoleAndRegularFileRejected=True)


if __name__ == '__main__':
    if not __debug__ or sdk.network != 'xchain-pq-fast-v4':
        raise SystemExit('run without -O on fast test settings')
    with closing(sdk.create_wallet()) as buyer, closing(sdk.create_wallet()) as seller:
        print(json.dumps(dict(passed=True,signing=signing(buyer,seller),access=access()),indent=2))
