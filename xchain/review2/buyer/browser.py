"""Two temporary buyers (one identity), real Chrome downloads, one isolated fast-v4 node.

All passwords, signed test packages, encrypted backups and receipt details stay
in memory or the temporary profiles. Emit only assertions and public digests.
"""
from base64 import b64decode
from hashlib import pbkdf2_hmac, sha256
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from xchain.m2 import sdk
from xchain.m2.wallet import browser_qa as qa
from xchain.review1.wallet.acceptance import (
    buyer_form, count, message, profile, receipt, retrieve,
)
from xchain.review1.wallet.relay import relay

check = qa.check


def inspect(archive, password, proof=None):
    """Independent decoder. Check the actual bytes, including every link."""
    check(archive['version'] == 3 and archive['network'] == sdk.network, 'version and network')
    aes = AESGCM(pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(archive['salt']), 600000))
    prefix = sdk.network + '/signed/v3\0' + sdk.genesis + '/'

    def decode(kind, ciphertext):
        data = b64decode(ciphertext, validate=True)
        return json.loads(aes.decrypt(data[:12], data[12:], (prefix + kind).encode()))

    seed = decode('seed', archive['seed'])
    header = decode('header', archive['proof'])
    head = sha256(archive['seed'].encode()).hexdigest()
    rows = []
    for index, ciphertext in enumerate(archive['records']):
        rows.append(decode(f'entry/{index}/{head}', ciphertext))
        head = sha256(ciphertext.encode()).hexdigest()
    verifier = header.pop('receiptCheck', None)
    device = header.pop('device', 0)
    mode = header.pop('mode', None)
    check(header == dict(count=len(rows), head=head) and len(rows) == archive['count'], 'header')
    if proof:
        check(proof == dict(network=sdk.network, genesis=sdk.genesis, serial=str(len(rows)),
                            fingerprint=proof['fingerprint']), 'receipt network and count')
        if verifier is None:
            check(proof['fingerprint'] == head, 'prior release receipt')
        else:
            body = ['xchain/wallet-receipt/v1','check',sdk.network,sdk.genesis,
                    len(rows),head,proof['fingerprint']]
            if mode:
                body = ['xchain/wallet-receipt/v2','check',sdk.network,sdk.genesis,
                        len(rows),head,device,mode,proof['fingerprint']]
            check(verifier == sha256(json.dumps(body, separators=(',', ':')).encode()).hexdigest()
                  and head != proof['fingerprint'], 'independent receipt authenticates full history')
    return rows, json.dumps([seed, header, rows])


def local_archive(p):
    # Test-only access to this fresh profile, never a supported export path.
    return p.evaluate("""async () => {
        const state=await chrome.storage.local.get(null)
        const {bank,...header}=state.vault
        const records=Array.from({length:header.count},(_,n)=>state['signed:'+bank+':'+n])
        return {...header,records}
    }""")


def audit(a, password, local):
    raw, proof = receipt(a)
    archive = json.loads(raw)
    rows, plain = inspect(archive, password, proof)
    check(local_archive(a.page) == local, 'export never changes active history')
    original, _ = inspect(local, password)
    check(len(rows) == len(original), 'same count')
    check(rows == original and archive['records'] == local['records'], 'entire encrypted history retained')
    check(proof['fingerprint'] not in plain and proof['fingerprint'] not in raw.decode(), 'separate receipt')
    return raw, proof


def verify_restore(a, backup, password, proof, address):
    check(a.setup(password, backup=backup) == address, 'same owner')
    p = a.page
    p.wait_for_selector('#readonly')
    for serial, fingerprint in [(str(int(proof['serial'])-1), proof['fingerprint']),
                                (proof['serial'], '00'*32)]:
        check(message(p, 'confirmLatest', serial=serial, fingerprint=fingerprint,
                      acknowledged=True).get('code') == 'UNVERIFIED', 'bad receipt refused')
    p.fill('#serial', proof['serial'])
    p.fill('#fingerprint', proof['fingerprint'])
    p.check('#acknowledged')
    p.click('#enable')
    p.wait_for_selector('#payments')
    # Wait for the passive audit of the restored attempts before clicking
    # anything in history. It reads the same loopback node as retrieval.
    p.wait_for_selector('#pairAudit > div')
    check(not p.locator('#pairAudit').get_by_text('查账程序暂不可用',exact=False).count(),
          'passive audit failed on the isolated node')


