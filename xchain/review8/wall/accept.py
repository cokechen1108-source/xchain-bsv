"""Launch path, backup and fee checks on isolated test data. No pairing via the old test helpers."""
from contextlib import contextmanager, closing
from hashlib import sha256
from inspect import getclosurevars
import json
import os
from pathlib import Path
import resource
import secrets
import subprocess
import sys
from unittest.mock import patch

from . import launch

CLI = [sys.executable, '-B', '-m', 'xchain.review8.wall.launch']
LAB = Path(os.environ['LAB'])


def limits():
    with patch.object(launch.os, 'execv') as child, patch.object(sys, 'argv',['launch','wallet']):
        for target, setup in [('setrlimit',dict(side_effect=OSError)),
                              ('getrlimit',dict(return_value=(0,1)))]:
            try:
                with patch.object(resource, target, **setup):
                    launch.main()
            except SystemExit:
                pass
            else:
                raise AssertionError('failed to stop')
        child.assert_not_called()
    launch.protect()
    child = subprocess.check_output([sys.executable,'-B','-c',
        'import resource;print(*resource.getrlimit(resource.RLIMIT_CORE))'])
    assert child.strip() == b'0 0'
    for command in launch.COMMANDS:
        run = subprocess.run([*CLI,command,'--help'],capture_output=True)
        assert run.returncode == 0 and b'--help' in run.stdout
    return dict(childCore=[0,0],failedClosed=['set','readback'],commandHelp=list(launch.COMMANDS))


def prompt(args):
    result = subprocess.run([*CLI,*args], capture_output=True)
    assert result.returncode == 0 and not result.stderr
    # No secret may appear. The launcher emits exactly these static messages.
    lines = result.stdout.decode().splitlines()
    if args[0] == 'demo':
        assert lines.pop(0) == '演示每千字节 137，低于默认 1000，可能一直没人打包。'
    assert lines == ['已核对网络、创世身份和本次查账配对。按 Ctrl+C 退出。']


def profile(page):
    from xchain.m2.wallet.browser_qa import Profile
    # Reuse only UI interactions. The real launcher owns all tabs and pairing.
    a = Profile.__new__(Profile)
    a.page, a.ctx = page, page.context
    return a


def cleared(p):
    assert p.evaluate("Array.from(document.querySelectorAll('input[type=password]')).every(i=>!i.value)")


def backups(a, root):
    p = a.page
    downloads = []
    p.on('download', lambda d: downloads.append(d.suggested_filename))
    p.evaluate("""async () => {
      const root=await navigator.storage.getDirectory()
      window.file=await root.getFileHandle('backup.json',{create:true})
      window.showSaveFilePicker=async()=>window.file
    }""")
    p.click('#pickBackup')
    p.wait_for_selector('#receipt:enabled')
    assert '读回核对一致' in p.inner_text('#notice') and not downloads
    raw = p.evaluate('async () => (await window.file.getFile()).text()').encode()
    proof = json.loads(a.download('#receipt'))
    archive = json.loads(raw)
    assert proof['serial']==str(archive['count'])
    assert proof['fingerprint']==sha256(archive['records'][-1].encode()).hexdigest()
    assert p.evaluate("""async raw=>{
      const {guardToken}=await chrome.storage.session.get('guardToken')
      return guardToken && !raw.includes(guardToken) && !document.body.innerText.includes(guardToken)
             && !JSON.stringify(await chrome.storage.local.get(null)).includes(guardToken)
    }""",raw.decode()+json.dumps(proof))
    for mode in ['cancel','write','verify','nonempty','receipt']:
        p.evaluate("""mode=>{
          window.showSaveFilePicker=async()=>{
            if(mode==='cancel') throw new DOMException('cancel','AbortError')
            if(mode==='nonempty') return window.file
            const writer={write:async()=>{if(mode==='write')throw Error()},close:async()=>{},abort:async()=>{}}
            return {name:mode==='receipt'?'receipt.json':'other.json',
                    getFile:async()=>new Blob([]),createWritable:async()=>writer}
          }
        }""", mode)
        p.click('#pickBackup')
        p.wait_for_selector('#pickBackup:enabled')
        assert ('已取消' if mode=='cancel' else '未核实') in p.inner_text('#notice')
        assert p.is_disabled('#receipt') and downloads == ['xchain-pq-receipt.json']
    assert p.evaluate('async () => (await window.file.getFile()).text()').encode() == raw
    p.evaluate("() => {window.showSaveFilePicker=undefined}")
    fallback = a.download('#pickBackup')
    assert '不支持' in p.inner_text('#notice') and json.loads(fallback) == archive
    assert downloads == ['xchain-pq-receipt.json','xchain-pq-backup.json']
    src = root/'downloaded.json'
    src.write_bytes(raw)
    directory = root/'offline'
    directory.mkdir(mode=0o700)
    command = [sys.executable, '-B', '-m','xchain.review8.wall.copy_backup']
    for path, code in [(src,0),(src,1),(root/'absent.json',1)]:
        run = subprocess.run([*command,path,directory], capture_output=True)
        assert run.returncode==code and (directory/src.name).read_bytes()==src.read_bytes()==raw
        assert ('指纹一致' if not code else '已存在' if path==src else '找不到') in (run.stdout+run.stderr).decode()
    return raw, proof


