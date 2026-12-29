// Browser-local, per-order vault. No secrets leave this origin. A compromised browser
// profile or malicious same-origin code is outside this lab's trust boundary.
const name = 'r8-order-keys-v1'
const utf = text => new TextEncoder().encode(text)
const eq = (a,b) => JSON.stringify(a) === JSON.stringify(b)
function require(ok) {
  if (!ok) throw Error('订单密钥或链上记录不一致，请暂停并人工核账')
}
function binding(state,purpose='r8/key-v1') {
  const me = state.people[state.role]
  const context = [purpose,location.origin,state.extension,state.genesis,state.order,
    state.round,state.role,me.address,me.public]
  const anchor = [state.people.buyer?.identity,state.people.seller?.identity,
    state.listing?.keyHash,state.listing?.cipher,state.listing?.hash,
    ...['catalog','promise','pay','paid','deliver'].map(k=>state.ids[k])].map(v=>v??null)
  return {context,anchor}
}
function database() {
  return new Promise((resolve,reject)=>{
    const req=indexedDB.open(name,1)
    req.onupgradeneeded=()=>req.result.createObjectStore('orders')
    req.onerror=()=>reject(req.error)
    req.onsuccess=()=>resolve(req.result)
  })
}
async function record(order,change) {
  const db = await database()
  try {
    return await new Promise((resolve,reject)=>{
      const tx = db.transaction('orders',change?'readwrite':'readonly',{durability:'strict'})
      const store = tx.objectStore('orders')
      const read = store.get(order)
      let failure
      tx.oncomplete = ()=>resolve(read.result)
      tx.onabort = ()=>reject(failure || tx.error || Error('无法保存订单'))
      read.onsuccess = ()=>{
        if (!change) return
        try {
          const next = change(read.result)
          if (next) store.put(next,order)
          else store.delete(order)
        } catch (e) {
          failure=e
          tx.abort()
        }
      }
    })
  } finally { db.close() }
}
function aad(bind) { return utf(JSON.stringify(bind)) }
export async function seal(bind,bytes) {
  // A new non-exportable wrapping key is committed atomically with each ciphertext.
  const key=await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt'])
  const iv=crypto.getRandomValues(new Uint8Array(12))
  const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:aad(bind)},key,bytes)
  return {key,iv,cipher,bind,revision:crypto.randomUUID()}
}
export async function open(box,current) {
  require(box && eq(current.context,box.bind.context) &&
    box.bind.anchor.length===current.anchor.length &&
    box.bind.anchor.every((v,i)=>v===null || current.anchor[i]===v))
  const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:box.iv,
    additionalData:aad(box.bind)},box.key,box.cipher)
  return new Uint8Array(plain)
}
export async function persist(state,bytes) {
  const box=await seal(binding(state),bytes)
  await record(state.order,prior=>{ require(!prior);return box })
}
export async function restore(state) {
  const box=await record(state.order)
  const current=binding(state)
  if (box?.saved) {
    require(state.role==='buyer' && state.ids.deliver && eq(current,box.bind))
    return {saved:true}
  }
  const bytes=await open(box,current)
  try {
    require(bytes.length===(state.role==='buyer'?2400:32))
    if (!eq(current,box.bind)) {
      const next=await seal(current,bytes)
      await record(state.order,prior=>{ require(prior?.revision===box.revision);return next })
    }
    return {bytes}
  } catch (e) { bytes.fill(0); throw e }
}
// A receipt survives refresh between saving the verified file and posting a review.
// It holds no ciphertext, wrapping key or secret, and cannot decrypt another order.
export async function confirmed(state) {
  const bind=binding(state)
  require(state.role==='buyer' && state.ids.deliver)
  await record(state.order,prior=>{
    require(prior && !prior.saved && eq(bind,prior.bind))
    return {saved:true,bind}
  })
}
export const erase = order=>record(order,()=>null)

// Persist only the intended operation, an encrypted delivery package if needed,
// and the returned txid. The extension remains the sole signed-transaction store.
const pendingKey=order=>'pending:'+order
const pendingBinding=state=>binding(state,'r8/pending-v1')
export async function remember(state,request) {
  const bytes=utf(JSON.stringify(request))
  try {
    const box=await seal(pendingBinding(state),bytes)
    await record(pendingKey(state.order),prior=>{require(!prior);return box})
  } finally { bytes.fill(0) }
}
export async function markSigned(state,txid) {
  const key=pendingKey(state.order)
  const old=await record(key)
  const bytes=await open(old,pendingBinding(state))
  try {
    const request=JSON.parse(new TextDecoder().decode(bytes))
    require(!request.txid || request.txid===txid)
    const box=await seal(pendingBinding(state),utf(JSON.stringify({...request,txid})))
    await record(key,prior=>{require(prior?.revision===old.revision);return box})
  } finally { bytes.fill(0) }
}
export const forgetPending=order=>erase(pendingKey(order))
export async function readPending(state) {
  const box=await record(pendingKey(state.order))
  if(!box)return
  const bytes=await open(box,pendingBinding(state))
  try {
    const request=JSON.parse(new TextDecoder().decode(bytes))
    const txid=state.ids[request.step]
    if(!txid) return request
    require(!request.txid || txid===request.txid)
    await forgetPending(state.order)
  } finally { bytes.fill(0) }
}
