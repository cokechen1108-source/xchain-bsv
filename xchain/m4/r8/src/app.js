// R8 minimal local flow. No platform key, arbitration or automatic payment retries.
import { identity, hex, hash, fingerprint, encrypt, preflight, wrap, decrypt } from './transfer.js'
import { fileProgress } from './file-progress.js'
import { persist, restore, confirmed, erase, remember, markSigned, readPending, forgetPending } from './vault.js'
import { checkPending, recoverable, verifyOriginal } from './recovery.js'
import { network, genesis, payment, quote } from '../../../m2/sdk/sdk.mjs'
const $ = id => document.getElementById(id)
const show = (id,on=true) => { $(id).hidden=!on }
const text = (id,value) => { $(id).textContent=value }
const assert = (ok,msg='交易信息与当前步骤不符') => { if (!ok) throw Error(msg) }
const steps = ['connect','identity','catalog','promise','verify','fees','pay','paid','deliver','recover','decrypt','saved','honest','fraud','next']
const labels = {identity:'身份声明',catalog:'目录存证',promise:'交付承诺',pay:'直接付款',
  paid:'付款凭证',deliver:'履约声明',honest:'履约好评',fraud:'买方曝光'}
const fmt = n=>n.toLocaleString('en-US')
const short = t=> t.slice(0,11)+'…'+t.slice(-8)
let state, account, secret, ciphertext, verified, url, paidOnce=false, stopped=false
let downloaded=false, saved=false, pending
let busy=false, refreshing=false, generation=0
const log=window.r8Log=[]
function marker(step,stage) {log.push({step,stage,ms:Math.round(performance.now())})}
const phase = label => {document.body.dataset.phase=label}
const meter = fileProgress(({text:msg,percent,timing})=>{
  if(msg) {
    show('work')
    text('meterText',msg)
    if(percent===null) $('meter').removeAttribute('value')
    else $('meter').value=percent
  }
  if(timing)text('timing',timing)
})
async function request(path,payload,kind='application/json') {
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':kind,'X-R8':'local',
      'X-R8-Order':state?.order||''}, keepalive:payload.action==='submit',
    body:kind==='application/json'?JSON.stringify(payload):payload,cache:'no-store',redirect:'error'})
  if(!r.ok) {
    const body=await r.json().catch(()=>({}))
    throw Object.assign(Error(body.notice || '本机节点未确认此步骤，请核对记录，勿重复签字'),
      {waiting:body.waiting===true})
  }
  return path==='/download'?r.blob():r.json()
}
const api=(action,args={})=>request('/api',{action,order:state?.order,...args})
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
function detail(name,value,mono=false) {
  const dt=document.createElement('dt'),dd=document.createElement('dd')
  dt.textContent=name
  dd.textContent=value
  if(mono) dd.className='hash'
  $('details').append(dt,dd)
}
function forget() {
  if(url) URL.revokeObjectURL(url)
  if(secret)secret.fill(0)
  secret=undefined; ciphertext=undefined; verified=undefined; url=undefined; downloaded=false
  $('download').removeAttribute('href')
}
function clean() {
  forget()
  account=undefined; paidOnce=false; saved=false; pending=undefined
  for(const field of ['file','title','evidence','feeTx'])$(field).value=''
  for(const id of ['work','error'])show(id,false)
  text('status','');text('timing','')
}
function render() {
  const {role,people,listing:m,ids:t,history,round,ready}=state
  const seller=role==='seller',me=people[role], label=seller?'卖方':'买方'
  text('role',label+'工作区')
  text('chain',stopped||state.halted?'已暂停 · 待核账':ready?'双节点 · 高度 '+state.height:'本机隔离链')
  text('round','第 '+round+' 笔交易  /  '+label)
  text('identityInfo',me?short(me.address)+' · '+(me.identity?'身份已确认':'已连接'):'独立测试账户')
  $('details').replaceChildren()
  if(m) {
    detail('数据名称',m.title)
    detail('文件大小',(m.size/1048576).toFixed(2)+' MiB')
    detail('直付金额',fmt(m.price)+' 最小单位')
    detail('原件 SHA-256',m.hash,true)
    detail('密文 SHA-256',m.cipher,true)
  } else {
    detail('卖方',people.seller?short(people.seller.address):'等待连接',true)
    detail('买方',people.buyer?short(people.buyer.address):'等待连接',true)
    detail('付款方式','测试币直付 · 无托管或仲裁')
    detail('文件保护','分块加密 · 收件方本地解密')
  }
  if(t.pay){
    detail('付款状态',state.rollback?'原分支回退，请人工核账':'直付已确认，请勿重复付款')
    detail('付款交易号',t.pay,true)
  }
  if(state.submitting)detail('提交待核账',state.submitting.txid,true)
  const budget=state.budget
  if(budget && !t.pay){
    detail('付款手续费 / 找零',fmt(budget.payment)+' / '+fmt(budget.change))
    detail('凭证费 / 评价或异议费',fmt(budget.receipt)+' / '+fmt(budget.review))
    if(state.reserve)detail('另选记录资金',state.reserve.txid+' #'+state.reserve.vout+' · '+fmt(state.reserve.value),true)
  }
  if(t.deliver)detail('交付声明',short(t.deliver),true)
  text('count',history.length+' 条 · 新到旧')
  $('events').replaceChildren()
  for (const h of history.slice().reverse()){
    const row=document.createElement('div')
    row.className='event'
    for(const [tag,value] of [['b',labels[h.step]],['span',(h.role==='seller'?'卖方':'买方')+' · 块 '+h.height],
      ['code',short(h.txid)],['span',state.halted?'待核账':'已确认']]){
      const v=document.createElement(tag);v.textContent=value;v.title=h.txid;row.append(v)
    }
    $('events').append(row)
  }
  if(!history.length) text('events','签署后可在这里核对区块高度和交易号。')
  for(const id of [...steps,'form','feeBox','evidenceBox','download'])show(id,false)
  function panel(index,title,desc,...actions) {
    text('stage',title);text('guide',desc)
    document.querySelectorAll('#progress li').forEach((li,i)=>{
      li.className=i<index?'done':i===index?'active':''
    })
    for(const id of actions)show(id)
  }
  if(state.rollback)return panel(-1,'链上记录已回滚，请人工核账','付款或履约依据可能已撤回。已停止签字、付款、交付和下载，不可自动重试。')
  if(stopped||state.halted) return panel(-1,t.pay?'直付已确认，后续记录待核账':'本轮已暂停，请人工核账',
    '链状态或操作结果待核实。保留当前窗口和记录，不要重新付款。')
  if(state.waiting)return panel(-1,'双节点正在同步','暂缓操作，稍后自动核对链上记录，不会重新发送交易。')
  if(!me)return panel(0,'连接'+label+'钱包','在独立测试窗口创建钱包，确认共享收款地址。两端连接后本机会生成测试币。','connect')
  if(account!==me.address)return panel(0,'测试会话不可恢复','本窗口不持有原会话密钥。请保留已有记录，暂停并人工核账。')
  if(!ready)return panel(0,'等待另一方连接','请在另一个浏览器配置中打开对应的本地页面。')
  if(!me.identity)return panel(0,'发布本轮身份','钱包将签署收件公钥的摘要。只有持有对应私钥的本机窗口才能打开本次交付。','identity')
  if(!people.buyer?.identity||!people.seller?.identity)return panel(0,'等待对方签署身份','双方都完成身份声明后即可上架文件。')
  if(!t.catalog)return seller?panel(1,'发布数据目录','公开目录名称、价格和指纹。原件只在本机读取，先加密，再签字。','form','catalog')
    :panel(1,'等待卖方上架','卖方正在准备加密文件。上架后可查看数据摘要与价格。')
  if(!t.promise)return seller?panel(1,'签署交付承诺','请核对待交付文件的原件指纹、买方和直付金额。','promise')
    :panel(1,'等待交付承诺','目录已确认，卖方还需要签署针对本笔付款的承诺。')
  if(pending){
    if(pending.txid)detail('待核对交易号',pending.txid,true)
    return panel(({pay:2,paid:2,deliver:3,honest:4,fraud:4})[pending.step],
      labels[pending.step]+(pending.txid?' · 已签待取回':' · 签署结果待核对'),
      '先核对钱包与节点。确认已签但未提交后，取回原文并在钱包确认。不会重新签字。若无对应记录或结果不明，请停止并人工核账。','recover')
  }
  if(!t.pay){
    if(seller)return panel(2,'等待买方核验付款','买方需要先核对密文，买方签字后测试币将直接转入你的钱包。')
    if(verified!==t.catalog)return panel(2,'付款前核验','先取回密文，检查大小与上架时的指纹是否一致。此操作不请求付款。','verify')
    if(state.funding_error)return panel(2,'尚未签名',state.funding_error)
    if(budget.available<budget.need)return panel(2,'尚未签名 · 请另选记录资金',
      (budget.change?'付款找零不足。':'付款没有找零。')+'写付款凭证至少需要 '+fmt(budget.need)+
      '，请另选本人已确认的测试币，或放弃付款。','feeBox','fees')
    const warning=budget.available<budget.need+budget.review?
      '写凭证后不够再写评价或异议，届时还需另选记录资金。':''
    return panel(2,'密文指纹一致','将直接支付 '+fmt(m.price)+' 个最小单位。'+warning+
      '验包不证明原件内容或卖方一定交付，付款没有平台退款保障。','pay')
  }
  if(!seller && !t.honest && !t.fraud && budget.available<budget.need){
    const more=saved?[]:url?['download',...(downloaded?['saved']:[])]:t.deliver?['decrypt']:[]
    return panel(3,'直付已确认 · 请另选记录资金','请勿再次付款。下一笔记录至少需要 '+
      fmt(budget.need)+' 个最小单位，含最低找零。','feeBox','fees',...more)
  }
  if(!t.paid)return seller?panel(2,'已收到直付','等待买方将付款交易与本次承诺关联。')
    :panel(2,'直付已确认','公开付款凭证会收取记录费。请核对付款交易号。','paid')
  if(t.honest||t.fraud) {
    const actions=seller?['next']:url?['download']:[]
    return panel(5,t.honest?'交付完成 · 好评已确认':'买方指控已公开',t.honest?'原件与上架摘要一致，付款、履约和买方好评均已收录。':'这是带付款依据的买方陈述，未经裁决。平台不判定真伪，不执行退款。',...actions)
  }
  if(seller)return t.deliver?panel(4,'等待买方核验原件','已加密交付文件密钥，买方会在本机完成解密与指纹核验。')
    :panel(3,'向买方交付','付款及凭证已经确认。请核对收件人，签署履约。','deliver')
  if(!t.deliver)return panel(3,'等待卖方交付','付款凭证已确认。若确有争议，可填写事实和依据并署名曝光。','evidenceBox','fraud')
  if(saved)return panel(4,'本单临时密钥已清除','请自行保管已保存的文件，按实际履约情况签署评价。','honest','evidenceBox','fraud')
  if(!url)return panel(3,'文件密钥已交付','在本机解密，逐块核验认证标签，再比对原件指纹。','decrypt','evidenceBox','fraud')
  return panel(4,'原件指纹一致','请确认下载成功且文件可用。清除本单密钥后无法再次解密。','download',...(downloaded?['saved']:[]),'evidenceBox','fraud')
}

