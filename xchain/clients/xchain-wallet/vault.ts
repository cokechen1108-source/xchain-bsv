// Only this extension worker may access saved accounts. No remote calls or recovery service.
import {scryptAsync} from '@noble/hashes/scrypt.js'
import {sha256} from '@noble/hashes/sha2.js'
import {bytesToHex as hex, concatBytes as join, hexToBytes as bytes} from '@noble/hashes/utils.js'
import {publicKey} from './core'
import {origins, network, requireOk, shortKey} from './protocol/check'
declare const GENESIS:string, MODE:string
export const rand=(n=32)=>crypto.getRandomValues(new Uint8Array(n))
export const utf=(s:string)=>new TextEncoder().encode(s)
export const hash=(s:Uint8Array)=>hex(sha256(s))
export type OrderKey={
  seed:Uint8Array,publicKey:string,payeeKey?:string,platformKey?:string,
  offer?:string,authorization?:string,terms?:string,closed?:boolean,frozen?:boolean
}
export type Account={seed:Uint8Array,payeeKey:string,keys:Map<string,OrderKey>,payments:Map<string,string>,platform?:string,packet?:{descriptor:{owner:string},backups:Record<string,string>},identity?:string}
const fingerprint=(s:string)=>typeof s==='string' && /^[0-9a-f]{64}$/.test(s)
const validKey=(s:string)=>typeof s==='string' && /^[0-9a-f]{2624}$/.test(s)
const maxOrders=256
export const maxArchive=4*1024*1024
export function newAccount():Account {
  const seed=rand()
  return {seed,payeeKey:publicKey(seed),keys:new Map(),payments:new Map()}
}
export function wipe(a:Account) {
  a.seed.fill(0)
  for(const k of a.keys.values()) k.seed.fill(0)
  a.keys.clear()
  a.payments.clear()
}
export function addKey(a:Account,origin:string,order:string) {
  requireOk(origins.includes(origin) && fingerprint(order) && !a.keys.has(origin+'/'+order),'订单已存在')
  requireOk(a.keys.size<maxOrders,'本测试钱包最多容纳 256 个订单，请另建测试环境')
  const seed=rand()
  const item:OrderKey={seed,publicKey:publicKey(seed)}
  if(origin===origins[0]){
    item.payeeKey=a.payeeKey
    if(a.platform)item.platformKey=a.platform
    else {
      // Temporary demos alone may discard the platform share.
      const temporary=rand()
      try {item.platformKey=publicKey(temporary)} finally {temporary.fill(0)}
    }
  }
  a.keys.set(origin+'/'+order,item)
}
export function accountSummary(a:Account) {
  const id=shortKey(a.payeeKey)
  const payload=sha256(join(Uint8Array.of(1),bytes(id)))
  const checksum=sha256(sha256(join(utf(network),payload))).slice(0,4)
  return {id,publicKey:a.payeeKey,platform:a.platform && shortKey(a.platform),address:'xcl2:'+hex(join(payload,checksum)),identity:a.identity,
    payments:[...a.payments].reverse(),orders:[...a.keys].reverse().map(([name,k])=>({
      order:name.slice(-64),role:k.payeeKey?'卖方':'买方',frozen:k.frozen===true,
      signed:[k.offer?'挂单':'',k.authorization?'备货':'',k.terms?'锁款':'',k.closed?(k.payeeKey?'领取':'退款'):''].filter(Boolean)
    }))}
}

