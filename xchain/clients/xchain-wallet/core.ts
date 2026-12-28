import { ml_dsa44 } from '@noble/post-quantum/ml-dsa.js'
import { bytesToHex } from '@noble/hashes/utils.js'
export function withKey<T>(seed: Uint8Array, run: (pub: Uint8Array, secret: Uint8Array) => T): T {
  if (!(seed instanceof Uint8Array) || seed.length !== 32) throw new Error('钱包种子须为 32 字节。')
  const copy = Uint8Array.from(seed)
  try {
    const pair = ml_dsa44.keygen(copy)
    try {
      return run(pair.publicKey, pair.secretKey)
    } finally {
      pair.secretKey.fill(0)
    }
  } finally {
    copy.fill(0)
  }
}

export function publicKey(seed: Uint8Array) {
  return withKey(seed, pub => bytesToHex(pub))
}
export function signMessage(seed: Uint8Array, message: Uint8Array) {
  return withKey(seed, (pub, secret) => {
    const sig = ml_dsa44.sign(message, secret)
    if (sig.length !== 2420 || !ml_dsa44.verify(sig, message, pub)) throw Error('签名未通过本地复核')
    return bytesToHex(sig)
  })
}
