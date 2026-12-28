function finish(p: Pending, code?: Code, result?: unknown) {
  if (active !== p) return
  p.closed = true
  active = undefined
  p.reply(code ? fail(p.request.id, code) : { v: 1, id: p.request.id, ok: true, result })
  if (p.windowId !== undefined) void chrome.windows.remove(p.windowId).catch(() => {})
}
function ensure(p: Pending) {
  requireOk(active === p && !p.closed, 'DENIED')
  requireOk(Date.now() < p.ends, 'EXPIRED')
}
async function launch(p:Pending) {
  const win = await chrome.windows.create({
    type: 'popup',
    url: page + '#' + p.token,
    focused: true,
    width: 510,
    height: 780,
  })
  if (p.closed && win?.id !== undefined) {
    await chrome.windows.remove(win.id)
    return
  }
  requireOk(win?.id !== undefined, 'UNAVAILABLE')
  p.windowId = win.id
}

import {approval,termsHash} from './offer'
import {bytesToHex} from '@noble/hashes/utils.js'
import {fromSender,requireOk,network,origins,validate,shortKey} from './check'
import {signMessage} from '../core'
declare const GENESIS:string
type Code=string
type Pending={
  request:any, closed:boolean, ends:number, token:string, windowId?:number,
  reply:(result:any)=>void, origin:string, tab:number, key:OrderKey, msg:Uint8Array, terms:string
}
import {Account,OrderKey,Session,newAccount,addKey,wipe,accountSummary,seal,unseal,createSession} from '../vault'
import {register} from '../identity'
import {review} from '../payment'
let draft:ReturnType<typeof review>|undefined
let deadline=0

const page=chrome.runtime.getURL('popup.html')
const dashboard=chrome.runtime.getURL('wallet.html')
const fail=(id:string,code:string)=>({id,ok:false,code})
let active:Pending|undefined
let account:Account|undefined,session:Session|undefined
let ends=0, saved=false, initialized=false
let timer:ReturnType<typeof setTimeout>|undefined
const lifetime=5*60*1000
let chain=Promise.resolve()
function exclusive(job:()=>Promise<void>,failed:(error:unknown)=>void) {
  chain=chain.then(job).catch(failed)
}
function lock() {
  if(active)finish(active,'钱包已锁定')
  if(account)wipe(account)
  draft=undefined
  account=session=undefined
  clearTimeout(timer)
  ends=0
}
function start(s:Session) {
  clearTimeout(timer)
  session=s
  ends=Date.now()+lifetime
  timer=setTimeout(()=>exclusive(async()=>{checkTime()},()=>lock()),lifetime)
}
function checkTime() {
  if(session && Date.now()>=ends) lock()
}
async function initialize() {
  if(!initialized) {
    await chrome.storage.local.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'})
    saved=Object.hasOwn(await chrome.storage.local.get(null),'vault')
    if(!saved)account=newAccount()
    initialized=true
  }
  checkTime()
}
function current() {
  checkTime()
  requireOk(account,'请先在钱包中解锁')
  return account
}
async function persist() {
  if(!saved)return
  const a=current()
  requireOk(session,'钱包已锁定')
  try {
    const vault=await seal(a,session)
    await chrome.storage.local.set({vault})
    current()
  } catch {
    lock()
    throw Error('保存或会话失败。请先解锁并核对记录，不要重发交易')
  }
}
let dashTab:number|undefined
async function openWallet() {
  if(dashTab!==undefined) {
    const tab=await chrome.tabs.get(dashTab).catch(()=>undefined)
    if(tab?.url===dashboard) {
      await chrome.tabs.update(dashTab,{active:true})
      await chrome.windows.update(tab.windowId,{focused:true})
      return
    }
  }
  dashTab=(await chrome.tabs.create({url:dashboard})).id
}
chrome.action.onClicked.addListener(()=>void openWallet())
async function manage(r:any) {
  await initialize()
  if(r.op==='lock'){
    requireOk(saved,'请先设置加密保存')
    lock()
  } else if(r.op!=='status') {
    requireOk(!active,'请先处理签字请求')
    if(r.op==='enable') {
      requireOk(!saved && shortKey(current().payeeKey)===r.expected,'临时账户发生变化')
      const s=await createSession(r.password)
      const vault=await seal(current(),s)
      await chrome.storage.local.set({vault})
      saved=true
      start(s)
    } else if(r.op==='unlock' || r.op==='restore') {
      const restoring=r.op==='restore'
      requireOk(restoring ? !saved && !account?.keys.size : saved && !account,'不可替换现有钱包')
      const blob=restoring?r.blob:(await chrome.storage.local.get('vault')).vault
      const next=await unseal(blob,r.password,restoring)
      if(restoring){
        try {
          await chrome.storage.local.set({vault:await seal(next.account,next.session)})
        } catch(e) {wipe(next.account);throw e}
      }
      if(account)wipe(account)
      account=next.account
      saved=true
      start(next.session)
    } else if(r.op==='backup') {
      requireOk(saved,'请先加密保存')
      current()
      return {blob:(await chrome.storage.local.get('vault')).vault}
    } else if(r.op==='getIdentity'){
      const a=current()
      requireOk(a.packet,'尚无身份备份')
      return a.packet
    } else if(r.op==='platform'){
      const a=current()
      requireOk(saved && typeof r.key==='string' && /^[0-9a-f]{2624}$/.test(r.key) &&
        r.key!==a.payeeKey && ![...a.keys.values()].some(k=>k.publicKey===r.key) &&
        r.fingerprint===shortKey(r.key),'独立平台收款公钥或指纹异常')
      a.platform=r.key
      await persist()
    } else if(r.op==='review'){
      requireOk(saved,'请先加密保存')
      draft=undefined
      const planned=review(current(),r.quote)
      draft=planned
      deadline=Date.now()+90000
      const {sign,...fields}=planned
      return fields
    } else if(r.op==='confirmPayment'){
      const a=current()
      requireOk(saved && draft && r.id===draft.id && Date.now()<deadline &&
        !a.payments.has(draft.source),'预览已失效')
      const chosen=draft
      draft=undefined
      const receipt=chosen.sign()
      a.payments.set(chosen.source,receipt.id)
      await persist()
      return receipt
    } else if(r.op==='register') {
      requireOk(saved,'请先加密保存')
      const a=current()
      const packet=await register(a,r.source,r.delay,r.expiry,r.passwords)
      current().identity=packet.descriptor.owner
      a.packet=packet
      await persist()
      return packet
    } else throw Error('未知操作')
  }
  return {saved,ends,locked:!account,profile:account && accountSummary(account)}
}