const publicBytes = me=>Uint8Array.from(me.public.match(/../g),v=>parseInt(v,16))
function pause(next,error) {
  stopped=true
  if(next) state=next
  forget()
  document.body.dataset.halted='1'
  text('status','')
  text('timing','')
  show('work',false)
  if(state)render()
  else {text('stage','本页已暂停');text('chain','已暂停');text('guide','暂不读取订单或密钥。')}
  if(error){ text('error',error);show('error') }
  document.querySelectorAll('button').forEach(x=>{x.disabled=true})
}
async function live() {
  let now=await api('state')
  for(let i=0;now.waiting&&!now.halted&&i<25;i++){
    await new Promise(resolve=>setTimeout(resolve,200))
    now=await api('state')
  }
  // The coordinator verified the previously confirmed prefix on both nodes.
  const current={...state,height:now.height,tip:now.tip}
  if(now.waiting && !now.halted)throw Object.assign(Error('双节点正在同步，稍后核对。'),{waiting:true})
  if(now.halted || !same(now,current)) {
    pause(now,'链上状态已变更，请暂停并人工核账')
    throw Error('请暂停并人工核账')
  }
  assert(!stopped)
}
async function advance(next) {
  if(next.halted){ pause(next); return }
  assert(next.genesis===genesis,'节点和钱包的测试网络不一致，请人工核账')
  if(state && next.order!==state.order){
    if(!state.ids.honest && !state.ids.fraud &&
        !next.history.some(x=>x.round===state.round&&['honest','fraud'].includes(x.step))) {
      pause(next,'原订单未结束，请人工核账');return
    }
    await erase(state.order)
    await forgetPending(state.order)
    clean()
  }
  if(state && state.height!==next.height)text('status','')
  state=next
  const {role,people,ids,listing,order}=next, me=people[role]
  if(me) {
    account=me.address
    if(me.identity)assert(me.profile_hash===await hash(publicBytes(me)),'收件公钥与签名身份不一致')
    pending=await readPending(next)
    if(pending)checkPending(next,pending)
    if(ids.honest || ids.fraud || (role==='seller' && ids.deliver)) {
      // Once delivery is confirmed the seller needs no further cleartext key.
      await erase(order)
      forget()
    } else if(role==='buyer' || ids.catalog) {
      const previous=await restore(next)
      secret?.fill(0)
      secret=previous.bytes
      saved=!!previous.saved
      if(role==='seller') assert(await hash(secret)===listing.keyHash,'文件密钥指纹不符')
    }
    if(ids.pay)paidOnce=true
  }
  render()
}
const refresh=async()=>advance(await api('state'))

