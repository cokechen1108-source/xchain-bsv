// Local to this extension profile. Not part of the downloadable backup.
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { network,genesis } from '../../m2/sdk/sdk.mjs'
import { readPages } from './storage.mjs'

const digest=s=>bytesToHex(sha256(new TextEncoder().encode(s)))
const require=(v,code='OLD_BACKUP')=>{if(!v)throw Error(code)}
const headAt=(archive,n)=>digest(n ? archive.records[n-1] : archive.seed)

// openJournal has already checked every encrypted link and authenticated count.
// Never trust archive metadata or a claimed wallet address before decryption.
export async function activate(local,vault,archive,account,creating,journal,restoring=false) {
  const key='checkpoint:'+digest([network,genesis,account.publicKey].join('/'))
  const previous=(await local.get(key))[key]
  const count=archive.count
  if(previous!==undefined){
    require(!creating && Number.isSafeInteger(previous?.count) && previous.count>=0 &&
      previous.count<=count && typeof previous.active==='boolean' &&
      previous.head===headAt(archive,previous.count))
  }
  let row={count,head:headAt(archive,count),
    active:creating || !!(!restoring && previous?.active && previous.count===count),
    confirmation:previous?.confirmation??null}
  await local.set({vault,[key]:row})

  // Only an unconfirmed import needs a copy to compare against staged rows.
  let proof=vault.proof, staged=row.active ? null : archive.records
  async function unchanged(){
    const stored=await local.get([key,'vault'])
    require(stored.vault?.bank===vault.bank && stored.vault.count===row.count &&
        stored.vault.proof===proof && stored.vault.seed===vault.seed &&
        stored.vault.salt===vault.salt && stored.vault.network===vault.network &&
        stored.vault.version===vault.version &&
        stored[key]?.count===row.count && stored[key].head===row.head &&
        stored[key].active===row.active)
  }

  return {
    readonly:()=>!row.active,
    async receipt(){
      await this.writable()
      return {network,genesis,serial:String(row.count)}
    },
    async confirm(serial,fingerprint,acknowledged) {
      require(!row.active && acknowledged===true && serial===String(row.count) &&
        journal?.matchesReceipt(row.count,row.head,fingerprint),'UNVERIFIED')
      // Refuse if an import changed between unlock and confirmation, including
      // an edited prefix under an otherwise unchanged local checkpoint.
      let i=0
      for await (const page of readPages(local,vault))
        for (const item of page)require(item===staged[i++],'OLD_BACKUP')
      require(i===row.count)
      await unchanged()
      const next={...row,active:true,confirmation:{count:row.count,head:row.head,utc:Date.now()}}
      await local.set({[key]:next})
      row=next
      staged=null
    },
    async writable(){
      require(row.active,'UNVERIFIED')
      await unchanged()
    },
    async commit(header,item,mutation) {
      await this.writable()
      require(header.count===row.count+1 && mutation.vault?.bank===vault.bank)
      const next={...row,count:header.count,head:digest(item)}
      // One storage mutation; a failed write releases no signature.
      await local.set({...mutation,[key]:next})
      proof=header.proof
      row=next
    }
  }
}
