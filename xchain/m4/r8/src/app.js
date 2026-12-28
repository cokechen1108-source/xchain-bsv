// R8 minimal local flow. No platform key, arbitration or automatic payment retries.
import { identity, hex, hash, fingerprint, encrypt, preflight, wrap, decrypt } from './transfer.js'
import { fileProgress } from './file-progress.js'
const $ = id => document.getElementById(id)
const show = (id,on=true) => { $(id).hidden=!on }
const text = (id,value) => { $(id).textContent=value }
const assert = (ok,msg='交易信息与当前步骤不符') => { if (!ok) throw Error(msg) }
const steps = ['connect','identity','catalog','promise','verify','pay','paid','deliver','decrypt','honest','fraud','next']
const labels = {identity:'身份声明',catalog:'目录存证',promise:'交付承诺',pay:'直接付款',
  paid:'付款凭证',deliver:'履约声明',honest:'履约好评',fraud:'买方曝光'}
const fmt = n=>n.toLocaleString('en-US')
const short = t=> t.slice(0,11)+'…'+t.slice(-8)
const keys = identity()
let state, account, secret, ciphertext, verified, url, paidOnce=false, stopped=false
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
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':kind,'X-R8':'local'},
    body:kind==='application/json'?JSON.stringify(payload):payload,cache:'no-store',redirect:'error'})
  assert(r.ok,'本机节点未确认此步骤，请核对记录，勿重复签字')
  return path==='/download'?r.blob():r.json()
}
const api=(action,args={})=>request('/api',{action,...args})
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
function detail(name,value,mono=false) {
  const dt=document.createElement('dt'),dd=document.createElement('dd')
  dt.textContent=name
  dd.textContent=value
  if(mono) dd.className='hash'
  $('details').append(dt,dd)
}
function clean() {
  if(url) URL.revokeObjectURL(url)
  if(secret)secret.fill(0)
  secret=undefined; ciphertext=undefined; verified=undefined; url=undefined; paidOnce=false
  $('download').removeAttribute('href')
  for(const field of ['file','title','evidence'])$(field).value=''
  for(const id of ['work','error'])show(id,false)
  text('status','');text('timing','')
}
function render() {
  const {role,people,listing:m,ids:t,history,round,ready}=state
  const seller=role==='seller',me=people[role], label=seller?'卖方':'买方'
  text('role',label+'工作区')
  text('chain',ready?'双节点 · 高度 '+state.height:'本机隔离链')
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
  if(t.pay)detail('付款交易号',t.pay,true)
  if(t.deliver)detail('交付声明',short(t.deliver),true)
  text('count',history.length+' 条 · 新到旧')
  $('events').replaceChildren()
  for (const h of history.slice().reverse()){
    const row=document.createElement('div')
    row.className='event'
    for(const [tag,value] of [['b',labels[h.step]],['span',(h.role==='seller'?'卖方':'买方')+' · 块 '+h.height],
      ['code',short(h.txid)],['span','已确认']]){
      const v=document.createElement(tag);v.textContent=value;v.title=h.txid;row.append(v)
    }
    $('events').append(row)
  }
  if(!history.length) text('events','签署后可在这里核对区块高度和交易号。')
  for(const id of [...steps,'form','evidenceBox','download'])show(id,false)
  function panel(index,title,desc,...actions) {
    text('stage',title);text('guide',desc)
    document.querySelectorAll('#progress li').forEach((li,i)=>{
      li.className=i<index?'done':i===index?'active':''
    })
    for(const id of actions)show(id)
  }
  if(stopped||state.halted) return panel(0,'本轮已暂停','签字或广播未完成。保留当前窗口和记录，核实交易状态前不要重新付款。')
  if(!me)return panel(0,'连接'+label+'钱包','在独立测试窗口创建钱包，确认共享收款地址。两端连接后本机会生成测试币。','connect')
  if(account!==me.address||hex(keys.publicKey)!==me.public)return panel(0,'测试会话不可恢复','本窗口不持有原会话密钥。请保留已有记录，重新开启独立测试。')
  if(!ready)return panel(0,'等待另一方连接','请在另一个浏览器配置中打开对应的本地页面。')
  if(!me.identity)return panel(0,'发布本轮身份','钱包将签署收件公钥的摘要。只有持有对应私钥的本机窗口才能打开本次交付。','identity')
  if(!people.buyer.identity||!people.seller.identity)return panel(0,'等待对方签署身份','双方都完成身份声明后即可上架文件。')
  if(!t.catalog)return seller?panel(1,'发布数据目录','公开目录名称、价格和指纹。原件只在本机读取，先加密，再签字。','form','catalog')
    :panel(1,'等待卖方上架','卖方正在准备加密文件。上架后可查看数据摘要与价格。')
  if(!t.promise)return seller?panel(1,'签署交付承诺','请核对待交付文件的原件指纹、买方和直付金额。','promise')
    :panel(1,'等待交付承诺','目录已确认，卖方还需要签署针对本笔付款的承诺。')
  if(!t.pay){
    if(seller)return panel(2,'等待买方核验付款','买方需要先核对密文，买方签字后测试币将直接转入你的钱包。')
    if(verified!==t.catalog)return panel(2,'付款前核验','先取回密文，检查大小与上架时的指纹是否一致。此操作不请求付款。','verify')
    return panel(2,'密文指纹一致','将直接支付 '+fmt(m.price)+' 个最小单位。验包不证明原件内容或卖方一定交付，付款没有平台退款保障。','pay')
  }
  if(!t.paid)return seller?panel(2,'已收到直付','等待买方将付款交易与本次承诺关联。')
    :panel(2,'直付已确认','签署一条关联付款交易的记录。只收取本条记录的手续费。','paid')
  if(t.honest||t.fraud) {
    const actions=seller?['next']:url?['download']:[]
    return panel(5,t.honest?'交付完成 · 好评已确认':'买方指控已公开',t.honest?'原件与上架摘要一致，付款、履约和买方好评均已收录。':'这是带付款依据的买方陈述，未经裁决。平台不判定真伪，不执行退款。',...actions)
  }
  if(seller)return t.deliver?panel(4,'等待买方核验原件','已加密交付文件密钥，买方会在本机完成解密与指纹核验。')
    :panel(3,'向买方交付','付款及凭证已经确认。请核实收件人，将加密后的密钥交给买方并签署履约。','deliver')
  if(!t.deliver)return panel(3,'等待卖方交付','付款凭证已确认。若确有争议，可填写事实和依据并署名曝光。','evidenceBox','fraud')
  if(!url)return panel(3,'文件密钥已交付','在本机解密，逐块核验认证标签，再比对原件指纹。','decrypt','evidenceBox','fraud')
  return panel(4,'原件指纹一致','请先下载并检查实际内容。确认符合承诺后，可签署一条公开好评。','download','honest','evidenceBox','fraud')
}
async function refresh() {
  const next=await api('state')
  if(state && next.round!==state.round)clean()
  state=next
  render()
}

