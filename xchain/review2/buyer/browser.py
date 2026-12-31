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
    check(header == dict(count=len(rows), head=head) and len(rows) == archive['count'], 'header')
    if proof:
        check(proof == dict(network=sdk.network, genesis=sdk.genesis, serial=str(len(rows)),
                            fingerprint=proof['fingerprint']), 'receipt network and count')
        if verifier is None:
            check(proof['fingerprint'] == head, 'prior release receipt')
        else:
            body = ['xchain/wallet-receipt/v1','check',sdk.network,sdk.genesis,
                    len(rows),head,proof['fingerprint']]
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


def audit(a, password, local, withheld):
    raw, proof = receipt(a)
    archive = json.loads(raw)
    rows, plain = inspect(archive, password, proof)
    check(local_archive(a.page) == local, 'export never changes active history')
    original, _ = inspect(local, password)
    check(len(rows) == len(original), 'same count')
    for i, entry in enumerate(original):
        if i in withheld:
            result = entry['result']
            check(result['transaction']['hex'] not in plain and result['share']['signature'] not in plain,
                  'no lock wire or lock signature in any decrypted field')
            safe = dict(withheld=True, lockId=result['transaction']['txid'], refundPlan=result['refundPlan'])
            check(rows[i] == dict(entry, result=safe), 'same reserved input and original lock id')
        else:
            check(rows[i] == entry, 'keep unrelated rows and all sealed signatures')
    check((archive['records'] != local['records']) == bool(withheld), 'only project when necessary')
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


