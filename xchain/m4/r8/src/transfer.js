// R8 local adaptation. Only the two browsers see cleartext. A fresh AES key per file.
import { ml_kem768 } from '@noble/post-quantum/ml-kem.js'
import { hashBlob, MAX_FILE_BYTES } from './fingerprint.js'
import { measure } from './file-progress.js'
import { bytesToHex as hex, hexToBytes as raw } from '@noble/hashes/utils.js'

export { hex }
const random = n => crypto.getRandomValues(new Uint8Array(n))
const part = 4 * 1024 * 1024
const utf = t => new TextEncoder().encode(t)
export const hash = async bytes => hex(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)))
export const fingerprint = async text => hash(utf(text))
export const identity = () => ml_kem768.keygen()
const aes = (bytes, purpose) => crypto.subtle.importKey('raw',bytes,'AES-GCM',false,[purpose])
function require(ok,why) { if (!ok) throw new Error(why) }

// The nonce and AAD follow the archived R8 chunk scheme, with a separate protocol label.
function params(meta,index) {
  const iv = raw(meta.iv)
  const view = new DataView(iv.buffer,iv.byteOffset,12)
  view.setUint32(8,view.getUint32(8)^index)
  const additionalData = utf(JSON.stringify(['r8/m4/file',meta.hash,meta.size,index]))
  return {name:'AES-GCM',iv,additionalData}
}

export async function encrypt(file, meter) {
  require(file && file.size>0 && file.size<=MAX_FILE_BYTES,'请选择不超过 64 MiB 的非空测试文件')
  const meta = {hash:await hashBlob(file,null,meter,'计算原件指纹'),size:file.size,iv:hex(random(12))}
  const secret = random(32)
  const key = await aes(secret,'encrypt')
  const parts = []
  try {
    for(let offset=0;offset<file.size;offset+=part) {
      meter.update('分块加密',offset,file.size)
      const bytes = await measure(meter,'io',()=>file.slice(offset,offset+part).arrayBuffer())
      const cipher = await measure(meter,'crypto',()=>crypto.subtle.encrypt(params(meta,offset/part),key,bytes))
      parts.push(cipher)
    }
    meter.update('分块加密',file.size,file.size)
    const packet = new Blob(parts)
    meta.cipher=await hashBlob(packet,null,meter,'计算密文指纹')
    meta.keyHash=await hash(secret)
    return {meta,packet,secret}
  } catch (e) { secret.fill(0); throw e }
}

export async function preflight(meta,packet,meter) {
  require(packet.size===meta.size+16*Math.ceil(meta.size/part),'密文长度不符，已阻止付款')
  const actual=await hashBlob(packet,null,meter,'付款前核对密文')
  require(actual===meta.cipher,'密文指纹不符，已阻止付款')
}

const context = state => utf(JSON.stringify(['r8/m4/delivery',state.ids.catalog,state.ids.promise,
  state.ids.pay,state.ids.paid,state.people.seller.address,state.people.buyer.address,state.listing.keyHash]))
async function wrapping(secret,info,use) {
  try {
    const base=await crypto.subtle.importKey('raw',secret,'HKDF',false,['deriveKey'])
    return await crypto.subtle.deriveKey({name:'HKDF',hash:'SHA-256',salt:utf('r8/m4/wrap'),info},
      base,{name:'AES-GCM',length:256},false,[use])
  } finally { secret.fill(0) }
}
export async function wrap(state,secret) {
  const recipient=state.people.buyer
  require(state.ids.paid && state.listing.recipient===recipient.identity &&
    state.listing.buyer===recipient.address && await hash(secret)===state.listing.keyHash,'收款凭证或收件人不符')
  const {cipherText,sharedSecret}=ml_kem768.encapsulate(raw(recipient.public))
  const info=context(state),key=await wrapping(sharedSecret,info,'encrypt')
  const iv=random(12)
  const wrapped=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:info},key,secret)
  return {kem:hex(cipherText),iv:hex(iv),cipher:hex(new Uint8Array(wrapped))}
}

export async function decrypt(state,privateKey,packet,meter) {
  const {wrap,listing:meta}=state
  require(wrap && state.ids.deliver && packet,'缺少已确认的交付或本地密文')
  const shared=ml_kem768.decapsulate(raw(wrap.kem),privateKey)
  const info=context(state),k=await wrapping(shared,info,'decrypt')
  const bytes=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:raw(wrap.iv),
    additionalData:info},k,raw(wrap.cipher)))
  let key
  try {
    require(await hash(bytes)===meta.keyHash,'文件密钥指纹不符')
    key=await aes(bytes,'decrypt')
  } finally { bytes.fill(0) }
  const parts=[]
  for(let i=0;i<Math.ceil(meta.size/part);i++) {
    const pos=i*(part+16)
    meter.update('解密并核验分块',pos,packet.size)
    const cipher=await measure(meter,'io',()=>packet.slice(pos,pos+part+16).arrayBuffer())
    parts.push(await measure(meter,'crypto',()=>crypto.subtle.decrypt(params(meta,i),key,cipher)))
  }
  const plain=new Blob(parts,{type:'application/octet-stream'})
  require(plain.size===meta.size && await hashBlob(plain,null,meter,'核对原件指纹')===meta.hash,
    '原件指纹不一致，不可下载')
  return plain
}