const fmt=(n:number)=>n.toLocaleString('en-US')
function summary(p:Pending) {
  const q=p.request.quote
  const [seller,platform]=q.payouts
  const index=q.action==='publish'?3:q.action==='authorize'?4:q.mode
  return {
    title:['买家锁款','卖家领取并交付','买家到期退款','卖家签署挂单','卖家签署交付条款'][index],
    note:['本次共支出 '+fmt(q.amount+2*q.fee)+' 最小单位。锁款含结算预留费。','领取会公开本单开包材料。请核对卖家和平台收款。','退款只回原买家。受理后请核对入块回执。','确认标价、分账和文件指纹。此签字不转账。','绑定本单买家、密文包和收款方。此签字不转账。'][index],
    rows:[
      ['网络',network],...(p.key.payeeKey && !saved?[['临时演示','平台份额无法找回']]:[]),['来源',p.origin],['订单',q.order],
      ['标价',fmt(q.amount)],
      ['锁款 / 结算',index===0?fmt(q.amount+q.fee):index!==2?fmt(seller)+' + '+fmt(platform):fmt(q.amount)],
      [index>2?'结算手续费':'本次手续费',fmt(q.fee)], ['窗口',index===0||index>2?'H+6 至 H+36 可领，H+37 起可退':index===1?
        '最晚第 '+q.expiry+' 块':'最早第 '+(q.lock.height+37)+' 块'],
      ...(index===2?[['买家公钥摘要',shortKey(q.buyerKey)]]:[
        ['卖家 '+fmt(seller),shortKey(q.payeeKey)],['平台 '+fmt(platform),shortKey(q.platformKey)]]),
      ['文件指纹',q.fileHash],['包承诺',q.packageHash||'下单后按单生成']
    ]
  }
}
chrome.runtime.onMessageExternal.addListener((r,sender,reply)=>{
  const id=r?.id
  exclusive(async()=>{
    const origin=fromSender(sender)
    requireOk(r && r.network===network && r.genesis===GENESIS && typeof id==='string' &&
      /^[a-f0-9]{32}$/.test(id),'网络或请求不符')
    if(r.op==='openWallet'){
      await openWallet()
      reply({ok:true,id,result:{opened:true}})
      return
    }
    requireOk(typeof r.order==='string' && /^[a-f0-9]{64}$/.test(r.order),'订单不符')
    await initialize()
    const a=current(),name=origin+'/'+r.order
    if(r.op==='key' && !a.keys.has(name)){
      requireOk(origin!==origins[0] || !saved || a.platform,'请先在钱包设置独立平台收款公钥')
      addKey(a,origin,r.order)
      await persist()
    }
    const k=a.keys.get(name)
    requireOk(k,'签字会话已结束')
    if(r.op==='key' || r.op==='ping') {
      reply({ok:true,id,result:{publicKey:k.publicKey,platformKey:k.platformKey,payeeKey:k.payeeKey,network,genesis:GENESIS}})
      return
    }
    requireOk(r.op==='sign' && !active && r.order===r.quote?.order,'请求无效')
    requireOk(!k.frozen && !k.closed,'已恢复或已关闭订单禁止签字')
    const q=r.quote
    let msg:Uint8Array,terms:string
    if(q.action==='publish'||q.action==='authorize'){
      requireOk(origin===origins[0] && q.sellerKey===k.publicKey && q.platformKey===k.platformKey &&
        q.payeeKey===a.payeeKey && !('mode' in q),'卖家身份不符')
      requireOk(q.action==='publish'?!k.offer:!k.authorization,'禁止重复签字')
      msg=approval(q)
      terms=bytesToHex(termsHash(q))
      if(q.action==='authorize') requireOk(k.offer===bytesToHex(termsHash({...q,action:'publish'})),'原挂单不符')
    } else {
      const valid=validate(q,origin,k.publicKey,k.platformKey)
      msg=valid.msg;terms=valid.terms
      if(q.mode===0) requireOk(!k.terms,'禁止重复签字')
      if(q.mode===1) requireOk(k.authorization===bytesToHex(termsHash({...q,action:'authorize'})),'卖家未授权')
      if(q.mode===2) requireOk(k.terms===terms,'退款条款与锁款不符')
    }
    const p:Pending={request:r,origin,closed:false,ends:Date.now()+120000,token:crypto.randomUUID(),
      reply,tab:sender.tab!.id!,key:k,msg,terms}
    active=p
    setTimeout(()=>finish(p,'EXPIRED'),120000)
    void launch(p).catch(()=>finish(p,'窗口无法打开'))
  },e=>reply(fail(id,e instanceof Error?e.message:'请求无效')))
  return true
})
chrome.runtime.onMessage.addListener((r,sender,reply)=>{
  if(sender.id!==chrome.runtime.id || sender.frameId!==0) return false
  if(sender.url===dashboard){
    exclusive(async()=>{reply({ok:true,result:await manage(r)})},
      ()=>reply({ok:false,code:'操作未完成，请核对钱包状态、口令和文件。已有钱包或订单不可被恢复文件覆盖。'}))
    return true
  }
  const p=active
  if(!p||r.id!==p.token||sender.url?.split('#')[0]!==page) return false
  exclusive(async()=>{
    ensure(p)
    const a=current()
    if(r.op==='summary') {reply(summary(p));return}
    if(r.op==='approve') {
      const q=p.request.quote
      const signature=signMessage(['publish','authorize'].includes(q.action)?a.seed:p.key.seed,p.msg)
      if(q.action==='publish')p.key.offer=p.terms
      else if(q.action==='authorize')p.key.authorization=p.terms
      else if(q.mode===0)p.key.terms=p.terms
      else {
        p.key.closed=true
        // The buyer's order key still controls the change and refund UTXOs.
        if(q.mode===1)p.key.seed.fill(0)
      }
      // Save the reservation before releasing any signature. Never retry after a lost reply.
      await persist()
      ensure(p)
      finish(p,undefined,{signature})
    } else finish(p,'已取消')
    reply(true)
  },()=>{finish(p,'签字失败');reply(false)})
  return true
})
chrome.tabs.onRemoved.addListener(tab=>{if(active?.tab===tab) finish(active,'页面已关闭')})
chrome.tabs.onUpdated.addListener((tab,info)=>{if(active?.tab===tab && info.status==='loading')finish(active,'页面已变更')})
chrome.windows.onRemoved.addListener(win=>{if(active?.windowId===win)finish(active,'已取消')})