def restricted(a, source, seller, response):
    p = a.page
    p.wait_for_selector('#incomplete')
    check(p.is_visible('#payments') and p.is_enabled('#backup') and
          '人工核对' in p.inner_text('#incomplete'), 'order warning survives activation')
    before = local_archive(p)
    request = dict(op='pair', source=source, seller=seller, amount=10000000, rate=1000,
                   expectedHeight=response['plan']['expectedHeight'], network=sdk.network,
                   id=secrets.token_hex(12))
    for op, args in [
            ('request', dict(request=request)), ('request', dict(request=dict(request, rate=2000))),
            ('retrieve', dict(source=source)), ('sealRefund', dict(response=response))]:
        check(message(p, op, **args) == dict(ok=False, code='INCOMPLETE'), op)
    a.immediate(dict(op='pay', source=source, to=seller, amount=100000, rate=1000), 'ALREADY_SIGNED')
    check(not message(p, 'state')['result']['readonly'] and local_archive(p) == before, 'no new rows')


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
    with profile(browser, root/'active', ext) as a, qa.guard(rpc, a.ext):
        a.page.evaluate('state=>chrome.storage.local.set(state)',profile_state)
        a.page.reload()
        a.page.wait_for_selector('#enter:enabled')
        check(a.setup(password,unlock=True) == address, 'original profile upgrade')
        check(json.loads(retrieve(a)) == dict(first,pause=30), 'same legacy signatures with default pause')
        audit(a, password, json.loads(legacy), {0})
        second = buyer_form(a, 'pair', sources[1], seller.address, 10000000, expected)
        check(set(second) == {'lockPlan','refundPlan','buyerRefundShare','pause'} and second['pause'] == 30, 'request only')
        local = local_archive(a.page)
        original, _ = inspect(local, password)
        before, proof = audit(a, password, local, {0, 2})
        again, other = audit(a, password, local, {0, 2})
        check(again != before and proof['fingerprint'] != other['fingerprint'] and
              proof['serial'] == other['serial'] == '4', 'each independent receipt matches its export')
        a.page.reload()
        a.page.wait_for_selector('#dashboard')
        check(json.loads(retrieve(a)) == second and local_archive(a.page) == local, 'page reload')
    responses = []
    for request in (first, second):
        plan = request['refundPlan']
        shares = [request['buyerRefundShare'], sdk.sign_plan(seller, plan)]
        responses.append(dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares)))
    for i in range(2):
        with profile(browser, root/'missing', ext) as a, qa.guard(rpc, a.ext):
            if not i:
                verify_restore(a, before, password, proof, address)
            else:
                check(a.setup(password, unlock=True) == address, 'same account after restart')
            restricted(a, sources[1], seller.address, responses[1])
            reexported, new_proof = receipt(a)
            check(json.loads(reexported)['records'] == json.loads(before)['records']
                  and new_proof != proof, 're-export keeps records and uses its own independent receipt')
            inspect(json.loads(reexported),password,new_proof)
            check(local_archive(a.page) == json.loads(before) and not rpc('getrawmempool'),
                  'no new lock id, signature or broadcast')
    with profile(browser, root/'active', ext) as a, qa.guard(rpc, a.ext):
        check(a.setup(password, unlock=True) == address and local_archive(a.page) == local and
              json.loads(retrieve(a)) == second, 'restart keeps original local bytes')
        session = message(a.page, 'backup')['result']['token']
        bundle = seal(a, responses[1])
        check(message(a.page, 'backupPage', token=session, offset=0).get('code') == 'OLD_BACKUP',
              'concurrent history change stops pending export')
        mixed, mixed_proof = audit(a, password, local_archive(a.page), {0})
        old_bundle = seal(a, responses[0])
        for i, item in [(0, old_bundle), (2, bundle)]:
            check(item['transaction'] == original[i]['result']['transaction'] and
                  item['lockShare'] == original[i]['result']['share'], 'identical lock and signature')
        after, ticket = audit(a, password, local_archive(a.page), set())
    with profile(browser, root/'complete', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a, after, password, ticket, address)
        check(json.loads(retrieve(a, 'pair')) == bundle, 'recover sealed package without re-signing')
    with profile(browser, root/'mixed', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a, mixed, password, mixed_proof, address)
        restricted(a, sources[0], seller.address, responses[0])
        recovered = json.loads(retrieve(a, 'pair'))
        check(recovered == bundle, 'sealed unbroadcast package available unchanged')
        tx = recovered['transaction']
        check(not rpc('getrawmempool') and relay(rpc, recovered, 'lock') == tx['txid']
              and tx['txid'] in rpc('getrawmempool'), 'real local lock submission from mixed archive')
        qa.mine(rpc, script, [bytes.fromhex(tx['hex'])])
        coin = rpc('gettxout', tx['txid'], 0, False)
        check(coin['confirmations'] == 1 and coin['scriptPubKey']['hex'] ==
              sdk.lock_hex(bundle['lockPlan']['outputs'][0]['address']), 'confirmed joint output')
    with profile(browser, root/'mixed', ext) as a, qa.guard(rpc, a.ext):
        check(a.setup(password, unlock=True) == address, 'reopen mixed archive after lock confirmation')
        restricted(a, sources[0], seller.address, responses[0])
        check(json.loads(retrieve(a, 'sealed')) == responses[1] and
              local_archive(a.page) == json.loads(mixed) and not rpc('getrawmempool'),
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
        projected, updated = audit(a, password, local_archive(a.page), {start})
        rows, plain = inspect(json.loads(projected),password,updated)
        check(rows[0]['result']['lockId'] == first['refundPlan']['source']['txid'] and
              original[0]['result']['transaction']['hex'] not in plain and
              original[0]['result']['share']['signature'] not in plain, 'old reservation retained')
        plan = third['refundPlan']
        shares = [third['buyerRefundShare'], sdk.sign_plan(seller,plan)]
        package = seal(a,dict(plan=plan,shares=shares,transaction=sdk.combine(plan,shares)))
        check(package['transaction']['txid'] == plan['source']['txid'], 'new order sealed')
        restricted(a, sources[0], seller.address, responses[0])
        renewed, proof = receipt(a)
        rows, _ = inspect(json.loads(renewed),password,proof)
        check(rows[0]['result']['withheld'] and count(a.page) == start+3, 'mixed backup renewable')
    with profile(browser, root/'renewed', ext) as a, qa.guard(rpc, a.ext):
        verify_restore(a, renewed, password, proof, address)
        restricted(a, sources[0], seller.address, responses[0])
        check(json.loads(retrieve(a,'pair')) == package, 'new sealed package restored unchanged')
    return dict(chrome=version, baselineUnsealedExportContainsLock=True,
                legacyFileReadonly=True, simulatedOriginalProfileUpgradeAndFilter=True,
                wrongSerialAndFingerprintRejected=True, decodedAndAuthenticated=True,
                initialOmittedParentsPerExport=[1, 2, 2, 1, 0], initialSerials=[2, 4, 4, 5, 6],
                everyReceiptMatchesDownloadedBytes=True, receiptCannotOverrideMissingLock=True,
                writableAfterReceiptAndRestart=True, missingOrderResignBlocked=True,
                noNewLockIdForMissingOrder=True, partialExportInvalidated=True,
                mixedSealedUnbroadcastPackageSubmitted=True, independentPaymentVerified=True,
                publicRecordSigned=public if public else None, newOrderSealedAndRestored=True,
                reexportedMissingLockStillWithheld=True, renewedCount=len(rows),
                mixedConfirmedLockRefundRecoveredExactly=True, mixedArchiveUnchangedAfterRecovery=True,
                activeBytesEqualAfterReloadAndRestart=True, sealedSignaturesAndWireEqual=True,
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
