// One authenticated ciphertext covers both the seed backup and the immutable
// signed results. Do not expose plaintext history to web origins or storage.
import { bytesToHex as hex, hexToBytes } from '@noble/hashes/utils.js'
import { network, genesis, lockHex, vaultKey } from '../../m2/sdk/sdk.mjs'

const random = length => crypto.getRandomValues(new Uint8Array(length))
const domain = new TextEncoder().encode(network + '/signed/v2\0' + genesis)
const cap = 8 * 1024 * 1024
const require = (ok,code='INVALID') => { if (!ok) throw Error(code) }
const nameOf = s => {
  require(typeof s.txid==='string' && /^[a-f0-9]{64}$/.test(s.txid) &&
    Number.isSafeInteger(s.vout) && s.vout>=0 && s.vout<0xffffffff)
  return s.txid+':'+s.vout
}

export function verifyInput(source, live) {
  require(live!=null, 'SPENT')
  require(nameOf(source)===nameOf(live) && Number.isSafeInteger(live.value) &&
    live.value===source.value && live.script===lockHex(source.address), 'MISMATCH')
  require(Number.isSafeInteger(live.confirmations) && typeof live.coinbase==='boolean' &&
    live.confirmations>=(live.coinbase ? 100 : 1), 'UNCONFIRMED')
}

export async function verifyNode(source) {
  const nonce=crypto.randomUUID()
  let data
  try {
    const response=await fetch('http://127.0.0.1:39568/source',{
      method:'POST',signal:AbortSignal.timeout(6000), cache:'no-store',
      credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',
      headers:{'Content-Type':'application/json','X-Wallet':chrome.runtime.id},
      body:JSON.stringify({txid:source.txid,vout:source.vout,nonce})
    })
    require(response.ok)
    data=await response.json()
    require(data.network===network && data.genesis===genesis && data.nonce===nonce &&
      Object.hasOwn(data,'source'))
  } catch { throw Error('NODE') }
  verifyInput(source,data.source)
  return data.source.confirmations
}

export async function openJournal(vault,password) {
  const restoring=vault?.version===2
  if (restoring) {
    require(Object.keys(vault).sort().join(',')==='ciphertext,iv,network,salt,version' &&
      vault.network===network && typeof vault.salt==='string' && vault.salt.length===32 &&
      typeof vault.iv==='string' && vault.iv.length===24 &&
      typeof vault.ciphertext==='string' && vault.ciphertext.length<=cap)
  } else require(vault?.network===network && vault.version===1)
  const salt=restoring?hexToBytes(vault.salt):random(16)
  const key=await vaultKey(password,salt)
  let seedVault=vault, entries={}
  if(restoring) {
    const plain=new Uint8Array(await crypto.subtle.decrypt(
      {name:'AES-GCM',iv:hexToBytes(vault.iv),additionalData:domain},key,hexToBytes(vault.ciphertext)))
    try {
      const decoded=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(plain))
      seedVault=decoded.seedVault
      entries=decoded.entries
      require(seedVault.version===1 && entries && !Array.isArray(entries) && typeof entries==='object')
      for (const [k,e] of Object.entries(entries)) {
        require(k===nameOf(e.source) && e.result && e.origin && ['pay','record','split','release'].includes(e.op))
      }
    } finally {plain.fill(0)}
  }
  return {
    seedVault,
    count:()=>Object.keys(entries).length,
    get:source=>entries[nameOf(source)],
    list:()=>Object.values(entries).map(({op,source,origin})=>({op,origin,txid:source.txid,vout:source.vout})),
    async save(details,result,persist){
      const {op,origin,plan:{source}}=details
      const id=nameOf(source)
      require(!entries[id],'ALREADY_SIGNED')
      const next={...entries,[id]:{op,origin,source,result,details}}
      const iv=random(12)
      const bytes=new TextEncoder().encode(JSON.stringify({seedVault,entries:next}))
      try {
        require((bytes.length+16)*2<=cap,'STORAGE')
        const encrypted=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:domain},key,bytes)
        await persist({network,version:2,iv:hex(iv),salt:hex(salt),ciphertext:hex(new Uint8Array(encrypted))})
        entries=next
      } finally {bytes.fill(0)}
    }
  }
}
