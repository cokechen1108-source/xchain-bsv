// One seed, an authenticated count and one AES-GCM ciphertext per signature.
// The header authenticates the last record, each record binds its predecessor.
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex as hex, hexToBytes } from '@noble/hashes/utils.js'
import { network, genesis, lockHex, vaultKey } from '../../m2/sdk/sdk.mjs'
import { maxArchiveBytes, requireHistory } from './storage.mjs'

const random = length => crypto.getRandomValues(new Uint8Array(length))
const utf = text=>new TextEncoder().encode(text)
const domain = kind=>utf(network + '/signed/v3\0' + genesis + '/' + kind)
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
    live.confirmations>=(live.coinbase ? 500 : 1), 'UNCONFIRMED')
}

export async function verifyNode(source,includeTip=false) {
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
  if (includeTip) {
    require(Number.isSafeInteger(data.source.tip) && data.source.tip>=0,'NODE')
    return {confirmations:data.source.confirmations,tip:data.source.tip}
  }
  return data.source.confirmations
}

function encode(bytes) {
  let text=''
  for(let i=0;i<bytes.length;i+=16384)text+=String.fromCharCode(...bytes.subarray(i,i+16384))
  return btoa(text)
}
async function seal(key,kind,value) {
  const iv=random(12),bytes=utf(JSON.stringify(value))
  try {
    const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:domain(kind)},key,bytes)
    const output=new Uint8Array(12+cipher.byteLength)
    output.set(iv); output.set(new Uint8Array(cipher),12)
    return encode(output)
  } finally {bytes.fill(0)}
}
async function open(key,kind,item) {
  require(typeof item==='string' && item.length<=256*1024)
  const packed=atob(item)
  require(btoa(packed)===item)
  const data=new Uint8Array(packed.length)
  for(let i=0;i<data.length;i++)data[i]=packed.charCodeAt(i)
  const bytes=new Uint8Array(await crypto.subtle.decrypt(
    {name:'AES-GCM',iv:data.subarray(0,12),additionalData:domain(kind)},key,data.subarray(12)))
  try { return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes)) }
  finally { bytes.fill(0) }
}
const link = row=>hex(sha256(utf(row)))
const rowDomain = (index,prior)=>'entry/'+index+'/'+prior
// The authenticated chain head alone is public to anyone with the backup.
// Randomize each export's receipt and authenticate only its verifier in the
// encrypted header. No material in that file can reproduce the independent
// 64-digit receipt. The operator remains responsible for which one is latest.
const receiptDigest = (kind,count,head,value)=>
  link(JSON.stringify(['xchain/wallet-receipt/v1',kind,network,genesis,count,head,value]))
async function exportProof(key,count,head) {
  const fingerprint=receiptDigest('issue',count,head,hex(random(32)))
  const receiptCheck=receiptDigest('check',count,head,fingerprint)
  const proof=await seal(key,'header',{head,count,receiptCheck})
  return {proof,fingerprint}
}

// Only the create path supplies a freshly generated SDK seed. Imports must
// already carry their own authenticated history, including the empty head.
export async function createJournal(seedVault,password) {
  require(seedVault?.network===network && seedVault.version===1)
  const salt=random(16), key=await vaultKey(password,salt)
  const seed=await seal(key,'seed',seedVault)
  const proof=await seal(key,'header',{head:link(seed),count:0})
  return {network,version:3,salt:hex(salt),seed,count:0,proof,records:[]}
}

