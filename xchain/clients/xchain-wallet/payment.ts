// Offline single-input test payments. Wallet controls the preimage, fee, expiry
// and change. No request from a web page can enter this code path.
import {bytesToHex as hex, concatBytes as join, hexToBytes as bytes} from '@noble/hashes/utils.js'
import {sha256} from '@noble/hashes/sha2.js'
import {signMessage} from './core'
import {network,requireOk,shortKey} from './protocol/check'
import {Account,utf} from './vault'
const b=(...xs:number[])=>Uint8Array.of(...xs)
const hash256=(s:Uint8Array)=>sha256(sha256(s))
const txid=(s:Uint8Array)=>hex(hash256(s).reverse())
const u32=(v:number)=>{const x=new Uint8Array(4);new DataView(x.buffer).setUint32(0,v,true);return x}
const u64=(v:number)=>{const x=new Uint8Array(8);new DataView(x.buffer).setBigUint64(0,BigInt(v),true);return x}
const limit=0xffffffff
const output=(v:number,script:Uint8Array)=>join(u64(v),b(script.length),script)
function readCoin(raw:Uint8Array,index:number,a:Account) {
  let p=4
  const next=(n:number)=>{
    requireOk(p+n<=raw.length,'来源交易不完整')
    const start=p
    p+=n
    return raw.subarray(start,p)
  }
  const size=()=>{
    const v=next(1)[0]
    if(v<253)return v
    requireOk(v===253,'超出单笔解析限制')
    const [lo,hi]=next(2)
    const n=lo+hi*256
    requireOk(n>=253,'非标准编码')
    return n
  }
  const count=size()
  requireOk(count>0 && count<=64,'输入数量异常')
  for(let i=0;i<count;i++) {
    next(36)
    next(size())
    next(4)
  }
  let balance=0, selected:{seed:Uint8Array,publicKey:string,redeem:Uint8Array}|undefined
  const outputs=size()
  requireOk(outputs<=128 && Number.isInteger(index) && index>=0 && index<outputs,'来源输出不符')
  for(let i=0;i<outputs;i++){
    const value=new DataView(next(8).slice().buffer).getBigUint64(0,true)
    const script=next(size())
    if(i===index){
      const candidates=[{seed:a.seed,publicKey:a.payeeKey},
        ...[...a.keys.values()].filter(k=>!k.payeeKey && !!k.terms)]
      for(const k of candidates) {
        const redeem=join(b(1),bytes(shortKey(k.publicKey)))
        if(hex(script)===hex(join(b(32),sha256(redeem),b(0x75,0x51)))) {
          selected={seed:k.seed,publicKey:k.publicKey,redeem}
          break
        }
      }
      requireOk(selected && value<=BigInt(Number.MAX_SAFE_INTEGER),'来源不是此账户的普通收款')
      balance=Number(value)
    }
  }
  requireOk(p+4===raw.length,'来源交易长度异常')
  requireOk(selected,'没有可用的前序输出')
  return {available:balance,...selected}
}
export function review(a:Account,q:any) {
  const {previous,index,recipient,value,expiry}=q
  requireOk(a.payments.size<256,'转账记录已满')
  requireOk(typeof previous==='string' && previous.length<=524288 && /^[0-9a-f]+$/.test(previous),'前序交易编码异常')
  requireOk(typeof recipient==='string' && /^xcl2:[0-9a-f]{72}$/.test(recipient),'地址格式异常')
  const payload=bytes(recipient.slice(5,69))
  requireOk(hex(hash256(join(utf(network),payload))).slice(0,8)===recipient.slice(69),'地址校验失败')
  requireOk(Number.isSafeInteger(value) && value>0 && Number.isInteger(expiry) && expiry>0 && expiry<=limit,'金额或到期高度异常')
  const previousWire=bytes(previous)
  const {available,redeem,seed,publicKey}=readCoin(previousWire,index,a)
  const own=join(b(32),sha256(redeem),b(0x75,0x51))
  const source=txid(previousWire)+':'+index
  const fee=1000
  requireOk(!a.payments.has(source) && value<=available-fee,'来源已使用或金额不足')
  const change=available-fee-value
  const outputs=[output(value,join(b(32),payload,b(0x75,0x51)))]
  if(change)outputs.push(output(change,own))
  outputs.push(output(0,join(b(0,0x6a,4),u32(expiry))))
  const prefix=join(u32(2),b(1),hash256(previousWire),u32(index))
  const suffix=join(u32(limit),b(outputs.length),...outputs,u32(0))
  const message=join(utf('XCHAIN-xchain-local-v2-tx\0'),sha256(join(prefix,b(0),suffix)),
    u32(0),u64(available),sha256(redeem),b(0))
  return {id:crypto.randomUUID(),source,available,value,recipient,fee,change,expiry,
    sign:()=>{
      const sig=bytes(signMessage(seed,message))
      const witness=join(b(1,0,redeem.length,0),redeem,bytes(publicKey),sig)
      const script=join(b(0x4d),u32(witness.length).slice(0,2),witness)
      const wire=join(prefix,b(253),u32(script.length).slice(0,2),script,suffix)
      return {raw:hex(wire),id:txid(wire)}
    }}
}
