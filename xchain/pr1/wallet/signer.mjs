// Shared extension signer. Only its fixed loopback adapter can supply wallet inputs.
import { availableInput, readBack, reconcile, rememberLegacy } from './reconcile.mjs'
import {
  genesis, publicAddress, backupWallet, combine, createWallet, destroyWallet, jointAddress, members, network,
  payment, quote, readLegacyAddress, release, restoreWallet, signMessage, signPlan, split,
  verifyMessage, verifyShare
} from '../../m2/sdk/sdk.mjs'
import { createJournal, openJournal, verifyNode } from './journal.mjs'
import { append, readArchive, readPages, stage } from './storage.mjs'
import { orderDetails, verifyOrder, reserve, resume, sealRefund } from './orders.mjs'
import { webOrder, verifyWebOrder, orderSteps } from './web-orders.mjs'
import { activate } from './checkpoint.mjs'

// Only for reading an authenticated historic journal entry. Never convert
// a new signing request or modify the archived transaction or result.
const historical = address=>/^xcpq[12]:/.test(address) ? readLegacyAddress(address) : address
const originalSource = source=>({...source,address:historical(source.address)})

import {freezeLead,assertOpen,controlDetails,inspectControl,exchange,inspectRefund,paymentMessage,status} from './settlement.mjs'