export async function openJournal(vault,password) {
  requireHistory(vault)
  require(vault.network===network && typeof vault.salt==='string' && /^[0-9a-f]{32}$/.test(vault.salt) &&
    Array.isArray(vault.records) && vault.records.length===vault.count && vault.count<=100000)
  const salt=hexToBytes(vault.salt)
  const key=await vaultKey(password,salt)
  const seed=vault.seed
  const seedVault=await open(key,'seed',seed)
  require(seedVault.network===network && seedVault.version===1)
  const entries=new Map(), parents=new Map(), last=new Map(), proposals=new Map()
  let incomplete=false
  // Only an encrypted, wallet-created pair can reserve a second input. Never
  // key ordinary spends by the request id, payment sequence or origin.
  function index(entry) {
    const {op,source,result,details}=entry
    const id=nameOf(source)
    require(result && entry.origin && op===details.op && entry.origin===details.origin &&
      nameOf(details.plan.source)===id)
    let key=id
    const parent=parents.get(id)
    if (op==='pair') {
      const child=nameOf(result.refundPlan.source)
      if (result.withheld===true) {
        // Keep the original outpoints reserved. Older readers require a
        // transaction here and must reject an archive they cannot handle.
        require(Object.keys(result).sort().join()==='lockId,refundPlan,withheld')
      } else {
        require(result.withheld===undefined && result.transaction.hex && result.share.signature)
      }
      const lockId=result.withheld ? result.lockId : result.transaction.txid
      require(!parent && child===lockId+':0' &&
        !parents.has(child) && !entries.has(child))
      return {key,child}
    }
    if (parent) {
      const ref=parent.result.refundPlan.source
      require(ref.value===source.value && ref.address===source.address &&
        (entry.origin===parent.origin || entry.origin==='钱包内操作'),'ORDER')
      if(op==='sealed') {
        require(!parent.result.withheld && entries.get(id)?.op==='offer')
        key+='@sealed'
      } else if(op==='closed') {
        // An authenticated local stop marker, never a spend or a replacement
        // for the previously signed refund. Rebuild this fence on every open.
        require(entries.has(id+'@sealed') && Object.keys(details.plan).join()==='source' &&
          Object.keys(result).sort().join()==='claimId,reason' &&
          ['seller','spent'].includes(result.reason) &&
          (result.claimId===null || (typeof result.claimId==='string' &&
            /^[a-f0-9]{64}$/.test(result.claimId))),'ORDER')
        key+='@closed'
      } else if(op==='cumulative'||op==='proportional') {
        const {seller,outputs,kind,rate}=details.plan
        require(!entries.has(id+'@closed'),'ALREADY_SIGNED')
        require(entries.has(id+'@sealed') && kind===op &&
          Number.isSafeInteger(rate) && rate>0 && rate<=100000000,'ORDER')
        if (op==='proportional') {
          const {sellerBps,buyer}=details.plan
          require(Number.isSafeInteger(sellerBps) && sellerBps>0 && sellerBps<10000 &&
            buyer===parent.details.address && outputs.length===2 &&
            outputs[0].address===buyer && outputs[1].address===parent.details.seller,'ORDER')
          return {key:id+'@p'+sellerBps+'-'+rate,proposal:id}
        }
        require(seller===parent.details.seller && outputs[0].address===seller && Number.isSafeInteger(outputs[0].value) &&
          outputs[0].value>(last.get(id)??0),'ORDER')
        return {key:id+'@'+outputs[0].value,order:id,amount:outputs[0].value}
      } else require(op==='offer','ALREADY_SIGNED')
    } else require(['pay','record','split','release'].includes(op))
    return {key}
  }
  function insert(entry,{key,child,order,amount,proposal}) {
    entries.set(key,entry)
    if(child) {
      parents.set(child,entry)
      if(entry.result.withheld)incomplete=true
    }
    if(order)last.set(order,amount)
    if(proposal)proposals.set(proposal,entry)
  }
  let head=link(seed)
  // Reserve space for the encrypted seed and proof. Never grow an archive
  // beyond what the extension can import as a single JSON file.
  let archiveBytes=4096
  const proof=await open(key,'header',vault.proof)
  require(proof.count===vault.count && proof.head===(vault.count ? link(vault.records.at(-1)) : head))
  for(const item of vault.records) {
    archiveBytes+=item.length+3
    require(archiveBytes<=maxArchiveBytes,'STORAGE')
    const entry=await open(key,rowDomain(entries.size,head),item)
    const position=index(entry)
    require(!entries.has(position.key))
    insert(entry,position)
    head=link(item)
  }
  require(head===proof.head)
  let writing=false

  const unsealed=entry=>entry.op==='pair' &&
    !entries.has(nameOf(entry.result.refundPlan.source)+'@sealed')
  // Never rewrite the active bank. Authenticate the original stream and
  // preserve its prefix. From the first omitted parent onward every AAD
  // must bind the preceding *downloaded* ciphertext, using fresh IVs.
  async function* filteredBackup(pages) {
    const count=entries.size, original=head
    let prior=link(seed), next=prior, offset=0, filtered=false, bytes=4096
    for await (const page of pages) {
      const records=[]
      for(const item of page) {
        const entry=await open(key,rowDomain(offset,prior),item)
        prior=link(item)
        if (unsealed(entry) && !entry.result.withheld) {
          const {refundPlan,transaction}=entry.result
          entry.result={withheld:true,lockId:transaction.txid,refundPlan}
          filtered=true
        }
        const packed=filtered ? await seal(key,rowDomain(offset,next),entry) : item
        bytes+=packed.length+3
        require(packed.length<=256*1024 && bytes<=maxArchiveBytes,'STORAGE')
        records.push(packed)
        next=link(packed)
        offset++
      }
      yield records
    }
    require(filtered && offset===count && prior===original && head===original,'OLD_BACKUP')
    const {proof,fingerprint}=await exportProof(key,count,next)
    return {header:{network,version:3,salt:hex(salt),seed,count,proof},fingerprint}
  }
  return {
    seedVault,
    incomplete,
    hasUnsealed:()=>Array.from(parents.values()).some(unsealed),
    needsFilter:()=>Array.from(parents.values()).some(e=>unsealed(e) && !e.result.withheld),
    filteredBackup,
    async exportReceipt(header) {
      require(header.count===entries.size && header.seed===seed && !this.needsFilter(),'OLD_BACKUP')
      const {proof,fingerprint}=await exportProof(key,header.count,head)
      return {vault:{...header,proof},
        receipt:{network,genesis,serial:String(header.count),fingerprint}}
    },
    matchesReceipt(count,expectedHead,fingerprint) {
      return proof.count===count && head===expectedHead && proof.head===head &&
        typeof fingerprint==='string' && /^[0-9a-f]{64}$/.test(fingerprint) &&
        proof.receiptCheck===receiptDigest('check',count,head,fingerprint)
    },
    count:()=>entries.size,
    get:source=>entries.get(nameOf(source)),
    order(source) {
      const id=nameOf(source)
      return {parent:parents.get(id),offer:entries.get(id),sealed:entries.get(id+'@sealed'),
        amount:last.get(id)??0,proportional:proposals.get(id),closed:entries.get(id+'@closed')}
    },
    saved:(source,amount)=>entries.get(nameOf(source)+(amount===undefined?'':'@'+amount)),
    list:()=>Array.from(entries.values()).filter(e=>e.op!=='offer' && e.op!=='closed').map(({op,source,origin,details,result})=>({
      op,origin,withheld:result.withheld,txid:source.txid,vout:source.vout,
      amount:op==='cumulative'?details.plan.outputs[0].value:
        op==='proportional'?'p'+details.plan.sellerBps+'-'+details.plan.rate:op==='sealed'?'sealed':undefined
    })),
    async save(details,result,persist){
      const {op,origin,plan:{source}}=details
      require(!result.withheld && !entries.get(nameOf(source))?.result.withheld &&
        !parents.get(nameOf(source))?.result.withheld,'INCOMPLETE')
      require(!writing,'BUSY')
      const entry=structuredClone({op,origin,source,result,details})
      const position=index(entry)
      require(!entries.has(position.key),'ALREADY_SIGNED')
      require(entries.size<100000,'STORAGE')
      writing=true
      try {
        const item=await seal(key,rowDomain(entries.size,head),entry)
        const nextBytes=archiveBytes+item.length+3
        require(item.length<=256*1024 && nextBytes<=maxArchiveBytes,'STORAGE')
        const count=entries.size+1, next=link(item)
        const proof=await seal(key,'header',{head:next,count})
        await persist({network,version:3,salt:hex(salt),seed,count,proof},item)
        insert(entry,position)
        archiveBytes=nextBytes
        head=next
      } finally {writing=false}
    }
  }
}
