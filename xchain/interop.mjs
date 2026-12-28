// Node side of the interoperability test. Use an existing, pinned wallet dependency.
import {pathToFileURL} from 'node:url';
import {readFileSync} from 'node:fs';
const {ml_dsa44: m} = await import(pathToFileURL(process.argv[2]));
const {tests,pub,msg,sig} = JSON.parse(readFileSync(0, 'utf8'));
const raw = s => new Uint8Array(Buffer.from(s,'hex')), hex = x => Buffer.from(x).toString('hex');
const results = tests.map(x => m.verify(raw(x.signature),raw(x.message),raw(x.pk),{context:raw(x.context)}));
if (!m.verify(raw(sig),raw(msg),raw(pub))) throw Error('OpenSSL to wallet');
const pair = m.keygen();
const signature = m.sign(raw(msg),pair.secretKey);
pair.secretKey.fill(0);
console.log(JSON.stringify({results,pub:hex(pair.publicKey),sig:hex(signature)}));
