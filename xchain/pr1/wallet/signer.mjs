// Shared extension signer. Only its fixed loopback adapter can supply wallet inputs.
import {
  backupWallet, combine, createWallet, destroyWallet, jointAddress, members, network,
  payment, quote, readLegacyAddress, release, restoreWallet, signMessage, signPlan, split,
  verifyMessage, verifyShare
} from '../../m2/sdk/sdk.mjs'
import { createJournal, openJournal, verifyNode } from './journal.mjs'
import { append, readArchive, readPages, stage } from './storage.mjs'
import { orderDetails, verifyOrder, reserve, resume, sealRefund } from './orders.mjs'
import { feeNotice } from '../../review8/wall/notice.mjs'
import { activate } from './checkpoint.mjs'

// Only for reading an authenticated historic journal entry. Never convert
// a new signing request or modify the archived transaction or result.
const historical = address=>/^xcpq[12]:/.test(address) ? readLegacyAddress(address) : address
const originalSource = source=>({...source,address:historical(source.address)})

export function install(xcai) {
  const app = chrome.runtime.getURL('wallet.html')
  const popup = chrome.runtime.getURL('popup.html')
  const local = chrome.storage.local
  const fail = code => ({ok:false,code})
  const ok = result => ({ok:true,result})
  const need = (v,code='INVALID') => { if (!v) throw new Error(code) }
  let account, author, journal, bank, checkpoint, pending, download, deadline=0, busy=false
  chrome.action.onClicked.addListener(() => chrome.tabs.create({url:app}))

  function finish(p, response) {
    if (pending !== p) return
    pending = undefined
    clearTimeout(p.timer)
    p.reply(response)
    if (p.windowId !== undefined) chrome.windows.remove(p.windowId).catch(()=>{})
  }
  function lock() {
    if (pending) finish(pending,fail('LOCKED'))
    if (account) destroyWallet(account)
    if (author) xcai.destroyWallet(author)
    account = author = journal = bank = checkpoint = download = undefined
  }
  function checkLock() {
    if (account && Date.now() >= deadline) lock()
  }
  function current() {
    checkLock()
    need(account,'LOCKED')
    return account
  }
  function renew() {
    deadline = Date.now()+300000
    setTimeout(checkLock,300001)
  }
  function present(origin, r, account) {
    const {op, source, to, amount, rate} = r
    const keys={connect:[],recover:['source','step'],signMessage:['message'],record:['source','record','rate'],pay:['source','to','amount','rate'],
                pair:['source','seller','amount','rate','expectedHeight','margin','pause'],
                cumulative:['source','seller','amount','rate'],
                negotiated:['source','seller','rate','agreement'],
                release:['source','to','rate','share'],split:['source','rate','share']}
    need(Object.hasOwn(keys,op) && Object.keys(r).every(k=>['id','network','op',...keys[op]].includes(k)))
    const details = {origin, op, address:account.address}
    if (op==='connect') return details
    if (op==='signMessage') {
      const text = r.message
      need(typeof text==='string' && text.length && text.trim()===text && text.length<=1500 &&
           !/[\u0000-\u0009\u000b-\u001f\u007f\p{Cf}\p{Cs}]/u.test(text))
      return {...details,message:text}
    }
    if (op==='recover') {
      need(source && Object.keys(source).sort().join() === 'address,txid,value,vout')
      need(['pay','paid','deliver','honest','fraud'].includes(r.step))
      const entry=journal.get(source)
      const matches=r.step==='pay' ? entry?.op==='pay'
        : entry?.op==='record' && entry.details.record.namespace==='xchain.credit' &&
          entry.details.record.type===r.step
      need(matches && entry.origin===origin && historical(entry.details.address)===account.address &&
        historical(entry.source.address)===account.address &&
        (entry.source.address===source.address || account.address===source.address) &&
        entry.source.value===source.value, 'MISSING')
      return {...entry.details, recovery:true}
    }
    if (op==='record') {
      need(source.address===account.address && author?.address===account.address)
      const cost=xcai.quote(source,r.record,rate)
      // Reject hidden formatting that could make a public statement look different.
      need(!/[\p{Cf}\u2028\u2029]/u.test(JSON.stringify(r.record.content)))
      return {...details,plan:{source,rate},record:r.record,quote:cost}
    }
    if (['pair','cumulative','negotiated'].includes(op)) return orderDetails(details,r,journal)
    need(['pay','release','split'].includes(op))
    need(Object.keys(source).sort().join() === 'address,txid,value,vout')
    const owners = members(source.address)
    need(owners.includes(account.address) && owners.length===(op==='pay'?1:2))
    if (op!=='split') {
      try {members(to)} catch {throw Error('INVALID_TARGET')}
    }
    if (op==='pay') need(to!==account.address)
    const plan = op==='pay' ? payment(source,to,amount,rate)
      : op==='release' ? release(source,to,rate) : split(source,rate)
    if (op==='pay' && members(to).length===2) need(members(to).includes(account.address))
    if (r.share !== undefined) {
      need(op!=='pay' && r.share.publicKey !== account.publicKey && verifyShare(plan,r.share))
    }
    return {...details,plan,quote:quote(plan),hasShare:!!r.share,owners,
            locks:plan.outputs.filter(o=>members(o.address).length===2).map(o=>members(o.address))}
  }
  async function verify(d) {
    if (d.op==='connect') return []
    let minimum
    const noteRate=value=>{ minimum=value }
    if (['pair','cumulative','negotiated'].includes(d.op)) {
      d.confirmations=await verifyOrder(d,journal,noteRate)
    } else if (d.plan) {
      const source=d.plan.source
      if (!d.recovery) need(!journal.get(source) && !journal.order(source).parent, 'ALREADY_SIGNED')
      d.confirmations=await verifyNode(d.recovery ? originalSource(source) : source,false,noteRate)
    }
    if (!d.recovery) await checkpoint.writable()
    return feeNotice(d,minimum)
  }
  function ensure(p) {
    need(pending===p && p.account===current() && p.ends>Date.now(), 'CLOSED')
  }
  async function launch(p) {
    p.fees=await verify(p.details)
    ensure(p)
    const tab = await chrome.tabs.get(p.tabId)
    need(tab && !tab.discarded)
    const win = await chrome.windows.create({url:popup+'#'+p.token, type:'popup',
                                              focused:true, width:550, height:810})
    if (pending!==p) return chrome.windows.remove(win.id).catch(()=>{})
    p.windowId=win.id
  }
  function start(r, sender, reply, origin) {
    need(!pending && !busy,'BUSY')
    need(r && typeof r.op==='string' && r.network===network && typeof r.id==='string' &&
         /^[a-zA-Z0-9_-]{12,64}$/.test(r.id) && JSON.stringify(r).length<=24000)
    const a=current()
    const details=present(origin,r,a)
    const p={details,request:r,reply,account:a,tabId:sender.tab.id,
             ends:Date.now()+90000,token:crypto.randomUUID()}
    pending=p
    p.timer=setTimeout(()=>finish(p,fail('CLOSED')),90000)
    launch(p).catch(error=>finish(p,failure(error)))
  }
  function writer(validate) {
    return (d,result)=>journal.save(d,result,async (vault,item)=>{
      validate()
      download=undefined
      try {await append(checkpoint,bank,vault,item)} catch {throw Error('STORAGE')}
    })
  }
  async function authorize(p) {
    const fresh=await verify(p.details)
    need(JSON.stringify(p.fees)===JSON.stringify(fresh),'NODE')
    ensure(p)
    const d=p.details
    let result
    if (d.op==='connect') result={address:p.account.address}
    else if (d.op==='signMessage') result=signMessage(p.account,d.origin,d.message)
    else if (d.recovery) result=journal.get(d.plan.source).result
    else if (d.op==='pair') {
      busy=true
      try { result=await reserve(d,p.account,journal,writer(()=>ensure(p))) }
      finally { busy=false }
    }
    else if (d.op==='negotiated') {
      const shares=[signPlan(p.account,d.plan),p.request.agreement.share]
      result={plan:d.plan,shares,transaction:combine(d.plan,shares)}
    }
    else if (d.op==='record') {
      const {source,rate}=d.plan
      need(author?.address===p.account.address)
      const transaction=xcai.buildRecord(author,source,d.record,rate)
      need(transaction.bytes===d.quote.bytes && transaction.fee===d.quote.fee)
      result={transaction}
    }
    else {
      const share=signPlan(p.account,d.plan)
      const prior=p.request.share
      const complete=d.op==='pay'||prior!==undefined
      const transaction=complete ? combine(d.plan,prior?[prior,share]:[share]) : null
      result={share,plan:d.plan,transaction}
    }
    if (d.plan && !d.recovery && d.op!=='pair') {
      ensure(p)
      // Persist first. Closing the caller before the reply must not lose a half-signature.
      busy=true
      try {
        await writer(()=>ensure(p))(d,result)
      } finally {busy=false}
    }
    ensure(p)
    renew()
    finish(p,ok(result))
  }
  async function backup(r) {
    const owner=current()
    const receipt=await checkpoint.receipt()
    const {vault}=await local.get('vault')
    need(owner===current() && vault.bank===bank && vault.count===journal.count(),'OLD_BACKUP')
    const stamp=bank+'/'+vault.proof
    if (r.op==='backupStatus') {
      need(r.stamp===stamp,'OLD_BACKUP')
      return {}
    }
    if (r.op==='backup') {
      download=undefined
      if (!journal.needsFilter())return {vault,receipt,stamp,withheld:journal.incomplete}
      const token=crypto.randomUUID()
      download={token,stamp,offset:0,pages:journal.filteredBackup(readPages(local,vault))}
      return {token}
    }
    const stream=download
    need(stream && stream.stamp===stamp && r.token===stream.token &&
      r.offset===stream.offset,'OLD_BACKUP')
    const {value,done}=await stream.pages.next()
    need(owner===current() && stream===download,'OLD_BACKUP')
    if (!done) {
      stream.offset+=value.length
      return {records:value}
    }
    download=undefined
    return {header:value.header,receipt:{...receipt,fingerprint:value.fingerprint},stamp}
  }
  function dashboard(r, sender, reply) {
    if (r.op==='state') {
      checkLock()
      return local.get('vault').then(({vault})=>({saved:!!vault,address:account?.address,
        readonly:checkpoint?.readonly(),incomplete:journal?.incomplete}))
    }
    if (r.op==='confirmLatest'){
      current()
      need(!busy && !pending,'BUSY')
      busy=true
      return checkpoint.confirm(r.serial,r.fingerprint,r.acknowledged).then(()=>({confirmed:true})).finally(()=>{busy=false})
    }
    if (r.op==='lock') { need(!busy,'BUSY'); lock(); return {} }
    if (['backup','backupPage','backupStatus'].includes(r.op)) {
      current()
      need(!busy && !pending,'BUSY')
      busy=true
      return backup(r).finally(()=>{busy=false})
    }
    if (r.op==='list') {current();return {items:journal.list()}}
    if (r.op==='retrieve'||r.op==='sealRefund') {
      const a=current()
      need(!busy && !pending,'BUSY')
      busy=true
      const validate=()=>need(a===current(),'LOCKED')
      return (async()=>{
        if(r.op==='sealRefund'){
          need(JSON.stringify(r.response).length<=40000,'REFUND')
          await checkpoint.writable()
          return sealRefund(r.response,a,journal,writer(validate))
        }
        const entry=journal.saved(r.source,r.amount)
        need(entry && entry.op!=='offer','MISSING')
        need(!entry.result.withheld,'INCOMPLETE')
        let minimum
        await verifyNode(originalSource(entry.source),false,value=>{minimum=value})
        validate()
        if(entry.op==='pair'){
          await checkpoint.writable()
          // A power loss can leave an approved parent without a signed refund.
          // Returning an existing document never signs or requests a fee change.
          const plan=entry.result.refundPlan
          const {offer,sealed}=journal.order(plan.source)
          if (!offer && !sealed) {
            const [fee]=feeNotice({plan,quote:quote(plan)},minimum)
            if (fee.low && r.acceptFee!==fee.message)
              throw Object.assign(Error('FEE'),{hint:fee.message})
          }
          return resume(entry,a,journal,writer(validate))
        }
        return entry.result
      })().finally(()=>{busy=false})
    }
    if (r.op==='joint') return {address:jointAddress(current().address,r.other)}
    if (r.op==='request') {
      need(['pay','release','split','pair','cumulative','negotiated'].includes(r.request?.op))
      start(r.request,sender,reply,'钱包内操作')
      return null
    }
    need(['create','restore','unlock'].includes(r.op) && !account && !busy && !pending)
    need(typeof r.password==='string' && r.password.length>=12 && r.password.length<=256)
    busy=true
    return (async()=>{
      let candidate, identity
      try {
        const {vault}=await local.get('vault')
        need(!!vault===(r.op==='unlock'))
        let encrypted=r.op==='restore' ? r.backup : vault
        if (r.op==='create') {
          candidate=createWallet()
          const seed=await backupWallet(candidate,r.password)
          encrypted=await stage(local,await createJournal(seed,r.password))
        }
        const archive=await readArchive(local,encrypted)
        const log=await openJournal(archive,r.password)
        if (!candidate) candidate=await restoreWallet(log.seedVault,r.password)
        if (xcai) {
          identity=await xcai.restoreWallet(log.seedVault,r.password)
          need(identity.publicKey===candidate.publicKey && identity.address===candidate.address)
        }
        checkpoint=await activate(local,encrypted,archive,candidate,r.op==='create')
        account=candidate
        bank=encrypted.bank
        author=identity
        journal=log
        renew()
        return {address:account.address,readonly:checkpoint.readonly(),incomplete:log.incomplete}
      } finally {
        r.password=undefined
        if (candidate && candidate!==account) destroyWallet(candidate)
        if (identity && identity!==author) xcai.destroyWallet(identity)
        busy=false
      }
    })()
  }
  // Only fixed wallet-generated errors carry a human-readable reason.
  function failure(error) {
    const response=fail(errorCode(error))
    if (['PAUSED','AMOUNT','FEE'].includes(response.code) && typeof error.hint==='string')
      response.hint=error.hint
    return response
  }
  function errorCode(error) {
    return ['ORDER','FEE','REFUND','HEIGHT','PAUSED','AMOUNT','DUST','LOCKED','BUSY','ALREADY_SIGNED','CLOSED','SPENT','NODE','UNCONFIRMED','INCOMPLETE',
            'MISMATCH','MISSING','STORAGE','SEED_ONLY','INVALID_TARGET','OLD_BACKUP','UNVERIFIED'].includes(error.message)?error.message:'INVALID'
  }
  chrome.runtime.onMessageExternal.addListener((r,sender,reply)=>{
    try {
      need(sender.tab && sender.frameId===0 && !sender.id && ORIGINS.includes(sender.origin)
           && new URL(sender.url).origin===sender.origin)
      if (!xcai && r?.op==='verifyMessage') {
        need(r.network===network && typeof r.message==='string' && r.message.length<=1500 &&
             JSON.stringify(r).length<=24000)
        reply(ok({verified:verifyMessage(sender.origin,r.message,r.proof)}))
        return false
      }
      need((xcai ? ['connect','pay','record','recover'] :
            ['connect','pay','split','release','signMessage']).includes(r?.op))
      start(r,sender,reply,sender.origin)
      return true
    } catch(e) { reply(failure(e)); return false }
  })
  chrome.runtime.onMessage.addListener((r,sender,reply)=>{
    try {
      need(sender.id===chrome.runtime.id && sender.frameId===0)
      if (sender.url===app) {
        const result=dashboard(r,sender,reply)
        if (result!==null) Promise.resolve(result).then(v=>reply(ok(v)),e=>reply(failure(e)))
        return true
      }
      const p=pending
      need(p && sender.url===popup+'#'+p.token && r.token===p.token && !p.consumed)
      ensure(p)
      if (r.op==='view') {reply(ok({...p.details,fees:p.fees}));return false}
      need(r.op==='approve'||r.op==='reject')
      p.consumed=true
      if (r.op==='reject') {
        finish(p,fail('DENIED'))
        reply(ok({}))
      } else {
        authorize(p).catch(e=>finish(p,failure(e))).finally(()=>reply(ok({})))
        return true
      }
    } catch(e) { reply(failure(e)) }
    return false
  })
  chrome.windows.onRemoved.addListener(id=>{
    const p=pending
    if (p && id===p.windowId) finish(p,fail('CLOSED'))
  })
  chrome.tabs.onRemoved.addListener(id=>{
    const p=pending
    if (p && id===p.tabId) finish(p,fail('CLOSED'))
  })
  chrome.tabs.onUpdated.addListener((id,info)=>{
    const p=pending
    if (p && p.tabId===id && info.status==='loading') finish(p,fail('CLOSED'))
  })
}
