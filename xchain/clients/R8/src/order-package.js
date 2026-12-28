import { measure } from './file-progress.js';
import { localSource, random, hex, binary, sealFile, digest, checkedFile, cacheSellerPacket, readLocal, readSecret,
  sellerId, sellerPacketId, preparedId, hasLocal, syncSellerCache } from './vault.js';

const word = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
// 不在包中披露文件内容。
const legacySampleSize = bytes => Math.min(256, Math.floor(bytes / 100));

export function orderContext(t, l) {
  const { id, buyer, seller, listingId, amount, lockFee, settleFee, commission, sellerNet } = t;
  if (t.fingerprint !== l.fingerprint || t.license !== l.license || t.mode !== l.mode ||
      ![lockFee, settleFee, commission, sellerNet].every(v => typeof v === 'string' && /^(0|[1-9]\d*)$/.test(v)) ||
      BigInt(commission) + BigInt(sellerNet) !== BigInt(amount)) throw new Error('本单条款或分账明细不完整，请刷新核对');
  return JSON.stringify(['ds-delivery-xchain-local-v2', id, listingId, buyer, seller, amount, l.fingerprint,
    l.license, l.mode, lockFee, settleFee, commission, sellerNet,
    ...(l.delivery === 'result' ? ['result', t.inputFingerprint, t.resultFingerprint] : [])]);
}

async function fileKey(context, factor, secret) {
  const base = await crypto.subtle.importKey('raw', binary(factor), 'HKDF', false, ['deriveBits']);
  return crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt: binary(secret),
    info: new TextEncoder().encode(context) }, base, 256);
}

export async function encryptOrder({ context, listing }, file, receiver, draw, signal, meter) {
  if (!Number.isInteger(draw) || draw < 0 || draw >= 2 ** 32) throw new Error('无效的接收参数');
  const factor = hex(random(32)), secret = hex(random(32));
  const key = await crypto.subtle.importKey('raw', await fileKey(context, factor, secret), 'AES-GCM', false, ['encrypt']);
  const packet = await sealFile(key, listing.fingerprint, file, signal, meter);
  return { packet, details: { factor, secret, secretHash: await digest(binary(secret)),
    ext: file.name.split('.').at(-1), receiver, draw, sample: '' } };
}

// 买家先用自己的私钥解出因子，在本机重算四个承诺，宿主独立核对签单和秘密保管回执。
export async function commitments(context, packet, { factor, secretHash, ext, receiver, draw, sample }) {
  if (sample !== '' || !word(factor) || !word(secretHash) || !/^04[0-9a-f]{128}$/.test(receiver) ||
      !/^[a-z0-9]{1,8}$/.test(ext) || typeof sample !== 'string' ||
      (sample && (packet.cipher instanceof Blob || !/^[a-f0-9]+$/.test(sample) || sample.length !== 2 * legacySampleSize(packet.cipher.byteLength - 16)))) {
    throw new Error('专属钥匙包内容无效，已停止锁款');
  }
  const factorHash = await digest(binary(factor));
  const packageHash = await digest(JSON.stringify([context, receiver, packet.iv, packet.digest,
    secretHash, factorHash, ext, draw, sample]));
  return { digest: packet.digest, factorHash, secretHash, packageHash };
}

export async function openOrder(order, packet, { factor, secretHash, ext }, secret, signal, meter) {
  if (!word(secret) || await digest(binary(secret)) !== secretHash) throw new Error('领取秘密与本单承诺不匹配');
  const saved = { key: hex(await fileKey(order.context, factor, secret)), ext };
  const file = await checkedFile(packet, saved, order.listing.fingerprint, signal, meter);
  return { file, saved };
}
