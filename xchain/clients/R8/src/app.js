import {price,saveReceiver,recoverReceiver,saveRelease,recoverRelease} from './session.js'
import {verifyApproval} from '/verify.js'
import {ephemeral, wrapKey} from './transfer.js'
import {orderContext, encryptOrder, commitments, openOrder} from './order-package.js'
import {seal, unseal, digest, random, hex, binary, plainSize} from './vault.js'
import {fileProgress} from './file-progress.js'
import {fingerprintOf} from './fingerprint.js'
import {extensionId, genesis, mode, role, sample} from '/config.js'

const $ = id=>document.getElementById(id)
const network = 'xchain-local-v2'
const origin=role==='seller'?'http://127.0.0.1:39466':'http://127.0.0.1:39467'
const assert=(ok,msg='订单数据不符')=>{if(!ok)throw Error(msg)}
const hash=s=>typeof s==='string' && /^[a-f0-9]{64}$/.test(s)
const audit=(stage, text)=>{
  const item=document.createElement('li')
  item.dataset.stage=stage
  item.dataset.ms=String(Math.round(performance.now()))
  item.textContent=text
  $('events').append(item)
  $('status').textContent=text
}
const reviews={
  'pending-review':['原订单操作未确认','请先核对原签字和两端的区块记录。当前不会重新发起签字、锁款、发货或退款。'],
  'disclosed-review':['领取记录已撤回，开包材料已披露','买家可能已下载原件。停止重复发货、付款和退款，保留两端记录，等待人工核对。'],
  'reorg-review':['原区块已失效，等待核对','订单已暂停。请核对原锁与最新链上记录，切勿再次付款或发货。'],
  'file-review':['交付争议待核','文件解密或原件指纹校验失败，未保存文件。链上领取可能已生效，请保留原订单与双方证据。']
}
function hold(state){
  clearInterval(heartbeat)
  render(state,...reviews[state])
  audit(state,'本单操作已冻结，禁止重复付款和发货')
}
async function live(expected) {
  const s=await api('status',{order:listing.order})
  assert(s.network===network && s.genesis===genesis && typeof s.exposed==='boolean' &&
    Number.isSafeInteger(s.height) && s.height>=0,'状态来源不符')
  if(Object.hasOwn(reviews,s.state)) {hold(s.state);return false}
  assert(['locked','claimed','refunded'].includes(s.state) &&
    s.exposed===(s.state==='claimed'),'披露记录异常，等待人工核对')
  if(expected)assert(s.state===expected,'订单状态已变，请核对原订单，勿重复操作')
  return s.state
}
function refreshButton() {
  return ['review','复核区块状态',async()=>{
    const buttons=[...$('actions').children]
    const previous=$('title').dataset.state
    const summary=await api('resume',{order:listing.order})
    if(Object.hasOwn(reviews,summary.state))return hold(summary.state)
    const state=summary.state==='packed'?'packed':await live()
    if(!state)return
    if(state==='claimed'&&role==='buyer'&&previous==='locked'){
      audit('reviewed','卖家已领取，本单不再提供退款')
      return lockedScreen(state)
    }
    if(state==='refunded'&&previous!=='refund' || state==='claimed'&&role==='seller'&&previous!=='claim'){
      const action=state==='refunded'?'refund':'claim'
      const receipt=await api('receipt',{order:listing.order,action})
      validReceipt(receipt)
      clearInterval(heartbeat)
      audit(action,'区块 #'+receipt.height+' · '+receipt.txid)
      return render(action,action==='refund'?'测试币已退回':'卖家已领取','已确认结算回执。',refreshButton())
    }
    document.body.dataset.state=previous
    for (const b of buttons)b.disabled=false
    audit('reviewed','未发现撤块，到账与交付分别核对')
  }]
}
function halt(e) {
  clearInterval(heartbeat)
  document.body.dataset.state='error'
  $('actions').replaceChildren()
  audit('error','操作已停止。'+e.message)
}
function render(stage,title,guide,...actions) {
  document.body.dataset.state=stage
  $('title').dataset.state=stage
  $('title').textContent=title
  $('guide').textContent=guide
  $('pick').hidden=stage!=='sell' && stage!=='reselect'
  $('pricing').hidden=stage!=='sell'
  $('history').hidden=!['buy','sell'].includes(stage)
  $('summary').hidden=stage==='buy'
  $('progress').hidden=true
  $('actions').replaceChildren()
  for (const [id,label,fn] of actions) {
    const button=document.createElement('button')
    button.id=id
    button.textContent=label
    button.onclick=async()=>{
      for (const b of $('actions').children) b.disabled=true
      $('history').hidden=true
      $('pricing').hidden=true
      document.body.dataset.state='busy'
      try{await fn()}catch(e){halt(e)}
    }
    $('actions').append(button)
  }
}
const meter=fileProgress(({text,percent})=>{
  $('progress').hidden=percent===null
  if(percent!==null)$('progress').value=percent
  $('status').textContent=text
})
async function api(op,payload={}) {
  const r=await fetch('/api/'+op,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
  assert(r.status!==409,'另有订单正在签字、尚未结算或等待复核。已暂停推进测试区块，请先处理原订单，勿重复付款。')
  assert(r.ok,op+' 未通过，未自动重试')
  return r.json()
}
async function info() {
  const status=await api('info')
  assert(status.network===network && status.genesis===genesis && Number.isSafeInteger(status.height),'节点网络不符')
  return status
}
let listing, original, walletKeys, receiver, sale, deliveredPacket, unlockDetails, terms
let heartbeat, orderApproval
async function wallet(op,quote) {
  const id=hex(random(16))
  const reply=await chrome.runtime.sendMessage(extensionId,{id,op,order:listing?.order,network,genesis,quote})
  assert(reply?.id===id && reply.ok,reply?.code||'钱包连接错误')
  return reply.result
}
async function identify(resuming=false){
  const keys=await wallet(resuming?'ping':'key')
  assert(keys.network===network && keys.genesis===genesis,'钱包网络不符')
  walletKeys=keys
  // Keep only ephemeral test keys alive while this page owns a pending order.
  heartbeat=setInterval(()=>wallet('ping').catch(()=>{clearInterval(heartbeat)}),10000)
}
function showPrice(t) {
  for(const [id,value] of [['gross',t?.amount],['net',t?.payouts[0]],['commission',t?.payouts[1]]])
    $(id).textContent=value?.toLocaleString('en-US')??'—'
}
function currentPrice(){
  return price($('price').valueAsNumber,$('rate').valueAsNumber)
}
function preview(){
  try{showPrice(currentPrice());$('publish').disabled=false}
  catch{showPrice(null);$('publish').disabled=true}
}
function describe(){
  showPrice(listing)
  $('summary').hidden=false
  $('details').replaceChildren()
  for(const [k,v] of [['订单',listing.order],['文件',listing.name+' · '+listing.size+' 字节'],['SHA-256',listing.fileHash]]) {
    const p=document.createElement('p')
    p.textContent=k+'　'+v
    $('details').append(p)
  }
}
function order(info) {
  const params = {id:listing.order,listingId:listing.order,buyer:info.buyerKey,seller:listing.sellerKey,
    fingerprint:'sha256:'+listing.fileHash,amount:String(listing.amount),sellerNet:String(listing.payouts[0]),commission:String(listing.payouts[1]),
    lockFee:'1000',settleFee:'1000',license:'local-synthetic',mode:'file'}
  return {listing:params,context:orderContext(params,params)}
}
function listingData(){
  return {network,genesis,order:listing.order,fileHash:listing.fileHash,sellerKey:listing.sellerKey,
    payeeKey:listing.payeeKey,platformKey:listing.platformKey,amount:listing.amount,payouts:listing.payouts,fee:1000,action:'publish'}
}
function approvalData(t){return {...t,genesis,fee:1000,action:'authorize'}}
function fields(info,proof) {
  return {network,order:listing.order,buyerKey:info.buyerKey,sellerKey:listing.sellerKey,payeeKey:listing.payeeKey,platformKey:listing.platformKey,
    fileHash:listing.fileHash,packageHash:proof.packageHash,secretHash:proof.secretHash,amount:listing.amount,payouts:listing.payouts}
}
function pickFile(){
  if(sample){
    // Manual trials never display a local file picker or read an existing file.
    const unit=new Uint8Array(1024*1024)
    for(let i=0;i<unit.length;i++)unit[i]=i%256
    const n=sample.bytes/unit.length
    assert(Number.isInteger(n)&&n>=1&&n<=64,'样本规格不符')
    original=new File(Array.from({length:n},()=>unit),sample.name,{type:'application/octet-stream'})
  }else original=$('file').files[0]
  assert(original && original.size>0 && original.size<=64*1024**2 && /\.(csv|txt|json|bin)$/.test(original.name),'请选择 64 MiB 内的合成文件')
}
async function publish(){
  const pricing=currentPrice()
  pickFile()
  audit('list-start','正在核对原件')
  const fp=await fingerprintOf(original,'sha256',undefined,null,meter)
  if(sample)assert(sample.sha256===fp.slice(7),'合成文件指纹不符')
  listing={...pricing,order:hex(random(32)),name:original.name,size:original.size,fileHash:fp.slice(7)}
  await identify()
  Object.assign(listing,{sellerKey:walletKeys.publicKey,payeeKey:walletKeys.payeeKey,platformKey:walletKeys.platformKey})
  audit('list-ready','文件指纹已完成，等待卖家签署挂单')
  listing.approval=(await wallet('sign',listingData())).signature
  verifyApproval(listingData(),listing.approval)
  await api('list',listing)
  describe()
  audit('listed','上架完成，已记录原件指纹')
  render('listed','等待买家下单','买家下单后，为本单加密文件并封装专属钥匙包。',['pack','准备本单密文',pack])
}
async function join(){
  const selected=$('orders').value
  listing=await api('listing',selected?{order:selected}:{})
  assert(!selected||listing.order===selected,'挂单已更换')
  verifyApproval(listingData(),listing.approval)
  assert(hash(listing.order)&&hash(listing.fileHash),'挂单不符')
  describe()
  await identify()
  receiver=await ephemeral()
  await saveReceiver(listing.order,receiver)
  await api('join',{order:listing.order,buyerKey:walletKeys.publicKey,receiver:receiver.publicKey})
  audit('joined','已登记本单接收公钥')
  render('joined','等待卖家备货','收到密文后先验包。验包不会向钱包发送付款请求。',['verify','接收并验包',verify])
}
async function pack(){
  const info=await api('joined',{order:listing.order})
  const o=order(info)
  audit('pack-start','开始分块加密')
  sale=await encryptOrder(o,original,info.receiver,0,undefined,meter)
  const proof=await commitments(o.context,sale.packet,sale.details)
  terms=fields(info,proof)
  audit('seal-ready','文件加密完成，等待卖家签署交付条款')
  const authorization=(await wallet('sign',approvalData(terms))).signature
  verifyApproval(approvalData(terms),authorization)
  orderApproval=authorization
  const sender=await ephemeral()
  const key=await wrapKey(sender.privateKey,info.receiver,o.context)
  const {secret,...other}=sale.details
  const env=await seal(key,o.context,new TextEncoder().encode(JSON.stringify(other)))
  await saveRelease(listing.order,sale.details)
  const sent=await fetch('/packet/'+listing.order,{method:'POST',body:sale.packet.cipher,
    headers:{'Content-Type':'application/octet-stream'}})
  assert(sent.ok,'密文传送失败')
  await api('packed',{order:listing.order,proof,authorization,sender:sender.publicKey,
    iv:sale.packet.iv,envelope:{iv:env.iv,cipher:hex(env.cipher)}})
  audit('packed','按单加密完成，仅交付密文与买家专属因子包')
  render('packed','等待买家锁款','核对入块回执后，模拟推进到可领取高度。',['claim','核对锁款并领取',()=>sign('claim')],refreshButton())
}
async function verify(resumeState){
  audit('check-start','开始验包，尚未请求签字')
  const {proof,authorization,sender,iv,envelope}=await api('package',{order:listing.order})
  const o=order({buyerKey:walletKeys.publicKey})
  const key=await wrapKey(receiver.privateKey,sender,o.context)
  const bytes=await unseal(key,o.context,{iv:envelope.iv,cipher:binary(envelope.cipher)})
  unlockDetails=JSON.parse(new TextDecoder().decode(bytes))
  assert(unlockDetails.receiver===receiver.publicKey && !('secret' in unlockDetails),'接收身份不符')
  const res=await fetch('/packet/'+listing.order)
  assert(res.ok,'未收到密文')
  const blob=await res.blob()
  assert(plainSize(blob.size)===listing.size,'密文长度不符')
  const digestHex=await digest(blob,undefined,meter)
  assert(proof.digest===digestHex,'密文指纹不符')
  deliveredPacket={iv,cipher:blob.size<=32*1024**2+16?await blob.arrayBuffer():blob,digest:digestHex}
  const expected=await commitments(o.context,deliveredPacket,unlockDetails)
  assert(Object.keys(expected).every(k=>expected[k]===proof[k]),'交付承诺不符')
  terms=fields({buyerKey:walletKeys.publicKey},proof)
  verifyApproval(listingData(),listing.approval)
  verifyApproval(approvalData(terms),authorization)
  orderApproval=authorization
  audit('checked','验包完成，卖家签字、密文与钥匙包承诺相符')
  if(resumeState==='locked'||resumeState==='claimed'){
    if(!await live(resumeState))return
    return lockedScreen(resumeState)
  }
  render('checked','核对后签字锁款','原件内容将在卖家领取后解密核对。当前仅验证密文和订单承诺。',['lock','请求锁款签字',()=>sign('lock')])
}
function validReceipt(r) {
  assert(r?.network===network && r.genesis===genesis && hash(r.txid) && hash(r.blockHash) &&
    Number.isSafeInteger(r.height)&&r.height>0,'入块回执不符')
}
async function sign(action) {
  const payload={...terms,action,publicKey:walletKeys.publicKey}
  let lock
  if(action!=='lock') {
    if(!await live('locked'))return
    lock=await api('receipt',{order:listing.order,action:'lock'})
    validReceipt(lock)
    if(action==='claim')payload.secret=sale.details.secret
    await api('advance',{order:listing.order,action})
  }
  const status=await info()
  const quote=await api('prepare', payload)
  for (const [k,v] of Object.entries(payload)) {
    if (k!=='secret')assert(JSON.stringify(quote[k])===JSON.stringify(v),'待签字段不符 · '+k)
  }
  assert(quote.network===network && quote.genesis===genesis,'待签网络不符')
  audit('sign-request','文件处理已结束，等待钱包签字')
  const signed=await wallet('sign',{...quote,...payload,lock,tip:status.height,listingApproval:listing.approval,orderApproval})
  assert(/^[a-f0-9]{4840}$/.test(signed.signature),'签字失败')
  audit('signed','已签字，正在等候节点回执')
  if(action!=='lock'&&!await live('locked'))return
  const receipt=await api('submit',{...payload,digest:quote.digest,signature:signed.signature})
  validReceipt(receipt)
  if(!await live({lock:'locked',claim:'claimed',refund:'refunded'}[action]))return
  if(action==='claim')assert(receipt.height>=lock.height+6 && receipt.height<=lock.height+36,'不在领取窗口')
  if(action==='refund')assert(receipt.height>=lock.height+37 && !receipt.secret,'退款高度不符')
  audit(action,'区块 #'+receipt.height+' · '+receipt.txid)
  if(action==='lock')lockedScreen('locked')
  else {
    clearInterval(heartbeat)
    render(action, action==='claim'?'卖家领取成功':'测试币已退回',action==='claim'?'分账已入块，买家可核对并下载原件。':'本单已结束，未向买家发送开包材料。',refreshButton())
  }
}
function lockedScreen(state){
  const settled=state==='claimed'
  render(state,settled?'卖家已领取':'测试币已锁定',
    settled?'回执与密文已重新核对，可以下载原件。':'卖家领取后下载原件。如测试卖家未领取，可模拟推进到超时高度。',
    ['open','核对回执并下载',open],
    ...(settled?[]:[['refund','模拟超时并退款',()=>sign('refund')]]),refreshButton())
}
async function open(){
  if(!await live('claimed'))return
  const lock=await api('receipt',{order:listing.order,action:'lock'})
  const receipt=await api('receipt',{order:listing.order,action:'claim'})
  validReceipt(lock)
  validReceipt(receipt)
  assert(receipt.height>=lock.height+6 && receipt.height<=lock.height+36 && receipt.txid!==lock.txid,'结算凭证不符')
  const o=order({buyerKey:walletKeys.publicKey})
  let file
  try {
    file=(await openOrder(o,deliveredPacket,unlockDetails,receipt.secret,undefined,meter)).file
  } catch {
    hold('file-review')
    try { await api('dispute',{order:listing.order}) }
    catch {audit('dispute-local','暂未同步争议，保留本地记录并人工核实')}
    return
  }
  if(!await live('claimed'))return
  const link=document.createElement('a')
  link.href=URL.createObjectURL(file)
  link.download='xchain-verified-'+file.name
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
  clearInterval(heartbeat)
  audit('download','解密通过，原件指纹一致')
  render('download','交付已核对','浏览器已收到下载请求，请保留本单记录。',refreshButton())
}
async function listOrders() {
  const items=await api('orders')
  const select=$('orders')
  select.replaceChildren(new Option('选择旧订单，或直接读取最新挂单',''))
  for (const item of items){
    assert(hash(item.order))
    const label=[item.joined?'已下单':'待下单',item.name,item.amount.toLocaleString('en-US'),item.order.slice(0,12)].join(' · ')
    const option=new Option(label,item.order)
    option.dataset.joined=String(item.joined)
    select.append(option)
  }
  updateSelection()
}
function updateSelection() {
  const selected=$('orders').selectedOptions[0]
  const joined=selected.dataset.joined==='true'
  $('resume').disabled=!selected.value || (role==='buyer'&&!joined)
  if($('join'))$('join').disabled=joined
}
async function resume(){
  const id=$('orders').value
  assert(hash(id))
  $('history').hidden=true
  $('actions').replaceChildren()
  $('pricing').hidden=true
  $('pick').hidden=true
  document.body.dataset.state='busy'
  const saved=await api('resume',{order:id})
  listing=saved.listing
  assert(listing.order===id,'订单不符')
  verifyApproval(listingData(),listing.approval)
  describe()
  if(Object.hasOwn(reviews,saved.state)){hold(saved.state);return}
  await identify(true)
  assert(walletKeys.publicKey===(role==='seller'?listing.sellerKey:saved.buyer.buyerKey),
    '钱包身份已变化，停止接续')
  audit('resumed','原钱包与挂单签字已核对，未发起新签字')
  if(saved.state==='refunded'||(saved.state==='claimed'&&role==='seller')){
    if(!await live(saved.state))return
    const action=saved.state==='refunded'?'refund':'claim'
    const receipt=await api('receipt',{order:id,action})
    validReceipt(receipt)
    clearInterval(heartbeat)
    audit(action,'区块 #'+receipt.height+' · '+receipt.txid)
    return render(action,action==='refund'?'测试币已退回':'卖家已领取','已确认结算回执。',refreshButton())
  }
  if(role==='buyer'){
    receiver=await recoverReceiver(id,saved.buyer.receiver)
    if(saved.state==='joined')return render('joined','等待卖家备货','收到密文后先验包。',['verify','接收并验包',verify])
    assert(['packed','locked','claimed'].includes(saved.state))
    return verify(saved.state)
  }
  if(['listed','joined'].includes(saved.state)){
    return render('reselect','继续准备本单','买家下单后，重新核对与原挂单完全一致的合成文件。',['pack','核对并准备密文',async()=>{
      pickFile()
      assert(original.size===listing.size&&original.name===listing.name&&
        await fingerprintOf(original,'sha256',undefined,null,meter)==='sha256:'+listing.fileHash,'原件不匹配')
      await pack()
    }])
  }
  assert(['packed','locked'].includes(saved.state))
  terms=fields(saved.buyer,saved.proof)
  verifyApproval(approvalData(terms),saved.authorization)
  orderApproval=saved.authorization
  sale={details:await recoverRelease(id)}
  assert(await digest(binary(sale.details.secret))===terms.secretHash,'本单凭证不匹配')
  if(saved.state==='locked'&&!await live('locked'))return
  render('packed','已恢复交付条款','等待买家锁款，核对回执后再领取。',['claim','核对锁款并领取',()=>sign('claim')],refreshButton())
}
async function main() {
  assert(location.origin===origin && /^[a-p]{32}$/.test(extensionId),'站点来源不符')
  await info()
  $('mode').textContent=mode
  $('role').textContent=role==='seller'?'卖家':'买家'
  if(sample){
    $('pick').replaceChildren(document.createTextNode('自动生成 · '+sample.name+' · 不读取个人文件'))
  }
  $('wallet').onclick=()=>wallet('openWallet').catch(()=>audit('wallet-error','请从浏览器扩展图标打开测试钱包'))
  $('refresh').onclick=()=>listOrders().catch(halt)
  $('resume').onclick=()=>resume().catch(halt)
  $('orders').onchange=updateSelection
  await listOrders()
  if(role==='seller')render('sell','上架测试文件','上架时计算文件指纹。原件留在卖家浏览器。',['publish','核对并上架',publish])
  else render('buy','申请接收文件','读取最新挂单，或刷新列表选择指定挂单。请在签字前核实价格与文件指纹。',['join','读取挂单并下单',join])
  if(role==='seller'){
    $('price').oninput=$('rate').oninput=preview
    preview()
  }
}
main().catch(halt)
