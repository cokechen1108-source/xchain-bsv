// Local-only MV3 signer. No host permissions, network calls, or automatic signing.
import {
  backupWallet, combine, createWallet, destroyWallet, jointAddress, members,
  payment, quote, release, restoreWallet, signPlan, split, verifyShare
} from '../../m2/sdk/sdk.mjs'
import * as xcai from '../../m3/sdk.mjs'

const app = chrome.runtime.getURL('wallet.html')
const popup = chrome.runtime.getURL('popup.html')
const network = 'xchain-pq-m1'
const local = chrome.storage.local
const fail = code => ({ok:false,code})
const ok = result => ({ok:true,result})
const need = (v,code='INVALID') => { if (!v) throw new Error(code) }
let account, author, pending, deadline=0, busy=false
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
  account = author = undefined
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
  const keys={connect:[],record:['source','record','rate'],pay:['source','to','amount','rate'],
              release:['source','to','rate','share'],split:['source','rate','share']}
  need(Object.hasOwn(keys,op) && Object.keys(r).every(k=>['id','network','op',...keys[op]].includes(k)))
  const details = {origin, op, address:account.address}
  if (op==='connect') return details
  if (op==='record') {
    need(source.address===account.address && author?.address===account.address)
    const cost=xcai.quote(source,r.record,rate)
    // Reject hidden formatting that could make a public statement look different.
    need(!/[\p{Cf}\u2028\u2029]/u.test(JSON.stringify(r.record.content)))
    return {...details,plan:{source,rate},record:r.record,quote:cost}
  }
  need(['pay','release','split'].includes(op))
  need(Object.keys(source).sort().join() === 'address,txid,value,vout')
  const owners = members(source.address)
  need(owners.includes(account.address) && owners.length===(op==='pay'?1:2))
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
// Persist only an outpoint marker. Reject duplicate spending requests even
// when this service worker was suspended between user confirmations.
const marker = d => 'signed.' + d.plan.source.txid.toLowerCase() + '.' + d.plan.source.vout
async function checkUnused(d) {
  if (d.plan) need(!(await local.get(marker(d)))[marker(d)], 'ALREADY_SIGNED')
}
function ensure(p) {
  need(pending===p && p.account===current() && p.ends>Date.now(), 'CLOSED')
}
async function launch(p) {
  await checkUnused(p.details)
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
  launch(p).catch(error=>finish(p,fail(error.message==='ALREADY_SIGNED'?'ALREADY_SIGNED':'CLOSED')))
}
async function authorize(p) {
  await checkUnused(p.details)
  ensure(p)
  const d=p.details
  let result
  if (d.op==='connect') result={address:p.account.address}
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
  if (d.plan) {
    ensure(p)
    await local.set({[marker(d)]:true})
  }
  ensure(p)
  renew()
  finish(p,ok(result))
}
function dashboard(r, sender, reply) {
  if (r.op==='state') {
    checkLock()
    return local.get('vault').then(({vault})=>({saved:!!vault,address:account?.address}))
  }
  if (r.op==='lock') { need(!busy,'BUSY'); lock(); return {} }
  if (r.op==='backup') { current(); return local.get('vault') }
  if (r.op==='joint') return {address:jointAddress(current().address,r.other)}
  if (r.op==='request') {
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
      candidate=r.op==='create' ? createWallet() : await restoreWallet(vault??r.backup,r.password)
      const encrypted=vault??await backupWallet(candidate,r.password)
      identity=await xcai.restoreWallet(encrypted,r.password)
      need(identity.publicKey===candidate.publicKey && identity.address===candidate.address)
      if (!vault) await local.set({vault:encrypted})
      account=candidate
      author=identity
      renew()
      return {address:account.address}
    } finally {
      if (candidate && candidate!==account) destroyWallet(candidate)
      if (identity && identity!==author) xcai.destroyWallet(identity)
      busy=false
    }
  })()
}
function errorCode(error) {
  return ['LOCKED','BUSY','ALREADY_SIGNED','CLOSED'].includes(error.message)?error.message:'INVALID'
}
chrome.runtime.onMessageExternal.addListener((r,sender,reply)=>{
  try {
    need(sender.tab && sender.frameId===0 && !sender.id && ORIGINS.includes(sender.origin)
         && new URL(sender.url).origin===sender.origin)
    need(['connect','pay','record'].includes(r?.op))
    start(r,sender,reply,sender.origin)
    return true
  } catch(e) { reply(fail(errorCode(e))); return false }
})
chrome.runtime.onMessage.addListener((r,sender,reply)=>{
  try {
    need(sender.id===chrome.runtime.id && sender.frameId===0)
    if (sender.url===app) {
      const result=dashboard(r,sender,reply)
      if (result!==null) Promise.resolve(result).then(v=>reply(ok(v)),()=>reply(fail('INVALID')))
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
      authorize(p).catch(e=>finish(p,fail(errorCode(e)))).finally(()=>reply(ok({})))
      return true
    }
  } catch(e) { reply(fail(errorCode(e))) }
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