def fee_cases(a, rpc, source, seller):
    from xchain.review1.wallet.acceptance import count
    from xchain.review3.wallet.browser import fill
    p = a.page
    # A combined approval must warn for each charge, before either signature.
    before = count(p)
    fill(a,'pair',source,seller,10_000_000,rpc.height+1)
    rpc.rate=2000
    with a.ctx.expect_page() as popup:
        p.click('#review')
    window=popup.value
    window.wait_for_selector('#approve:enabled')
    rows=window.inner_text('#rows')
    assert '锁款打包门槛' in rows and '退款打包门槛' in rows and rows.count('可能一直没人打包')==2
    assert '截止前 5 块提醒' in rows and '前 3 块' in rows and '还剩 29 块' in rows
    with window.expect_event('close'):
        window.click('#cancel')
    p.wait_for_selector('#feedback:not(:empty)')
    assert '已取消' in p.inner_text('#feedback') and count(p)==before
    cases = [dict(minimum=2000, rate=1000, action='cancel-pair', low=True, added=0,
                  warnings=['parent','refund'],earlyNotice=True)]
    for threshold, rate, action in [(1000,137,'cancel'),(1000,1000,'cancel'),(1000,2000,'cancel'),
                                    (100,137,'cancel'),(2000,1000,'cancel'),(None,137,'cancel'),
                                    (1000,137,'changed'),(1000,137,'sign')]:
        before = count(p)
        rpc.rate = threshold
        p.select_option('#mode','pay')
        for key in ('txid','vout','value'):
            p.fill('#'+key,str(source[key]))
        p.fill('#amount','10000')
        p.fill('#to',seller)
        p.fill('#rate',str(rate))
        with a.ctx.expect_page() as popup:
            p.click('#review')
        window = popup.value
        window.wait_for_selector('#approve:enabled')
        text = window.inner_text('#rows')
        low = rate < (threshold if threshold is not None else 1000)
        assert '本笔打包门槛' in text and ('可能一直没人打包' in text)==low
        assert ('未读到节点当前值' in text)==(threshold is None)
        assert ('仍确认签字' in window.inner_text('#approve'))==low
        if action=='changed':
            rpc.rate = 2000
        with window.expect_event('close'):
            window.click('#cancel' if action=='cancel' else '#approve')
        if action=='sign':
            p.wait_for_selector('#result:visible')
            result=json.loads(a.download('#download'))
            assert result['plan']['rate']==rate and count(p)==before+1
        else:
            p.wait_for_selector('#feedback:not(:empty)')
            assert ('已取消' if action=='cancel' else '无法连接') in p.inner_text('#feedback')
            assert count(p)==before
        cleared(p)
        cases.append(dict(rate=rate,minimum=threshold,low=low,action=action,added=count(p)-before))
    rpc.rate = 1000
    return cases


@contextmanager
def fixture(simulated, root):
    from xchain.m2.wallet import browser_qa as qa
    from xchain.review2.field.check import Fixture, FIXTURE
    from xchain.m2 import sdk
    if simulated:
        assert sdk.network == launch.FIELD and sdk.genesis == FIXTURE
        class Fees(Fixture):
            rate=1000
            def __call__(self, method,*args):
                if method=='getsettings' and self.rate is not None:
                    return dict(minminingtxfee=self.rate/1e8)
                return super().__call__(method,*args)
        yield Fees(), None
    else:
        assert sdk.network == launch.FAST
        with qa.node(Path(os.environ['DAEMON']),root/'node',minfee='0.00001000') as rpc:
            assert rpc('getconnectioncount')==0
            yield rpc,getclosurevars(rpc).nonlocals['transport'].port
            assert rpc('getconnectioncount')==0


def order(a, rpc, simulated, root, seller, address):
    from xchain.m2.wallet import browser_qa as qa
    from xchain.review3.wallet.browser import seller_at, pair, seal, relay, pay, refused, message
    from xchain.m2 import sdk
    service=seller_at(root,seller,rpc)
    script=bytes.fromhex(sdk.lock_hex(address))
    if simulated:
        src=dict(address=address,txid='01'*32,vout=0,value=20_000_000)
        rpc.coins[src['txid'],0]=src,550
    else:
        for _ in range(qa.FIRST_REWARD+500):
            qa.mine(rpc,script)
        src=dict(address=address,txid=qa.txid(qa.coinbase(qa.FIRST_REWARD,script)),vout=0,value=qa.REWARD)
    expected=rpc('getblockchaininfo')['blocks']+1
    response=pair(a,service,src,expected,expected)
    package=seal(a,response)
    txid=relay(rpc,package,'lock')
    child=package['refund']['plan']['source']
    assert child['txid']==txid
    if simulated:
        rpc.coins.pop((src['txid'],0))
        rpc.coins[txid,0]=child,expected
        rpc.height=expected+5
    else:
        qa.mine(rpc,script,[bytes.fromhex(package['transaction']['hex'])])
        for _ in range(5):
            qa.mine(rpc,script)
    assert pay(a,service,child)>0
    refund=message(a.page,'retrieve',source=child,amount='sealed')['result']
    assert refund==package['refund']
    refused(lambda:relay(rpc,refund,'refund'))
    return expected