async function wallet(step,request) {
  phase('approval')
  marker(step,'approval')
  text('status','文件处理已结束，等待钱包确认。只批准你看过的内容。')
  assert(typeof globalThis.chrome?.runtime?.sendMessage==='function','请加载本机测试钱包并重新开始')
  const res=await chrome.runtime.sendMessage(state.extension,{...request,id:crypto.randomUUID(),network:'xchain-pq-m1'})
  assert(res?.ok,'钱包未签署 · '+(res?.code||'请检查钱包窗口'))
  marker(step,'approved')
  phase('confirming')
  text('status','正在等待两个本机节点确认…')
  return res.result
}

async function sign(step,extra={},wrapped) {
  const intent=await api('intent',{step,...extra})
  assert(same(intent.source,state.source) && intent.source.address===account && intent.rate===137)
  if(step==='pay') {
    assert(!paidOnce && verified===state.ids.catalog && intent.op==='pay' &&
      intent.amount===state.listing.price && intent.to===state.people.seller.address)
    paidOnce=true
  } else {
    const {namespace,type,ref,content}=intent.record
    assert(intent.op==='record')
    if(step==='catalog') assert(namespace==='r8.data' && type==='listing' &&
      ref===state.people.seller.identity && Object.keys(content).length===Object.keys(extra.listing).length &&
      Object.entries(content).every(([key,v])=>extra.listing[key]===v))
    else assert(namespace==='xchain.credit' && type===step)
    if(step==='identity') assert(content.profile_hash===await hash(keys.publicKey))
    if(step==='promise') assert(content.buyer===state.listing.buyer &&
      content.amount===state.listing.price && content.data_hash===state.listing.hash)
    if(step==='paid') assert(ref===state.ids.promise && content.payment_txid===state.ids.pay && content.vout===0)
    if(step==='deliver') assert(ref===state.ids.paid && content.data_hash===state.listing.hash)
    if(step==='honest'||step==='fraud')assert(content.evidence_hash===extra.evidence &&
      ref===state.ids[step==='honest'?'deliver':'paid'])
  }
  const result=await wallet(step,intent)
  const receipt=await api('submit',{step,result,wrap:wrapped,evidence:extra.evidence})
  assert(receipt.txid===result.transaction.txid)
}
async function act(step) {
  if(step==='connect') {
    const result=await wallet(step,{op:'connect'})
    account=result.address
    await api('connect',{address:account,public:hex(keys.publicKey)})
  } else if(step==='catalog'){
    const title=$('title').value.trim(), price=Number($('price').value)
    assert(/^[\p{L}\p{N}_ .()\-]{1,72}$/u.test(title),'请填写简短的测试名称')
    assert(Number.isSafeInteger(price)&&price>=1&&price<=10000000,'价格应为 1 到 10,000,000 的整数')
    const {meta,packet,secret:material}=await encrypt($('file').files[0],meter)
    secret=material
    const result=await meter.measure('network',()=>request('/cipher',packet,'application/octet-stream'))
    assert(result.cipher===meta.cipher,'密文传输后指纹不匹配')
    const listing={...meta,title,price,buyer:state.people.buyer.address,recipient:state.people.buyer.identity}
    await sign(step,{listing})
  } else if(step==='verify'){
    verified=undefined; ciphertext=undefined
    const blob=await meter.measure('network',()=>request('/download',{txid:state.ids.catalog}))
    assert(state.listing.buyer===account && state.listing.recipient===state.people.buyer.identity)
    await preflight(state.listing,blob,meter)
    ciphertext=blob; verified=state.ids.catalog
  } else if(step==='deliver'){
    const buyer=state.people.buyer
    assert(buyer.profile_hash===await hash(Uint8Array.from(buyer.public.match(/../g),v=>parseInt(v,16))))
    const wrapped=await wrap(state,secret)
    await sign(step,{},wrapped)
    secret.fill(0); secret=undefined
  } else if(step==='decrypt'){
    const plain=await decrypt(state,keys.secretKey,ciphertext,meter)
    url=URL.createObjectURL(plain)
    $('download').href=url
  } else if(step==='honest'){
    assert(url,'请先核验原文件')
    await sign(step,{evidence:await fingerprint(JSON.stringify(['received',state.ids.paid,state.ids.deliver,state.listing.hash]))})
  } else if(step==='fraud'){
    const claim=$('evidence').value.trim()
    assert(claim.length>=5,'请填写测试指控依据')
    await sign(step,{evidence:await fingerprint(JSON.stringify(['claim',state.ids.paid,claim]))})
  } else if(step==='next'){
    await api('next')
  } else await sign(step)
}
async function run(step) {
  if(busy||stopped)return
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
    text('status',step==='verify'?'密文核验通过，尚未请求付款。':
      step==='decrypt'?'逐块认证通过，原件 SHA-256 一致。':step==='connect'||step==='next'?'':'已在两个本机节点确认。')
    marker(step,'done');phase('idle')
  } catch (e) {
    if (['approval','confirming'].includes(document.body.dataset.phase)||paidOnce&&step==='pay') stopped=true
    phase('error')
    marker(step,'error')
    text('status','');text('error',e.message || '处理失败，本次操作已停止')
    show('error');render()
  } finally {
    busy=false;document.body.dataset.busy='0'
    document.querySelectorAll('button,input,textarea').forEach(x=>{x.disabled=false})
  }
}
steps.forEach(id=>$(id).addEventListener('click',()=>run(id)))
addEventListener('pagehide',()=>{keys.secretKey.fill(0);clean()})
async function poll() {
  if(busy||refreshing||stopped)return
  refreshing=true
  const n=generation
  try {
    const next=await api('state')
    if(busy||n!==generation)return
    if(!state||!same(state,next)) {
      if(state && next.round!==state.round)clean()
      if(state && next.height!==state.height) text('status','')
      state=next;render()
    }
  } catch {
    if(!busy){text('error','本机服务未连接，已暂停操作');show('error');stopped=true
      document.querySelectorAll('button').forEach(x=>{x.disabled=true})}
  } finally {refreshing=false}
}
poll()
setInterval(poll,600)
