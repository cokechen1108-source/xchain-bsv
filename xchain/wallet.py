"""In-memory test-wallet tools. Each role has an independent, authenticated backup."""
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from pq import Key
from tx import NETWORK, GENESIS, Tx, p2pk, sha, lock, decode_address

ROLES = ('daily', 'spare', 'recovery')
PREFIX = b'XCLB\x01' + NETWORK.encode() + bytes.fromhex(GENESIS)

def _derive(passphrase, salt):
    if type(passphrase) is not bytes or len(passphrase)<16:
        raise ValueError('independent backup credential required')
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(passphrase)

def seal(seed,role,passphrase):
    """Call once with a fresh 32-byte lab seed. Do not print or log the returned data."""
    salt,nonce=os.urandom(16),os.urandom(12)
    aad=PREFIX + bytes([ROLES.index(role)]) + sha(Key(seed).public)
    return aad + salt + nonce + AESGCM(_derive(passphrase,salt)).encrypt(nonce,seed,aad)

def restore(blob,role,passphrase,expected_id):
    aad=PREFIX + bytes([ROLES.index(role)]) + expected_id
    if len(expected_id)!=32 or len(blob)!=len(aad)+76 or not blob.startswith(aad):
        raise ValueError('foreign backup, role, or identity')
    tail=blob[len(aad):]
    cipher=AESGCM(_derive(passphrase,tail[:16]))
    key=Key(cipher.decrypt(tail[16:28],tail[28:],aad))
    if sha(key.public)!=expected_id:
        raise ValueError('mismatched public key')
    return key

def ordinary(tx,public,recipient,amount,fee,expiry):
    """Verify an ordinary single-recipient quote, separate from contract settlement."""
    own=p2pk(public)
    if (not isinstance(tx,Tx) or not tx.inputs or len(tx.inputs)>64 or tx.memo or tx.locktime or
            tx.expiry!=expiry or any(type(x)!=int or x<0 for x in (amount,fee,expiry)) or not amount):
        raise ValueError('ordinary payment terms')
    seen=set()
    for inp in tx.inputs:
        ref=(inp.txid,inp.index)
        if ref in seen or inp.redeem!=own or inp.sequence!=0xffffffff or inp.value<=0:
            raise ValueError('source mismatch')
        seen.add(ref)
    expected=[(amount,decode_address(recipient))]
    remaining=sum(i.value for i in tx.inputs)-fee-amount
    if remaining<0:
        raise ValueError('insufficient')
    if remaining:
        expected.append((remaining,lock(own)))
    if tuple(expected)!=tx.outputs:
        raise ValueError('unexpected payout, fee, or change')
    return tx.wire()