async function wallet(step,request) {
  assert(!stopped)
  phase('approval')
  marker(step,'approval')
  text('status','文件处理已结束，等待钱包确认。只批准你看过的内容。')
  assert(typeof globalThis.chrome?.runtime?.sendMessage==='function','请加载本机测试钱包并重新开始')
  const res=await chrome.runtime.sendMessage(state.extension,{...request,id:crypto.randomUUID(),network})
  // Explicit refusals before signing leave no signature to retrieve. Preserve
  // ambiguous interruptions, and never discard a prior signature on recovery.
  if(recoverable(step) && !res?.ok && ['DENIED','LOCKED','BUSY'].includes(res?.code))
    await forgetPending(state.order)
  const messages={INVALID_TARGET:'收款目标须为本链抗量子单签或有序不同公钥双签地址',
    MISMATCH:'来源金额或锁定脚本不一致',SPENT:'来源已被花费',NODE:'无法核实可信节点',
    UNCONFIRMED:'来源尚未确认',ALREADY_SIGNED:'该来源已有签字，切勿重签',
    MISSING:'没有匹配的签署记录',STORAGE:'本地安全存储不可用'}
  assert(res?.ok,'钱包未完成操作 · '+(messages[res?.code]||res?.code||'请检查钱包窗口'))
  assert(!stopped)
  marker(step,'approved')
  phase('confirming')
  text('status','正在等待两个本机节点确认…')
  return res.result
}