def browser(variant):
    from xchain.m2.wallet import browser_qa as qa
    from xchain.m2 import sdk
    from xchain.review1.wallet.acceptance import message
    from xchain.round3.field.common import loopback
    from xchain.m2.sdk.fees import node_rate
    launch.protect()
    simulated='XCHAIN_FIELD_GENESIS' in os.environ
    group=variant+('-field' if simulated else '-fast')
    root=LAB/('private-'+group)
    root.mkdir(mode=0o700)
    ext=LAB/(group if simulated else variant)
    base=['--chrome',os.environ['CHROME'],'--extension',str(ext),'--check']
    details=dict(network=sdk.network, variant=variant, simulated=simulated)
    password=secrets.token_hex(24)
    with fixture(simulated,root) as (rpc,port), closing(sdk.create_wallet()) as seller:
        options=['browser',*base,'--network',sdk.network,'--data',str(root/'node'),
                 '--port',str(port or 39001),'--profile',str(root/'profile')]
        args=launch.parser().parse_args(options)
        if simulated:
            reader=rpc
            for key,wrong in [('genesis','02'*32),('network',launch.FAST)]:
                original=getattr(reader,key)
                setattr(reader,key,wrong)
                try:
                    with launch.connected(None,args,reader):
                        raise AssertionError('wrong chain')
                except ValueError:
                    pass
                setattr(reader,key,original)
            assert not args.profile.exists()
        else:
            prompt(options)
            reader=loopback(args.data,args.port,sdk.network,sdk.genesis)
            assert node_rate(reader)==1000
        try:
            with qa.sync_playwright() as play:
                with launch.connected(play,args,reader) as pages:
                    p=pages[0]
                    a=profile(p)
                    p.fill('#password',password)
                    p.fill('#confirm',password+'!')
                    p.click('#enter')
                    p.wait_for_selector('#notice:text("两次密码不一致")')
                    cleared(p)
                    address=a.setup(password)
                    height=order(a,rpc,simulated,root,seller,address)
                    if simulated:
                        source=dict(address=address,txid='02'*32,vout=0,value=20_000_000)
                        rpc.coins[source['txid'],0]=source,550
                        details['fees']=fee_cases(a,rpc,source,seller.address)
                    raw,proof=backups(a,root)
                    p.click('#lock')
                    p.wait_for_selector('#enter:enabled')
                    cleared(p)
                    assert not message(p,'state')['result'].get('address')
                    a.setup(password+'!',unlock=True,wrong=True)
                    cleared(p)
                    details.update(height=height,signedRefundBeforeLock=True,earlyRefundRefused=True,
                                   confirmations=6,cumulative=20000,passwordCleared=True,
                                   backup=['browser-private-filesystem','cancel','write-failed',
                                           'readback-failed','nonempty','receipt','fallback'],
                                   copy=['ok','exists','absent'],pairedByLauncher=True)
                with launch.dedicated(play,args) as (p,_):
                    assert p.evaluate("async()=>!(await chrome.storage.session.get('guardToken')).guardToken")
                    assert profile(p).setup(password,unlock=True)==address
                args.profile=root/'recovery'
                with launch.connected(play,args,reader) as pages:
                    p=pages[0]
                    assert profile(p).setup(password,backup=raw)==address
                    p.wait_for_selector('#readonly')
                    p.fill('#serial',proof['serial'])
                    p.fill('#fingerprint',proof['fingerprint'])
                    p.check('#acknowledged')
                    p.click('#enable')
                    p.wait_for_selector('#payments')
                    details.update(restored=True,sessionCleared=True,encryptedProfileReopened=True)
        finally:
            if hasattr(reader,'close'):
                reader.close()
    if not simulated and variant=='m4':
        prompt(['demo',*base,'--daemon',os.environ['DAEMON'],'--web',str(LAB/'web'),
                '--profile',str(root/'demo'),'--scratch',str(root)])
        details['demo']='both roles paired, loopback only'
    return details


if __name__=='__main__':
    assert __debug__
    result=browser(os.environ['VARIANT']) if 'VARIANT' in os.environ else limits()
    print(json.dumps(dict(passed=True,**result),ensure_ascii=False))
