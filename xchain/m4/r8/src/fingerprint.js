import { measure } from './file-progress.js';
import { SHA256 } from './sha256.js';

// 本机演示一次发布一个文件。
export const MAX_FILE_BYTES = 64 * 1024 * 1024;
const hash = async bytes => new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');

const chunk = 2 * 1024 * 1024;

async function* slices(blob, signal, meter) {
  for (let i = 0; i < blob.size; i += chunk) {
    signal?.throwIfAborted();
    const part = await measure(meter, 'io', () => blob.slice(i, i + chunk).arrayBuffer());
    signal?.throwIfAborted();
    yield new Uint8Array(part);
  }
}

// 保持标准 SHA-256，切片仅用于限定读取时的内存，不改变摘要。
export async function hashBlob(blob, signal, meter, phase = '正在校验密文') {
  meter?.update(phase, 0, blob.size);
  signal?.throwIfAborted();
  if (blob.size <= chunk) {
    const raw = await measure(meter, 'io', () => blob.arrayBuffer());
    const digest = await measure(meter, 'crypto', () => hash(raw));
    meter?.update(phase, blob.size, blob.size);
    signal?.throwIfAborted();
    return hex(digest);
  }
  const sha = new SHA256();
  for await (const bytes of slices(blob, signal, meter)) {
    await measure(meter, 'crypto', () => sha.update(bytes));
    meter?.update(phase, sha.length, blob.size);
  }
  return sha.hex();
}
