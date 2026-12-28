// Detached XCAI registration for an explicit local funding outpoint.
// Only proofs and scripts are public. The three XCLB envelopes are private.
import {bytesToHex as hex, hexToBytes as bytes, concatBytes as join} from '@noble/hashes/utils.js'
import {publicKey,signMessage} from './core'
import {network,requireOk,shortKey} from './protocol/check'
import {Account,derive,hash,rand,utf} from './vault'
declare const GENESIS:string
const roles=['daily','spare','recovery'] as const
const le=(n:number)=>{const b=new Uint8Array(4);new DataView(b.buffer).setUint32(0,n,true);return b}
const canonical=(v:unknown)=>utf(JSON.stringify(v,(_,x)=>x && typeof x==='object' && !Array.isArray(x)
  ? Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x))

async function wrap(seed:Uint8Array,index:number,id:string,password:string) {
  const prefix=join(utf('XCLB'),Uint8Array.of(1),utf(network),bytes(GENESIS),Uint8Array.of(index),bytes(id))
  const salt=rand(16),iv=rand(12)
  const key=await derive(password,salt)
  const copy=Uint8Array.from(seed)
  try {
    const body=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:prefix},key,copy)
    return hex(join(prefix,salt,iv,new Uint8Array(body)))
  } finally {copy.fill(0)}
}
export async function register(a:Account,source:string,delay:number,expiry:number,passwords:string[]) {
  requireOk(!a.identity && typeof source==='string' && /^[0-9a-f]{64}:(0|[1-9][0-9]{0,9})$/.test(source) &&
    Number(source.slice(65))<=0xffffffff && Number.isSafeInteger(delay) && delay>0 && delay<=0xffffffff &&
    Number.isSafeInteger(expiry) && expiry>0 && expiry<=0xffffffff,'请核对来源、等待高度及到期高度')
  requireOk(Array.isArray(passwords) && passwords.length===3 && new Set(passwords).size===3,'三个角色须各用独立口令')
  const seeds=[a.seed,rand(),rand()]
  try {
    const pubs=seeds.map(publicKey)
    const [daily,spare,recovery]=pubs.map(shortKey)
    const lock={daily,spare,recovery,delay}
    const owner=hash(join(Uint8Array.of(6),bytes(daily),bytes(spare),bytes(recovery),le(delay)))
    const body={network,version:1,kind:'register',inputs:[source],expiry,fields:{lock}}
    const proofs:Record<string,string[]>={},backups:Record<string,string>={}
    for(const [i,role] of roles.entries()) {
      const data=join(utf('XCAI/sign/v1\0'),canonical([role,body]))
      proofs[role]=[pubs[i],signMessage(seeds[i],data)]
      backups[role]=await wrap(seeds[i],i,lock[role],passwords[i])
    }
    const doc={body,proofs}
    const script=hex(join(Uint8Array.of(0,0x6a,0x2b),le(expiry),utf('XCAI'),Uint8Array.of(1,1,0),bytes(hash(canonical(doc)))))
    return {descriptor:{doc,script,owner},backups}
  } finally {seeds[1].fill(0);seeds[2].fill(0)}
}
