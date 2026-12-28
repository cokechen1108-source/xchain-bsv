import { binary,hex } from './vault.js';
const utf8 = new TextEncoder();
const frame = 16 * 1024, block = frame * 32;
const curve = { name: 'ECDH', namedCurve: 'P-256' };
const invalid = () => { throw new Error('传输数据或顺序异常，请重新连接'); };
export async function ephemeral() {
  const pair = await crypto.subtle.generateKey(curve, false, ['deriveBits']);
  return { privateKey: pair.privateKey, publicKey: hex(await crypto.subtle.exportKey('raw', pair.publicKey)) };
}
async function keyDeriver(privateKey, peer, context) {
  if (typeof peer !== 'string' || !/^04[0-9a-f]{128}$/.test(peer)) invalid();
  const publicKey = await crypto.subtle.importKey('raw', binary(peer), curve, false, []);
  const bits = await crypto.subtle.deriveBits({ ...curve, public: publicKey }, privateKey, 256);
  const base = await crypto.subtle.importKey('raw', bits, 'HKDF', false, ['deriveKey']);
  return (salt, algorithm, usages) => crypto.subtle.deriveKey(
    { name: 'HKDF', hash: 'SHA-256', salt: utf8.encode(salt), info: utf8.encode(context) }, base, algorithm, false, usages);
}

// 只使用宿主为本单配对的公钥。双向证明持有对应私钥，认证和包裹使用独立的派生密钥。
async function sessionKeys(privateKey, peer, context) {
  const derive = await keyDeriver(privateKey, peer, context);
  const wrapping = await derive('ds-wrap-v1', { name: 'AES-GCM', length: 256 }, ['encrypt', 'decrypt']);
  const auth = await derive('ds-auth-v1', { name: 'HMAC', hash: 'SHA-256', length: 256 }, ['sign', 'verify']);
  const data = values => utf8.encode(JSON.stringify(values));
  return {
    wrapping,
    async sign(...values) { return hex(await crypto.subtle.sign('HMAC', auth, data(values))); },
    async check(mac, ...values) {
      if (typeof mac !== 'string' || !/^[a-f0-9]{64}$/.test(mac) ||
          !await crypto.subtle.verify('HMAC', auth, binary(mac), data(values))) invalid();
    },
  };
}
export async function wrapKey(privateKey, peer, context) {
  return (await sessionKeys(privateKey, peer, context)).wrapping;
}
