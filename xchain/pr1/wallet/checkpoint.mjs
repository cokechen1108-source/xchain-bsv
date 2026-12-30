// Local to this extension profile. Not part of the downloadable backup.
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { network,genesis } from '../../m2/sdk/sdk.mjs'

const digest=s=>bytesToHex(sha256(new TextEncoder().encode(s)))
const require=(v,code='OLD_BACKUP')=>{if(!v)throw Error(code)}
const headAt=(archive,n)=>digest(n ? archive.records[n-1] : archive.seed)

// openJournal has already checked every encrypted link and authenticated count.
// Never trust archive metadata or a claimed wallet address before decryption.
export async function activate(local,vault,archive,account,creating,incomplete=false) {
  const key='checkpoint:'+digest([network,genesis,account.publicKey].join('/'))
  const previous=(await local.get(key))[key]
  const count=archive.count
  if(previous!==undefined){
    require(!creating && Number.isSafeInteger(previous?.count) && previous.count>=0 &&
      previous.count<=count && typeof previous.active==='boolean' &&
      previous.head===headAt(archive,previous.count))
  }
  let row={count,head:headAt(archive,count),
    active:!incomplete && (creating || !!(previous?.active && previous.count===count)),
    confirmation:previous?.confirmation??null}
  await local.set({vault,[key]:row})

  let proof=vault.proof
  async function unchanged(){
    const stored=await local.get([key,'vault'])
    require(stored.vault?.bank===vault.bank && stored.vault.count===row.count &&
        stored.vault.proof===proof &&
        stored[key]?.count===row.count && stored[key].head===row.head &&
        stored[key].active===row.active)
  }

  return {
    readonly:()=>!row.active,
    async receipt(){
      await this.writable()
      return {network,genesis,serial:String(row.count),fingerprint:row.head}
    },
    async confirm(serial,fingerprint,acknowledged) {
      require(!incomplete,'INCOMPLETE')
      require(!row.active && acknowledged===true && serial===String(row.count) &&
        typeof fingerprint==='string' && fingerprint===row.head,'UNVERIFIED')
      await unchanged()
      const next={...row,active:true,confirmation:{count:row.count,head:row.head,utc:Date.now()}}
      await local.set({[key]:next})
      row=next
    },
    async writable(){
      require(!incomplete,'INCOMPLETE')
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
