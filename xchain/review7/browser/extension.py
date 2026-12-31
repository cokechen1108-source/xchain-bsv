"""Real unpacked extension on temporary test profiles, no deployed service."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from xchain.m2 import sdk
from xchain.m2.wallet import browser_qa as qa
from xchain.pr1.wallet.guard import guard
from xchain.review1.wallet.acceptance import count, message, profile
from xchain.review2.field.check import Fixture


def permissions(a):
    p = a.page
    manifest = p.evaluate('chrome.runtime.getManifest()')
    assert not manifest.get('host_permissions') and not manifest.get('optional_host_permissions')
    assert manifest['externally_connectable']['matches'] == [o+'/*' for o in (qa.ORIGIN, qa.OTHER)]
    assert 'connect-src http://127.0.0.1:39568/source;' in manifest['content_security_policy']['extension_pages']
    # All other HTTP destinations are routed to local fake pages by profile().
    for url in ('http://127.0.0.1:39569/source', 'http://127.0.0.1:39568/other'):
        assert p.evaluate('''async url=>{
          try { await fetch(url); return false }
          catch(e) { return e.name==='TypeError' }
        }''',url)
    a.origin('http://127.0.0.1:39569')
    result = a.site.evaluate('''async()=>{
      if(!globalThis.chrome?.runtime?.sendMessage)return 'unavailable'
      try {return (await request({op:'connect'})).code}
      catch {return 'rejected'}
    }''')
    assert result in ('INVALID','unavailable','rejected')
    a.origin(qa.ORIGIN)
    assert not a.site.evaluate('!!globalThis.chrome?.storage?.session')
    return result


def pair(a, token):
    p = a.page
    if p.is_hidden('#guardToken'):
        p.click('details:has(#pairGuard) summary')
    p.fill('#guardToken',token)
    p.click('#pairGuard button')
    p.wait_for_function("document.querySelector('#notice').innerText.includes('本次查账令牌')")
    assert not p.input_value('#guardToken')
    assert p.evaluate("""async expected=>{
        const {guardToken}=await chrome.storage.session.get('guardToken')
        return guardToken===expected && !JSON.stringify(await chrome.storage.local.get(null)).includes(expected)
               && !document.body.innerText.includes(expected)
    }""", token)


def check(browser, root, ext, seller):
    password = secrets.token_hex(22)
    rpc = Fixture()
    with profile(browser, root/'first', ext) as a:
        version = a.ctx.browser.version
        other = permissions(a)
        p = a.page
        assert all(s in p.inner_text('body') for s in ('专用隔离环境','关闭崩溃转储','立即锁定','关闭浏览器'))
        address = a.setup(password)
        source = dict(txid='01'*32, vout=0, value=1000000, address=address)
        rpc.coins[source['txid'],0] = source, 599
        fee = sdk.quote(sdk.payment(source,seller.address,10,1000))['fee']
        q = dict(op='pay', source=source, to=seller.address, amount=10, rate=1000)
        with guard(rpc,a.ext) as key:
            a.immediate(q, 'NODE')
            pair(a, secrets.token_hex(32))
            a.immediate(q, 'NODE')
            pair(a,key)
            a.immediate(dict(q, version=2),'INVALID')
            a.immediate(dict(q, source=dict(source,version=2)),'INVALID')
            for n in range(1,10):
                a.immediate(dict(q,amount=n),'DUST')
                a.immediate(dict(q,amount=source['value']-fee-n),'DUST')
            assert count(p) == 0
            for i, amount in enumerate((10,source['value']-fee-10)):
                coin = dict(source,vout=i)
                rpc.coins[coin['txid'],i] = coin, 599
                data = a.approve(dict(q,source=coin,amount=amount))
                assert data['transaction']['hex'].startswith('01000000')
                assert data['plan']['outputs'][i]['value']==10
                assert data['transaction']['fee']==fee and sdk.verify_share(data['plan'],data['share'])
            archive = a.download('#backup')
            assert key.encode() not in archive
            warning = p.inner_text('#notice')
            assert '移到加密的离线介质' in warning and '删除下载目录里的原文件' in warning
            proof = json.loads(a.download('#receipt'))
            rows = json.loads(archive)
            assert rows['count']==2 and proof['serial']=='2'
            assert proof['fingerprint'] == sha256(rows['records'][-1].encode()).hexdigest()
        with guard(rpc,a.ext):
            a.immediate(dict(q,source=dict(source,vout=3)),'NODE')
            assert count(p)==2
        p.click('#lock')
    with profile(browser,root/'fresh',ext) as b:
        assert b.setup(password,backup=archive)==address
        p = b.page
        p.wait_for_selector('#readonly')
        attempt = dict(serial='2',acknowledged=True)
        for extra in ({},{'fingerprint':proof['fingerprint'][:-1]},{'fingerprint':'0'*64}):
            assert not message(p,'confirmLatest',**attempt,**extra)['ok']
            assert p.is_hidden('#payments') and message(p,'state')['result']['readonly']
        p.fill('#serial','2')
        p.check('#acknowledged')
        p.fill('#fingerprint',proof['fingerprint'])
        p.click('#enable')
        p.wait_for_selector('#payments')
        assert not message(p,'state')['result']['readonly']
        p.click('#lock')
    assert not rpc.sent
    return dict(passed=True,variant=Path(ext).name,chrome=version,backend='in-memory fixture',broadcasts=0,
                hostPermissions=[],otherOrigin=other,otherPortAndPathBlocked=True,siteSessionAccess=False,
                noTokenWrongTokenAndRestartBlocked=True,tokenNotInBackup=True,
                refusedRecipientAndChange=list(range(1,10)),accepted=10,rate=1000,fee=fee,
                versionTwoRejected=True,wire=1,signed=2,offlineWarning=True,isolationWarning=True,
                freshRestore='serial, short and wrong proofs refused; complete receipt accepted')


if __name__ == '__main__':
    variant = os.environ['VARIANT']
    if not __debug__ or sdk.network != 'xchain-pq-fast-v4' or variant not in ('m2','m4'):
        raise SystemExit('unoptimized isolated test only')
    ext = (Path(os.environ['LAB'])/variant).resolve(strict=True)
    with TemporaryDirectory(dir=os.environ['TMPDIR']) as temp, qa.sync_playwright() as browser, \
            closing(sdk.create_wallet()) as seller:
        print(json.dumps(check(browser,Path(temp),str(ext),seller),indent=2))
