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
import {publicKey,signMessage} from '../core'
declare const GENESIS:string
type Code=string
type Pending={
  request:any, closed:boolean, ends:number, token:string, windowId?:number,
  reply:(result:any)=>void, origin:string, tab:number, key:Key, msg:Uint8Array, terms:string
}
type Key={seed:Uint8Array, publicKey:string, platformKey?:string, payeeKey?:string, terms?:string, authorization?:string, offer?:string}
const page=chrome.runtime.getURL('popup.html')
let active:Pending|undefined
const fail=(id:string,code:string)=>({id,ok:false,code})
const keys=new Map<string,Key>()
const signed=new Set<string>()
const randomSeed=()=>crypto.getRandomValues(new Uint8Array(32))
const payeeSeed=randomSeed()
const payeeKey=publicKey(payeeSeed)
function keyFor(origin:string,order:string,newOrder:boolean) {
  const key=origin+'/'+order
  if (!keys.has(key) && newOrder) {
    const seed=randomSeed()
    const item:Key={seed,publicKey:publicKey(seed)}
    if (origin===origins[0]) {
      // A distinct, throwaway destination for the platform share. No payout spending in this test.
      item.payeeKey=payeeKey
      const temporary=randomSeed()
      try { item.platformKey=publicKey(temporary) } finally {temporary.fill(0)}
    }
    keys.set(key,item)
  }
  const k=keys.get(key)
  requireOk(k,'签字会话已结束')
  return k
}
function summary(p:Pending) {
  const q=p.request.quote
  const index=q.action==="publish"?3:q.action==="authorize"?4:q.mode
  return {
    title:['买家锁款','卖家领取并交付','买家到期退款','卖家签署挂单','卖家签署交付条款'][index],
    note:['本次共支出 102,000 最小单位。锁款含结算预留费。','领取会公开本单开包材料。请核对卖家和平台收款。','退款只回原买家。受理后请核对入块回执。','确认标价、分账和文件指纹。此签字不转账。','绑定本单买家、密文包和收款方。此签字不转账。'][index],
    rows:[
      ['网络',network],['来源',p.origin],['订单',q.order],
      ['锁款 / 结算',index===0?'101,000':index!==2?'70,000 + 30,000':'100,000'],
      [index>2?'结算手续费':'本次手续费','1,000'], ['窗口',index===0||index>2?'H+6 至 H+36 可领，H+37 起可退':index===1?
        '最晚第 '+q.expiry+' 块':'最早第 '+(q.lock.height+37)+' 块'],
      ...(index===2?[['买家公钥摘要',shortKey(q.buyerKey)]]:[
        ['卖家 70,000',shortKey(q.payeeKey)],['平台 30,000',shortKey(q.platformKey)]]),
      ['文件指纹',q.fileHash],['包承诺',q.packageHash||'下单后按单生成']
    ]
  }
}
chrome.runtime.onMessageExternal.addListener((r,sender,reply)=>{
  const id=r?.id
  try {
    const origin=fromSender(sender)
    requireOk(r && r.network===network && r.genesis===GENESIS && /^[a-f0-9]{32}$/.test(id) &&
      /^[a-f0-9]{64}$/.test(r.order),'网络或订单不符')
    const k=keyFor(origin,r.order,r.op==='key')
    if(r.op==='key' || r.op==='ping') {
      reply({ok:true,id,result:{publicKey:k.publicKey,platformKey:k.platformKey,payeeKey:k.payeeKey,network,genesis:GENESIS}})
      return false
    }
    requireOk(r.op==='sign' && !active && r.order===r.quote.order,'请求无效')
    const q=r.quote
    let msg:Uint8Array,terms:string
    if(q.action==='publish'||q.action==='authorize'){
      requireOk(origin===origins[0] && q.sellerKey===k.publicKey && q.platformKey===k.platformKey &&
        q.payeeKey===payeeKey && !('mode' in q),'卖家身份不符')
      msg=approval(q)
      terms=bytesToHex(termsHash(q))
      if(q.action==='authorize') requireOk(k.offer===bytesToHex(termsHash({...q,action:'publish'})),'原挂单不符')
    } else {
      const valid=validate(q,origin,k.publicKey,k.platformKey)
      msg=valid.msg;terms=valid.terms
      if(q.mode===1) requireOk(k.authorization===bytesToHex(termsHash({...q,action:'authorize'})),'卖家未授权')
    }
    requireOk(!signed.has(r.order+'/'+r.quote.action),'禁止重复签字')
    if (r.quote.mode===2) requireOk(k.terms===terms,'退款条款与锁款不符')
    const p:Pending={request:r,origin,closed:false,ends:Date.now()+120000,token:crypto.randomUUID(),
      reply,tab:sender.tab!.id!,key:k,msg,terms}
    active=p
    setTimeout(()=>finish(p,'EXPIRED'),120000)
    void launch(p).catch(()=>finish(p,'窗口无法打开'))
    return true
  } catch(e) {reply(fail(id,e instanceof Error?e.message:'请求无效'));return false}
})
chrome.runtime.onMessage.addListener((r,sender,reply)=>{
  const p=active
  if(!p||sender.id!==chrome.runtime.id||r.id!==p.token||sender.url?.split('#')[0]!==page) return false
  try {
    ensure(p)
    if(r.op==='summary') {reply(summary(p));return false}
    if(r.op==='approve') {
      const q=p.request.quote
      const signature=signMessage(['publish','authorize'].includes(q.action)?payeeSeed:p.key.seed,p.msg)
      signed.add(q.order+'/'+q.action)
      if(q.action==='publish')p.key.offer=p.terms
      else if(q.action==='authorize')p.key.authorization=p.terms
      else if(q.mode===0) p.key.terms=p.terms
      else p.key.seed.fill(0)
      finish(p,undefined,{signature})
    } else finish(p,'已取消')
  } catch {finish(p,'签字失败')}
  reply(true)
  return false
})
chrome.tabs.onRemoved.addListener(tab=>{if(active?.tab===tab) finish(active,'页面已关闭')})
chrome.tabs.onUpdated.addListener((tab,info)=>{if(active?.tab===tab && info.status==='loading')finish(active,'页面已变更')})
chrome.windows.onRemoved.addListener(win=>{if(active?.windowId===win)finish(active,'已取消')})
