import {createRequire} from 'node:module'
import {join,dirname,resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {readFileSync,mkdirSync,copyFileSync} from 'node:fs'
const src=dirname(fileURLToPath(import.meta.url))
const [modules,dest]=process.argv.slice(2)
if(!modules || !dest)throw Error('node build.mjs NODE_MODULES NEW_DIR')
const root=resolve(modules),out=resolve(dest)
for(const [pkg,v] of Object.entries({'@noble/post-quantum':'0.8.1','@noble/hashes':'2.5.1',esbuild:'0.28.2'})){
  if(JSON.parse(readFileSync(join(root,pkg,'package.json'),'utf8')).version!==v)throw Error(pkg)
}
mkdirSync(out,{mode:0o700})
for(const f of ['index.html','style.css'])copyFileSync(join(src,f),join(out,f))
for(const name of ['hashes','post-quantum'])copyFileSync(join(root,'@noble',name,'LICENSE'),join(out,'LICENSE-'+name+'.txt'))
await createRequire(import.meta.url)(join(root,'esbuild')).build({
  entryPoints:[join(src,'src/app.js')],outfile:join(out,'app.js'),nodePaths:[root],
  platform:'browser',bundle:true,format:'esm',target:'chrome120',minify:true,legalComments:'inline'
})
