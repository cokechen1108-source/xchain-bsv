// Only encrypted records cross between the dashboard and extension storage.
// Avoid sending the complete history through a single runtime message.
const check = ok=>{if(!ok)throw Error('STORAGE')}
const slot = (bank,index)=>'signed:'+bank+':'+index
const pageSize=32
export const maxArchiveBytes=384*1024*1024
export function requireHistory(vault) {
  if(vault?.version===1)throw Error('SEED_ONLY')
  check(vault?.version===3)
}
function validate(header) {
  requireHistory(header)
  check(typeof header.bank==='string' && /^[a-f0-9-]{36}$/.test(header.bank))
  check(Number.isSafeInteger(header.count) && header.count>=0 && header.count<=100000)
}
function* pages(bank,count) {
  for(let start=0;start<count;start+=pageSize)
    yield Array.from({length:Math.min(count-start,pageSize)},(_,i)=>slot(bank,start+i))
}
export async function* readPages(local,header) {
  validate(header)
  for(const names of pages(header.bank,header.count)) {
    const part=await local.get(names)
    yield names.map(name=>{
      check(typeof part[name]==='string' && part[name].length<=256*1024)
      return part[name]
    })
  }
}
export async function readArchive(local,header) {
  const {bank,...fields}=header
  const records=[]
  for await (const page of readPages(local,header))records.push(...page)
  return {...fields,records}
}

// Only the worker may build the filtered stream. Never fall back to reading
// the active bank if a page fails, the wallet locks or the history changes.
export async function downloadBackup(rpc,local) {
  const first=await rpc({op:'backup'})
  let archive, receipt, stamp
  if (first.token) {
    const records=[]
    for (;;) {
      const part=await rpc({op:'backupPage',token:first.token,offset:records.length})
      if (part.records) {
        check(part.records.length>0 && part.records.length<=pageSize)
        records.push(...part.records)
        continue
      }
      check(records.length===part.header.count)
      archive={...part.header,records}
      receipt=part.receipt
      stamp=part.stamp
      break
    }
  } else {
    archive=await readArchive(local,first.vault)
    receipt=first.receipt
    stamp=first.stamp
  }
  await rpc({op:'backupStatus',stamp})
  return {archive,receipt,stamp,withheld:!!first.token || !!first.withheld}
}

export async function append(checkpoint,bank,header,item,committingPair=false) {
  validate({...header,bank})
  // One storage mutation commits the encrypted entry and the updated proof.
  const mutation={vault:{...header,bank},[slot(bank,header.count-1)]:item}
  if(committingPair)mutation.pairIntent=null
  await checkpoint.commit(header,item,mutation)
}

// Stage under a unique bank. Only a fully verified import can become active.
export async function stage(local,archive) {
  requireHistory(archive)
  const {records,network,version,salt,seed,count,proof}=archive
  check(Object.keys(archive).sort().join() === 'count,network,proof,records,salt,seed,version')
  check(Array.isArray(records) && records.length===count && !(await local.get('vault')).vault)
  const header={network,version,salt,seed,count,proof,bank:crypto.randomUUID()}
  validate(header)
  let offset=0
  try {
    for(const names of pages(header.bank,count)) {
      const batch={}
      for(const name of names) {
        const item=records[offset++]
        check(typeof item==='string' && item.length<=256*1024)
        batch[name]=item
      }
      await local.set(batch)
    }
    return header
  } catch(error) {
    await discard(local,header)
    throw error
  }
}
export async function discard(local,header) {
  if(header?.version!==3)return
  validate(header)
  const {vault}=await local.get('vault')
  if(vault?.bank===header.bank)return
  for(const names of pages(header.bank,header.count))await local.remove(names)
}