def seal(a, response):
    p = a.page
    p.bring_to_front()
    if p.is_hidden('#refundFile'):
        p.click('#sellerReply summary')
    p.set_input_files('#refundFile', dict(name='refund.json', mimeType='application/json',
                                          buffer=json.dumps(response).encode()))
    # Extension CSP forbids eval-based polling. Wait on the visible result or
    # explicit rejection, and never log the file, signatures or signed output.
    p.click('#seal')
    p.wait_for_selector('#result:visible, #feedback:not(:empty)',timeout=20000)
    check(p.is_visible('#result'), 'refund not saved')
    return json.loads(a.download('#download'))


def run(browser, root, rpc, old, ext, seller):
    password = secrets.token_hex(24)
    with profile(browser, root/'legacy', old) as a, qa.guard(rpc, a.ext):
        address = a.setup(password)
        script = bytes.fromhex(sdk.lock_hex(address))
        for _ in range(qa.FIRST_REWARD+504):
            qa.mine(rpc, script)
        sources = [dict(address=address, value=qa.REWARD, vout=0,
                        txid=qa.txid(qa.coinbase(qa.FIRST_REWARD+n, script))) for n in range(5)]
        expected = rpc('getblockcount') + 1
        first = buyer_form(a, 'pair', sources[0], seller.address, 10000000, expected)
        legacy, ticket = receipt(a, legacy=True)
        # Simulate updating the extension in place using this temporary
        # profile's entire state, including its genuine independent checkpoint.
        profile_state = a.page.evaluate('()=>chrome.storage.local.get(null)')
        check(any(k.startswith('checkpoint:') for k in profile_state), 'legacy local checkpoint')
        rows, _ = inspect(json.loads(legacy), password, ticket)
        check(rows[0]['result']['transaction']['hex'] and rows[0]['result']['share']['signature'],
              'baseline actually exports both before sealing')
        version = a.ctx.browser.version
    with profile(browser, root/'legacy-file-only', ext) as a:
        check(a.setup(password, backup=legacy) == address, 'legacy file readable')
        check(message(a.page, 'confirmLatest', **ticket, acknowledged=True).get('code') == 'UNVERIFIED'
              and a.page.is_hidden('#payments'), 'legacy file alone cannot authorize signing')
    calls = 0

    def network_failure(name, *args):
        nonlocal calls
        # The fifth source lookup follows the durable parent append and
        # precedes any refund proof or outgoing packet. Never change node data.
        if name == 'gettxout' and args[0] == sources[1]['txid']:
            calls += 1
            if calls == 5:
                raise ConnectionError('injected interruption')
        return rpc(name, *args)

    with profile(browser, root/'active', ext) as a, qa.guard(network_failure, a.ext):
        a.page.evaluate('state=>chrome.storage.local.set(state)',profile_state)
        a.page.reload()
        a.page.wait_for_selector('#enter:enabled')
        check(a.setup(password,unlock=True) == address, 'original profile upgrade')
        check(json.loads(retrieve(a)) == dict(first,pause=30), 'same legacy signatures with default pause')
        audit(a, password, local_archive(a.page))
        with a.ctx.expect_page() as popup:
            a.site.evaluate("r=>{window.answer=null;request(r).then(reply=>window.answer=reply)}",
                            dict(op='pair', source=sources[1], seller=seller.address,
                                 amount=10000000, rate=1000, expectedHeight=expected))
        page = popup.value
        page.wait_for_selector('#approve:enabled')
        check(seller.address in page.inner_text('#rows'), 'seller shown')
        with page.expect_event('close'):
            page.click('#approve')
        a.site.wait_for_function('!!window.answer')
        check(a.site.evaluate('()=>window.answer') == dict(ok=False,code='NODE') and calls == 5,
              'failure before first outbound packet')
        local = local_archive(a.page)
        rows, _ = inspect(local, password)
        parent = rows[-1]
        check(parent['op'] == 'pair' and parent['source'] == sources[1] and
              [row['result']['stage'] for row in rows[-3:-1]] == ['approved','signing'],
              'only signed parent and interruption records')
        before, proof = audit(a, password, local)
        again, other = audit(a, password, local)
        check(again != before and proof['fingerprint'] != other['fingerprint'] and
              proof['serial'] == other['serial'] == str(len(rows)), 'each export has its own receipt')
        check(not rpc('getrawmempool'), 'no submission on failure')
        a.page.click('#lock')

    with profile(browser, root/'recover', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a, before, password, proof, address)
        check(local_archive(a.page)['records'] == local['records'] and not rpc('getrawmempool'),
              'no signing or broadcast on restore')
        row = a.page.locator('#pairAudit > div',has_text=sources[1]['txid'])
        row.locator('input[type=checkbox]').check()
        with a.page.expect_download() as item:
            row.get_by_text('按原条件继续或取回原文').click()
        second = json.loads(Path(item.value.path()).read_bytes())
        check(set(second) == {'lockPlan','refundPlan','buyerRefundShare','pause'} and
              second['refundPlan']['source']['txid'] == parent['result']['transaction']['txid'],
              'only refund request returned for the original parent')
        local = local_archive(a.page)
        check(json.loads(retrieve(a, 'pair')) == second and local_archive(a.page) == local,
              'byte-identical request after retry')
        partial, partial_proof = audit(a,password,local)
        a.page.click('#lock')

    with profile(browser, root/'finish', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a,partial,password,partial_proof,address)
        check(json.loads(retrieve(a,'pair')) == second, 'same refund request after second restore')
        session = message(a.page,'backup')['result']['stamp']
        plan = second['refundPlan']
        shares = [second['buyerRefundShare'], sdk.sign_plan(seller,plan)]
        response = dict(plan=plan,shares=shares,transaction=sdk.combine(plan,shares))
        bundle = seal(a,response)
        check(message(a.page, 'backupStatus', stamp=session).get('code') == 'OLD_BACKUP',
              'history change invalidates pending export')
        check(bundle['transaction'] == parent['result']['transaction'] and
              bundle['lockShare'] == parent['result']['share'], 'identical lock and signature')
        mixed, mixed_proof = audit(a, password, local_archive(a.page))
        a.page.click('#lock')

    with profile(browser, root/'mixed', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a, mixed, password, mixed_proof, address)
        recovered = json.loads(retrieve(a, 'pair'))
        check(recovered == bundle, 'sealed unbroadcast package available unchanged')
        tx = recovered['transaction']
        check(not rpc('getrawmempool') and relay(rpc, recovered, 'lock') == tx['txid']
              and tx['txid'] in rpc('getrawmempool'), 'real local submission after interruption')
        check(message(a.page,'pairCheck',source=sources[1])['result']['state']=='pending',
              'pending lock observed')
        qa.mine(rpc, script, [bytes.fromhex(tx['hex'])])
        check(message(a.page,'pairCheck',source=sources[1])['result']['state']=='confirmed',
              'confirmed lock observed')
        coin = rpc('gettxout', tx['txid'], 0, False)
        check(coin['confirmations'] == 1 and coin['scriptPubKey']['hex'] ==
              sdk.lock_hex(bundle['lockPlan']['outputs'][0]['address']), 'confirmed joint output')
    with profile(browser, root/'mixed', ext) as a, qa.guard(rpc, a.ext):
        check(a.setup(password, unlock=True) == address, 'reopen mixed archive after lock confirmation')
        check(json.loads(retrieve(a, 'sealed')) == response and not rpc('getrawmempool'),
              'exact refund only, no new signature or submission')
        pay = a.approve(dict(op='pay', source=sources[2], to=seller.address, amount=100000, rate=1000))
        check(sdk.verify_transaction(pay['plan'],[pay['share']],pay['transaction']), 'payment verified')
        public = os.environ['VARIANT'] == 'm4'
        if public:
            record = dict(namespace='xchain.credit', type='identity', ref='', content=dict(profile_hash='ab'*32))
            signed = a.approve(dict(op='record', source=sources[4], record=record, rate=1000))
            check(signed['transaction']['txid'] == qa.txid(bytes.fromhex(signed['transaction']['hex'])),
                  'public record signed in M4')
        start = count(a.page)
        third = buyer_form(a, 'pair', sources[3], seller.address, 10000000, rpc('getblockcount')+1)
        plan = third['refundPlan']
        shares = [third['buyerRefundShare'], sdk.sign_plan(seller,plan)]
        package = seal(a,dict(plan=plan,shares=shares,transaction=sdk.combine(plan,shares)))
        check(package['transaction']['txid'] == plan['source']['txid'], 'new order sealed')
        renewed, proof = audit(a,password,local_archive(a.page))
        rows, _ = inspect(json.loads(renewed),password,proof)
        check(rows[0]['result']['transaction']['txid'] == first['refundPlan']['source']['txid']
              and count(a.page) == start+8, 'mixed backup renewable')
        a.page.click('#lock')
    with profile(browser, root/'renewed', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a, renewed, password, proof, address)
        check(json.loads(retrieve(a,'pair')) == package, 'new sealed package restored unchanged')
    return dict(chrome=version, baselineUnsealedExportContainsLock=True,
                legacyFileReadonly=True, simulatedOriginalProfileUpgrade=True,
                wrongSerialAndFingerprintRejected=True, decodedAndAuthenticated=True,
                everyReceiptMatchesDownloadedBytes=True, restoredOriginalOffer=True,
                simulatedInterruptionAfterParent=True, originalLockUnchanged=True,
                mixedSealedUnbroadcastPackageSubmitted=True, independentPaymentVerified=True,
                publicRecordSigned=public if public else None, newOrderSealedAndRestored=True,
                mixedConfirmedLockRefundRecoveredExactly=True, renewedCount=len(rows),
                waitingPoolObserved=True, confirmedStateObserved=True,
                submittedLock=tx['txid'], confirmedJointOutput=True, height=rpc('getblockcount'))


if __name__ == '__main__':
    daemon = Path(os.environ['DAEMON']).resolve(strict=True)
    lab = Path(os.environ['LAB'])
    variant = os.environ['VARIANT']
    check(variant in ('m2','m4') and sdk.network == 'xchain-pq-fast-v4', 'local fast only')
    old, ext = lab/'old', lab/variant
    wallet = sdk.create_wallet()
    try:
        with TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp, qa.sync_playwright() as browser:
            root = Path(tmp)
            with qa.node(daemon, root/'node') as rpc:
                check(not rpc('getconnectioncount') and rpc('getblockhash', 0) == sdk.genesis, 'isolated')
                result = run(browser, root, rpc, str(old), str(ext), wallet)
                check(not rpc('getconnectioncount'), 'no peers')
    finally:
        sdk.destroy_wallet(wallet)
    print(json.dumps(dict(passed=True, network=sdk.network, peers=0, variant=variant,
                          binaries={k:sha256(path.read_bytes()).hexdigest() for k, path in
                                    [('daemon', daemon), ('baseline', old/'worker.js'),
                                     ('worker', ext/'worker.js'), ('wallet', ext/'wallet.js')]},
                          **result), indent=2))