async function sign(step,extra={},wrapped,recover=false) {
  assert(recover ? recoverable(step)&&pending?.step===step : !pending)
  const intent=recover ? pending.intent : await api('intent',{step,...extra})
  assert(same(intent.source,state.source) && intent.source.address===account && intent.rate===137)
  if(step==='pay') {
    assert((!paidOnce || recover) && verified===state.ids.catalog && intent.op==='pay' &&
      intent.amount===state.listing.price && intent.to===state.people.seller.address)
    paidOnce=true
  } else {
    const {namespace,type,ref,content}=intent.record
    assert(intent.op==='record')
    if(step==='catalog') assert(namespace==='r8.data' && type==='listing' &&
      ref===state.people.seller.identity && Object.keys(content).length===Object.keys(extra.listing).length &&
      Object.entries(content).every(([key,v])=>extra.listing[key]===v))
    else assert(namespace==='xchain.credit' && type===step)
    if(step==='identity') assert(content.profile_hash===await hash(publicBytes(state.people[state.role])))
    if(step==='promise') assert(content.buyer===state.listing.buyer &&
      content.amount===state.listing.price && content.data_hash===state.listing.hash)
    if(step==='paid') assert(ref===state.ids.promise && content.payment_txid===state.ids.pay && content.vout===0)
    if(step==='deliver') assert(ref===state.ids.paid && content.data_hash===state.listing.hash)
    if(step==='honest'||step==='fraud')assert(content.evidence_hash===extra.evidence &&
      ref===state.ids[step==='honest'?'deliver':'paid'])
  }
  const request=recover ? pending : {step,intent,wrap:wrapped}
  if(recoverable(step)){
    checkPending(state,request)
    if(!recover)await remember(state,request)
  }
  const result=await wallet(recover?'recover':step,recover?{op:'recover',step,source:intent.source}:intent)
  if(recoverable(step)){
    verifyOriginal(state,request,result)
    await markSigned(state,result.transaction.txid)
    await live()
  }
  phase('submitting')
  const receipt=await api('submit',{step,result,wrap:wrapped,evidence:extra.evidence})
  assert(receipt.txid===result.transaction.txid)
  if(recoverable(step))await forgetPending(state.order)
}
async function verifyPacket() {
  verified=undefined; ciphertext=undefined
  const blob=await downloadPacket()
  assert(state.listing.buyer===account && state.listing.recipient===state.people.buyer.identity)
  await preflight(state.listing,blob,meter)
  ciphertext=blob; verified=state.ids.catalog
}
async function act(step) {
  if(step==='connect') {
    const result=await wallet(step,{op:'connect'})
    account=result.address
    const keys=identity(),person={address:account,public:hex(keys.publicKey)}
    try {
      if(state.role==='buyer')
        await persist({...state,people:{...state.people,buyer:person}},keys.secretKey)
      await api('connect',person)
    } finally { keys.secretKey.fill(0) }
  } else if(step==='catalog'){
    const title=$('title').value.trim(), price=Number($('price').value)
    assert(/^[\p{L}\p{N}_ .()\-]{1,72}$/u.test(title),'请填写简短的测试名称')
    assert(Number.isSafeInteger(price)&&price>=10&&price<=10000000,
      '尚未签名。价格应为 10 到 10,000,000 的整数，最低收款额为 10。')
    quote(payment({...state.source,address:state.people.buyer.address,value:price+100000},
      state.people.seller.address,price,137))
    const {meta,packet,secret:material}=await encrypt($('file').files[0],meter)
    secret=material
    const result=await meter.measure('network',()=>request('/cipher',packet,'application/octet-stream'))
    assert(result.cipher===meta.cipher,'密文传输后指纹不匹配')
    const listing={...meta,title,price,buyer:state.people.buyer.address,recipient:state.people.buyer.identity}
    await persist({...state,listing},secret)
    await sign(step,{listing})
  } else if(step==='fees'){
    const txid=$('feeTx').value.trim(), vout=$('feeN').valueAsNumber
    assert(/^[a-f0-9]{64}$/.test(txid) && Number.isSafeInteger(vout) && vout>=0 && vout<4294967295,
      '请填写交易号和输出序号')
    await api('fees',{txid,vout})
  } else if(step==='verify'){
    await verifyPacket()
  } else if(step==='recover'){
    await live()
    checkPending(state,pending)
    if(pending.step==='pay')await verifyPacket()
    if(pending.step==='honest')assert(saved,'需要已保存文件的本机回执')
    await sign(pending.step,{evidence:pending.intent.record?.content.evidence_hash},pending.wrap,true)
  } else if(step==='deliver'){
    const buyer=state.people.buyer
    assert(buyer.profile_hash===await hash(publicBytes(buyer)))
    const wrapped=await wrap(state,secret)
    await sign('deliver',{},wrapped)
  } else if(step==='decrypt'){
    if(!ciphertext){
      const blob=await downloadPacket()
      await preflight(state.listing,blob,meter)
      ciphertext=blob
    }
    const plain=await decrypt(state,secret,ciphertext,meter)
    await live()
    url=URL.createObjectURL(plain)
    $('download').href=url
  } else if(step==='saved'){
    assert(url&&downloaded,'请确认文件已保存')
    await live()
    await confirmed(state)
    forget()
    saved=true
  } else if(step==='honest'){
    assert(saved,'请先核验原文件并确认保存')
    await sign(step,{evidence:await fingerprint(JSON.stringify(['received',state.ids.paid,state.ids.deliver,state.listing.hash]))})
  } else if(step==='fraud'){
    const claim=$('evidence').value.trim()
    assert(claim.length>=5,'请填写测试指控依据')
    await sign(step,{evidence:await fingerprint(JSON.stringify(['claim',state.ids.paid,claim]))})
  } else if(step==='next'){
    await api('next')
  } else await sign(step)
}
const downloadPacket=()=>meter.measure('network',()=>request('/download',{order:state.order,txid:state.ids.catalog}))
async function run(step) {
  if(busy||stopped||!state||$(step).hidden)return
  busy=true; generation++
  document.body.dataset.busy='1'
  marker(step,'start')
  phase('processing')
  show('error',false)
  meter.reset(); show('work',false); text('timing','')
  text('status','正在本机处理…')
  document.querySelectorAll('button,input,textarea').forEach(x=>{x.disabled=true})
  try {
    await act(step)
    await refresh()
    if(stopped)return
    text('status',step==='fees'?'已选择记录资金，尚未签名。':step==='verify'?'密文核验通过，尚未请求付款。':
      step==='saved'?'已清除本单临时密钥。':step==='decrypt'?'逐块认证通过，原件 SHA-256 一致。':step==='connect'||step==='next'?'':'已在两个本机节点确认。')
    marker(step,'done');phase('idle')
  } catch (e) {
    const current=document.body.dataset.phase
    // A lagging replica can catch up. Only re-read state here, never sign
    // or submit in a recovery path without another explicit user action.
    if (e.waiting && (current==='processing'||recoverable(step)||step==='recover')) {
      try {await refresh()} catch {pause(state)}
    } else if (['approval','confirming','submitting'].includes(current)||paidOnce&&step==='pay') pause(state)
    phase('error')
    marker(step,'error')
    const guide=stopped&&(recoverable(step)||step==='recover')&&!state.halted?
      '请先核账。若已签但未提交，请在原配置刷新并选择「取回已签原文并提交」，切勿重新签字。':''
    const outcome=current==='submitting'?'提交结果待核对，切勿重复付款。':
      current==='confirming'?'已签待取回，请先核账。':current==='approval'?'请先核对钱包签署状态。':''
    text('status','');text('error',outcome+(e.message || '处理失败，本次操作已停止')+' '+guide)
    show('error');render()
  } finally {
    busy=false;document.body.dataset.busy='0'
    document.querySelectorAll('button,input,textarea').forEach(x=>{x.disabled=stopped})
  }
}
steps.forEach(id=>$(id).addEventListener('click',()=>run(id)))
$('download').addEventListener('click',e=>{
  if(busy||stopped||!url){e.preventDefault();return}
  downloaded=true
  show('saved')
})
addEventListener('pagehide',()=>{stopped=true;clean()})
addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
async function poll() {
  if(refreshing||stopped)return
  refreshing=true
  const n=generation
  try {
    const next=await api('state')
    if(next.halted){pause(next);return}
    if(busy||n!==generation)return
    if(!state||!same(state,next))await advance(next)
  } catch {
    pause(state,'无法核实订单、本地密钥或节点，请暂停并人工核账')
  } finally {refreshing=false}
}
// A second tab must not retain a copy of the key after the first confirms erasure.
async function start() {
  await navigator.locks.request('r8-active-order',{ifAvailable:true},async lock=>{
    if(!lock)return pause(null,'同一交易页已打开，请回到原页面，勿重复操作')
    const done=new Promise(resolve=>addEventListener('pagehide',resolve,{once:true}))
    poll()
    const timer=setInterval(poll,600)
    await done
    clearInterval(timer)
  })
}
start().catch(()=>pause(null,'浏览器无法锁定订单，请停止并人工核账'))