// Match the independent XCLB backup KDF in wallet.py. Each encryption uses a fresh nonce.
export async function derive(password:string,salt:Uint8Array) {
  requireOk(typeof password==='string' && password.length>=16 && password.length<=128 &&
            password.trim().length>=16 && !/[\u0000-\u001f]/.test(password),'测试口令须为 16 至 128 个字符')
  const pass=utf(password)
  try {
    const raw=await scryptAsync(pass,salt,{N:32768,r:8,p:1,dkLen:32})
    try {return await crypto.subtle.importKey('raw',raw,'AES-GCM',false,['encrypt','decrypt'])}
    finally {raw.fill(0)}
  } finally {pass.fill(0)}
}
export type Session={key:CryptoKey,salt:string}
export async function createSession(password:string) {
  const salt=rand(16)
  return {key:await derive(password,salt),salt:hex(salt)}
}
const header=(id:string,salt:string)=>['xchain-test-wallet',1,network,GENESIS,MODE,id,salt]
export async function seal(a:Account,s:Session) {
  const meta=header(shortKey(a.payeeKey),s.salt)
  const iv=rand(12)
  const orders=[...a.keys].map(([key,v])=>[key,{...v,seed:v.closed && v.payeeKey?'':hex(v.seed)}])
  const data=utf(JSON.stringify({seed:hex(a.seed),orders,identity:a.identity,payments:[...a.payments],platform:a.platform,packet:a.packet}))
  try {
    const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:utf(JSON.stringify(meta))},s.key,data)
    const blob=JSON.stringify({meta,nonce:hex(iv),ciphertext:hex(new Uint8Array(cipher))})
    requireOk(blob.length<=maxArchive,'加密备份超过大小限制')
    return blob
  } finally {data.fill(0)}
}
function decode(raw:Uint8Array,id:string,imported:boolean):Account {
  const data=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw))
  requireOk(fingerprint(data.seed) && Array.isArray(data.orders) && data.orders.length<=maxOrders,'账户格式异常')
  const seed=bytes(data.seed),payeeKey=publicKey(seed)
  const a:Account={seed,payeeKey,keys:new Map(),payments:new Map()}
  try {
    requireOk(shortKey(payeeKey)===id,'身份不符')
    requireOk(Array.isArray(data.payments) && data.payments.length<=256,'转账记录异常')
    for(const [source,id] of data.payments) {
      requireOk(typeof source==='string' && /^[0-9a-f]{64}:(0|[1-9][0-9]{0,2})$/.test(source) &&
        !a.payments.has(source) && fingerprint(id),'转账来源异常')
      a.payments.set(source,id)
    }
    if(data.platform!==undefined) {
      requireOk(validKey(data.platform) && data.platform!==payeeKey,'平台公钥异常')
      a.platform=data.platform
    }
    if(data.identity!==undefined){
      requireOk(fingerprint(data.identity),'登记信息异常')
      requireOk(data.packet?.descriptor?.owner===data.identity &&
        ['daily','spare','recovery'].every(r=>typeof data.packet?.backups?.[r]==='string' &&
          /^[0-9a-f]+$/.test(data.packet.backups[r])),'身份包不全')
      a.identity=data.identity
      a.packet=data.packet
    }
    for(const [name,v] of data.orders) {
      const origin=name.slice(0,-65)
      requireOk(origins.includes(origin) && name.at(-65)==='/' && fingerprint(name.slice(-64)) &&
        !a.keys.has(name) && validKey(v.publicKey),'订单标识异常')
      const seller=origin===origins[0]
      requireOk(seller?v.payeeKey===payeeKey && validKey(v.platformKey):!v.payeeKey && !v.platformKey,'订单角色异常')
      for(const field of ['terms','offer','authorization'])
        requireOk(v[field]===undefined || fingerprint(v[field]),'条款异常')
      requireOk((v.closed===undefined || v.closed===true) && (v.frozen===undefined || v.frozen===true) &&
        (seller?!v.terms && (!v.authorization || v.offer) && (!v.closed || v.authorization):
        !v.offer && !v.authorization && (!v.closed || v.terms)),'订单状态异常')
      requireOk(v.closed && seller ? v.seed==='' : fingerprint(v.seed) && publicKey(bytes(v.seed))===v.publicKey,'订单公钥异常')
      // No independent chain view exists during import. Never re-authorize a restored order.
      a.keys.set(name,{...v,seed:bytes(v.seed),frozen:imported || v.frozen || undefined})
    }
    return a
  } catch(e) {wipe(a);throw e}
}
export async function unseal(blob:string,password:string,imported=false) {
  requireOk(typeof blob==='string' && blob.length<=maxArchive,'无效备份大小')
  const {meta,nonce,ciphertext}=JSON.parse(blob)
  requireOk(Array.isArray(meta) && fingerprint(meta[5]) && typeof meta[6]==='string' && /^[0-9a-f]{32}$/.test(meta[6]) &&
    JSON.stringify(meta)===JSON.stringify(header(meta[5],meta[6])) &&
    typeof nonce==='string' && /^[0-9a-f]{24}$/.test(nonce) &&
    typeof ciphertext==='string' && ciphertext.length>=32 && ciphertext.length%2===0 && /^[a-f0-9]+$/.test(ciphertext),'版本或网络不符')
  const session={salt:meta[6],key:await derive(password,bytes(meta[6]))}
  const raw=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(nonce),
    additionalData:utf(JSON.stringify(meta))},session.key,bytes(ciphertext)))
  try {return {account:decode(raw,meta[5],imported),session}} finally {raw.fill(0)}
}