const immediateControls=['freeze','orderStatus','pauseOrder','device']
const decisions=['refundRequest','refundOnly','resumePayment','resumeSplit']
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
  const available=source=>availableInput(local,journal,source)
  async function migrateMarker(owner) {
    if(!checkpoint.readonly())await rememberLegacy(local,journal,writer(()=>need(current()===owner,'LOCKED')))
  }
  async function closeOrder(order,reason,claimId=null) {
    if(order.closed)return
    const {origin,result:{refundPlan:{source}}}=order.parent
    const owner=current()
    await checkpoint.writable()
    await writer(()=>need(owner===current(),'LOCKED'))(
      {op:'closed',origin,plan:{source}},{reason,claimId})
  }
  // This notice is not a transaction, an authorization to pay, or evidence
  // of confirmation. It can only make the matching order more restrictive.
  async function closure(r,origin) {
    need(!busy && !pending,'BUSY')
    current()
    need(r.network===network && /^[a-zA-Z0-9_-]{12,64}$/.test(r.id) &&
      typeof r.id==='string' && JSON.stringify(r).length<=9000 &&
      Object.keys(r).sort().join()==='id,network,notice,op' &&
      Object.keys(r.notice).sort().join()==='claimId,lockId,proof')
    const {lockId,claimId,proof}=r.notice
    need([lockId,claimId].every(v=>typeof v==='string' && /^[0-9a-f]{64}$/.test(v)))
    const order=journal.order({txid:lockId,vout:0})
    need(order.sealed && (origin==='钱包内操作'||order.parent.origin===origin),'MISSING')
    need(verifyMessage('https://checkout.xchain.invalid',
      [network,genesis,'closed',lockId,claimId].join('/'),proof) &&
      publicAddress(proof.publicKey)===order.parent.details.seller,'ORDER')
    need(!order.closed?.result.claimId || order.closed.result.claimId===claimId,'ORDER')
    busy=true
    try {
      await closeOrder(order,'seller',claimId)
      return {closed:true}
    } finally {busy=false}
  }
  function preempt(r,origin) {
    need(!busy,'BUSY')
    current()
    const ctx=inspectControl(r,origin,journal)
    if(!pending || r.op==='orderStatus')return
    const d=pending.details
    need(['cumulative','proportional'].includes(d.op) && d.plan.source.txid===ctx.source.txid,'BUSY')
    finish(pending,fail('FROZEN'))
  }
  async function control(r,origin) {
    preempt(r,origin)
    const a=current()
    busy=true
    try {
      return await exchange(r,origin,journal,a,checkpoint,writer(()=>need(a===current(),'LOCKED')))
    } finally {busy=false}
  }
  function present(origin, r, account) {
    if(decisions.includes(r.op))return controlDetails(r,origin,journal)
    const {op, source, to, amount, rate} = r
    const keys={connect:[],recover:['source','step'],signMessage:['message'],record:['source','record','rate'],pay:['source','to','amount','rate'],
                pair:['source','seller','amount','rate','expectedHeight','margin','pause'],
                cumulative:['source','seller','amount','rate','previousRate'],
                proportional:['source','seller','sellerBps','rate'],sealRefund:['response'],
                release:['source','to','rate','share'],split:['source','rate','share']}
    need(Object.hasOwn(keys,op))
    if(op==='recover' && orderSteps.includes(r.step))keys.recover.push('amount','rate','sellerBps')
    const signing=['pay','record','pair','cumulative','proportional','release','split'].includes(op)
    if(signing) {
      need(!Object.hasOwn(r,'version') || r.version===1,'VERSION')
      keys[op].push('version')
    }
    need(Object.keys(r).every(k=>['id','network','op',...keys[op]].includes(k)))
    const details = {origin, op, address:account.address}
    if(origin!=='钱包内操作' && ['pair','recover','sealRefund'].includes(op)) {
      if(op!=='sealRefund')need(source && Object.keys(source).sort().join()==='address,txid,value,vout')
      const existing=webOrder(r,origin,account,journal)
      if(existing)return existing
    }
    if(signing)need(Number.isSafeInteger(rate) && rate>=WALLET_MIN_RATE && rate<=100000000,'FEE_RATE')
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
    if (['pair','cumulative','proportional'].includes(op)) return orderDetails(details,r,journal)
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
    if (d.op==='connect') return
    if (d.control) {
      await checkpoint.writable()
      d.confirmations=await verifyNode(d.plan.source)
      return
    }
    if(!d.action)assertOpen(journal,d)
    if (d.action)return verifyWebOrder(d,journal,checkpoint)
    if (['pair','cumulative','proportional'].includes(d.op)) {
      if(d.op==='pair' && !journal.get(d.plan.source))await available(d.plan.source)
      try {
        d.confirmations=await verifyOrder(d,journal)
        // Do not rely on delivery of a file to know the automatic freeze window.
        if(d.op!=='pair')need(d.height+d.confirmations-1<d.deadline-freezeLead,'PAUSED')
      }
      catch(error) {
        // A missing output before the first confirmed bid can simply mean
        // the lock hasn't arrived. Don't close those orders prematurely.
        if(error.message==='SPENT' && d.op!=='pair' && !checkpoint.readonly()) {
          const order=journal.order(d.plan.source)
          if(order.amount || order.proportional) {
            busy=true
            try {await closeOrder(order,'spent')} finally {busy=false}
          }
        }
        throw error
      }
    } else if (d.plan) {
      const source=d.plan.source
      if (!d.recovery) need(!journal.get(source) && !journal.order(source).parent, 'ALREADY_SIGNED')
      if (!d.recovery)await available(source)
      d.confirmations=await verifyNode(d.recovery ? originalSource(source) : source)
    }
    if (!d.recovery) await checkpoint.writable()
  }
  function ensure(p) {
    need(pending===p && p.account===current() && p.ends>Date.now(), 'CLOSED')
  }
  async function launch(p) {
    await verify(p.details)
    ensure(p)
    const tab = await chrome.tabs.get(p.tabId)
    need(tab && !tab.discarded)
    const win = await chrome.windows.create({url:popup+'#'+p.token, type:'popup',
                                              focused:true, width:550, height:810})
    if (pending!==p) return chrome.windows.remove(win.id).catch(()=>{})
    p.windowId=win.id
  }
  function start(r, sender, reply, origin) {
    if(decisions.includes(r?.op))preempt(r,origin)
    need(!pending && !busy,'BUSY')
    need(r && typeof r.op==='string' && r.network===network && typeof r.id==='string' &&
         /^[a-zA-Z0-9_-]{12,64}$/.test(r.id) && JSON.stringify(r).length<=(r.op==='sealRefund'?41000:24000))
    const a=current()
    const details=present(origin,r,a)
    if(!details.action)assertOpen(journal,details)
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
      try {
        await append(checkpoint,bank,vault,item)
        if(['attempt','pair','offer','sealed','control','proportional','cumulative','closed'].includes(d.op)) {
          try {await readBack(local,bank,vault,item)}
          catch(error) {
            // The storage commit may have succeeded. Never continue from stale memory.
            lock()
            throw error
          }
        }
      } catch {throw Error('STORAGE')}
    })
  }
  async function authorize(p) {
    await verify(p.details)
    ensure(p)
    const d=p.details
    let result
    if(!d.action)assertOpen(journal,d)
    if (d.control) {
      busy=true
      try {
        result=await exchange(p.request,d.origin,journal,p.account,checkpoint,writer(()=>ensure(p)))
      } finally {busy=false}
    }
    else if (d.op==='connect') result={address:p.account.address}
    else if (d.op==='signMessage') result=signMessage(p.account,d.origin,d.message)
    else if (d.action) {
      busy=true
      try {
        const save=writer(()=>ensure(p))
        if (d.action==='seal')result=await sealRefund(p.request.response,p.account,journal,save)
        else if (d.op==='pair')result=await resume(journal.get(d.plan.source),p.account,journal,save)
        else result=journal.saved(d.plan.source,d.key).result
      } finally {busy=false}
    }
    else if (d.recovery) result=journal.get(d.plan.source).result
    else if (d.op==='pair') {
      busy=true
      try {
        await available(d.plan.source)
        ensure(p)
        result=await reserve(d,p.account,journal,writer(()=>ensure(p)))
      } finally { busy=false }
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
      if(d.op==='cumulative')result.message=paymentMessage(p.account,journal,d.plan,share)
      // One atomic journal row commits the buyer freeze and split proof.
      // Neither can be exported if the row fails to commit.
      if(d.op==='proportional'){
        result.frozen=true
        result.message=paymentMessage(p.account,journal,d.plan,share,'split')
      }
    }
    if (d.plan && !d.control && !d.recovery && d.op!=='pair') {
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
    if(r.op!=='backupStatus')await migrateMarker(owner)
    need(r.op!=='handover'||r.acknowledged===true,'UNVERIFIED')
    const {vault}=await local.get('vault')
    need(owner===current() && vault.bank===bank && vault.count===journal.count(),'OLD_BACKUP')
    if (r.op!=='backupStatus')await journal.verifyPages(readPages(local,vault))
    const mode=await checkpoint.exportMode(r.op==='handover')
    const stamp=bank+'/'+vault.proof+'/'+mode
    if (r.op==='backupStatus') {
      need(r.stamp===stamp,'OLD_BACKUP')
      return {}
    }
    const exported=await journal.exportReceipt(vault,mode)
    need(owner===current(),'LOCKED')
    return {...exported,stamp,withheld:journal.incomplete}
  }
  function dashboard(r, sender, reply) {
    if (r.op==='state') {
      checkLock()
      return local.get('vault').then(({vault})=>({saved:!!vault,address:account?.address,
        readonly:checkpoint?.readonly(),incomplete:journal?.incomplete,
        retired:checkpoint?.retired(),device:journal?.device(),upgraded:checkpoint?.upgraded(),
        recovery:journal?.recoveryInfo()}))
    }
    if (r.op==='restoreWithheld'){
      const a=current()
      need(!busy && !pending,'BUSY')
      busy=true
      return (async()=>{
        await checkpoint.writable()
        const source=r.packet?.refund?.plan?.source
        need(source && JSON.stringify(r.packet).length<=65536,'REFUND')
        const {parent}=journal.order(source)
        need(parent?.result.withheld && parent.details.address===a.address,'INCOMPLETE')
        await writer(()=>need(current()===a,'LOCKED'))(
          {op:'restoreWithheld',origin:parent.origin,plan:{source}},{packet:r.packet})
        return {restored:true}
      })().finally(()=>{busy=false})
    }
    if (r.op==='confirmLatest'){
      current()
      need(!busy && !pending,'BUSY')
      busy=true
      return checkpoint.confirm(r.serial,r.fingerprint,r.acknowledged)
        .then(()=>({confirmed:true,device:journal.device()})).finally(()=>{busy=false})
    }
    if (r.op==='lock') { need(!busy,'BUSY'); lock(); return {} }
    if (['backup','handover','backupStatus'].includes(r.op)) {
      current()
      need(!busy && !pending,'BUSY')
      busy=true
      return backup(r).finally(()=>{busy=false})
    }
    if (r.op==='list') {current();return {items:journal.list()}}
    if(['pairAudit','pairCheck','pairCancel','pairContinue','pairImport'].includes(r.op)) {
      const owner=current()
      if(r.op==='pairAudit')return reconcile(r,journal,owner,null)
      need(!busy && !pending,'BUSY')
      busy=true
      return (async()=>{
        await checkpoint.writable()
        await migrateMarker(owner)
        const check=()=>need(current()===owner,'LOCKED')
        const result=await reconcile(r,journal,owner,writer(check))
        check()
        return result
      })().finally(()=>{busy=false})
    }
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
        need(entry && !['offer','closed','attempt','control','restoreWithheld'].includes(entry.op),'MISSING')
        need(!entry.result.withheld,'INCOMPLETE')
        if(['pair','cumulative','proportional'].includes(entry.op)) {
          await verifyWebOrder({...entry.details,lockId:entry.result.transaction?.txid},journal,checkpoint)
        } else await verifyNode(originalSource(entry.source))
        validate()
        if(entry.op==='pair'){
          await checkpoint.writable()
          return resume(entry,a,journal,writer(validate))
        }
        return entry.result
      })().finally(()=>{busy=false})
    }
    if (r.op==='orders') {
      current()
      return journal.orders().map(source=>({lockId:source.txid,...status(journal,source)}))
    }
    if(r.op==='inspectRefund'){
      need(!busy && !pending && JSON.stringify(r.receipt).length<=40000,'REFUND')
      return inspectRefund(r.receipt,current(),journal)
    }
    if(immediateControls.includes(r.op))return control(r,'钱包内操作')
    if (r.op==='closure')return closure(r,'钱包内操作')
    if (r.op==='joint') return {address:jointAddress(current().address,r.other)}
    if (r.op==='request') {
      need(['pay','release','split','pair','cumulative','proportional',...decisions].includes(r.request?.op))
      start(r.request,sender,reply,'钱包内操作')
      return null
    }
    const upgrading=r.op==='upgrade'
    need(!busy && !pending && (upgrading ? account && checkpoint.readonly() && !checkpoint.retired() :
      ['create','restore','unlock'].includes(r.op) && !account))
    need(typeof r.password==='string' && r.password.length>=12 && r.password.length<=256)
    busy=true
    return (async()=>{
      let candidate, identity
      try {
        const {vault}=await local.get('vault')
        need(!!vault===(r.op==='unlock'||upgrading))
        let encrypted=r.op==='restore'||upgrading ? r.backup : vault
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
        let prior
        if (upgrading) {
          need(candidate.publicKey===current().publicKey && encrypted.bank!==bank &&
            log.importedMode()!=='legacy' && journal.coveredBy(log),'OLD_BACKUP')
          prior=await checkpoint.importing()
        }
        const next=await activate(local,encrypted,archive,candidate,r.op==='create',log,r.op==='restore'||upgrading,prior)
        if (upgrading)lock()
        checkpoint=next
        account=candidate
        bank=encrypted.bank
        author=identity
        journal=log
        renew()
        try {await migrateMarker(candidate)}
        catch(error){lock();throw error}
        return {address:account.address,readonly:checkpoint.readonly(),incomplete:log.incomplete}
      } finally {
        if (candidate && candidate!==account) destroyWallet(candidate)
        if (identity && identity!==author) xcai.destroyWallet(identity)
        busy=false
      }
    })()
  }
  // Only fixed wallet-generated errors carry a human-readable reason.
  function failure(error) {
    const response=fail(errorCode(error))
    if (['PAUSED','AMOUNT'].includes(response.code) && typeof error.hint==='string')
      response.hint=error.hint
    return response
  }
  function errorCode(error) {
    return ['FROZEN','INTERRUPTED','SETTLED','VERSION','FEE_RATE','ORDER','REFUND','HEIGHT','PAUSED','AMOUNT','DUST','LOCKED','BUSY','ALREADY_SIGNED','CLOSED','SPENT','NODE','UNCONFIRMED','INCOMPLETE',
            'MISMATCH','MISSING','STORAGE','SEED_ONLY','INVALID_TARGET','OLD_BACKUP','UNVERIFIED'].includes(error.message)?error.message:'INVALID'
  }
  chrome.runtime.onMessageExternal.addListener((r,sender,reply)=>{
    try {
      need(sender.tab && sender.frameId===0 && !sender.id && ORIGINS.includes(sender.origin)
           && new URL(sender.url).origin===sender.origin)
      if(immediateControls.includes(r?.op) && r.op!=='pauseOrder') {
        control(r,sender.origin).then(v=>reply(ok(v)),e=>reply(failure(e)))
        return true
      }
      if(r?.op==='closure') {
        closure(r,sender.origin).then(v=>reply(ok(v)),e=>reply(failure(e)))
        return true
      }
      if (!xcai && r?.op==='verifyMessage') {
        need(r.network===network && typeof r.message==='string' && r.message.length<=1500 &&
             JSON.stringify(r).length<=24000)
        reply(ok({verified:verifyMessage(sender.origin,r.message,r.proof)}))
        return false
      }
      need(['connect','pay','pair','cumulative','proportional','sealRefund',...decisions].includes(r?.op) ||
        (r?.op==='recover' && (xcai || orderSteps.includes(r.step))) ||
        (xcai ? ['record'] : ['split','release','signMessage']).includes(r?.op))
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
      if (r.op==='view') {reply(ok(p.details));return false}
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
