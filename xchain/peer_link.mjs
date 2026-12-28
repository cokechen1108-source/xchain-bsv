// Dedicated P2P or Stratum pairing. Use separate certificates for each service.
import net from 'node:net'
import tls from 'node:tls'
import { X509Certificate } from 'node:crypto'

const [mode, portString, peerString, address = '127.0.0.1', ...rest] = process.argv.slice(2)
const loopback = '127.0.0.1'
const service = process.env.XCHAIN_LINK_SERVICE || 'p2p'
if (!['p2p','stratum'].includes(service)) throw new Error('Unsupported service')
const protocol = 'xchain-local-v2/' + service
function port(s) {
  if (!/^[1-9][0-9]{3,4}$/.test(s) || +s < 1024 || +s > 65535)
    throw new Error('Expected an unprivileged port')
  return +s
}
if (rest.length || !['listen', 'dial'].includes(mode) || !net.isIP(address) ||
    ['0.0.0.0','::'].includes(address)) throw new Error('Specify listen|dial, two ports and a single numeric IP')
const localPort = port(portString)
const destination = port(peerString)
if (localPort === destination && address === loopback) throw new Error('Self forwarding is disabled')
const { XCHAIN_TLS_KEY_PEM: key, XCHAIN_TLS_CERT_PEM: cert, XCHAIN_PEER_CERT_PEM: ca } = process.env
if (!key || !cert || !ca) throw new Error('Missing local key or public certificates')
delete process.env.XCHAIN_TLS_KEY_PEM
const pin = new X509Certificate(ca).fingerprint256
if (pin === new X509Certificate(cert).fingerprint256) throw new Error('Use distinct identities')
const tlsOptions = { key, cert, ca, minVersion: 'TLSv1.3', rejectUnauthorized: true,
  ALPNProtocols: [protocol], secureOptions: 0 }
const samePeer = leaf => leaf?.fingerprint256 === pin
const authenticated = socket => socket.authorized && socket.alpnProtocol === protocol &&
  samePeer(socket.getPeerCertificate())
const sockets = new Set()
function track(socket) {
  sockets.add(socket)
  socket.on('error', () => socket.destroy())
  socket.once('close', () => sockets.delete(socket))
  socket.setTimeout(15000, () => socket.destroy())
  return socket
}
function couple(a, b) {
  a.once('close', () => b.destroy())
  b.once('close', () => a.destroy())
}
function relay(plain, secure) {
  if (!authenticated(secure)) {
    secure.destroy()
    plain.destroy()
    return
  }
  plain.setTimeout(300000)
  secure.setTimeout(300000)
  plain.pipe(secure)
  secure.pipe(plain)
}
const listener = mode === 'listen'
  ? tls.createServer({ ...tlsOptions, requestCert: true, handshakeTimeout: 10000 }, secure => {
      if (!authenticated(secure)) return secure.destroy()
      track(secure)
      const plain = track(net.connect(destination, loopback))
      couple(plain, secure)
      plain.once('connect', () => relay(plain, secure))
    })
  : net.createServer({ pauseOnConnect: true }, plain => {
      track(plain)
      // Peer identity is the pre-exchanged certificate, never DNS or first use.
      const secure = track(tls.connect({ ...tlsOptions, host: address, port: destination,
        checkServerIdentity: (_, leaf) => samePeer(leaf) ? undefined : new Error('Wrong peer')
      }))
      couple(plain, secure)
      secure.once('secureConnect', () => relay(plain, secure))
    })
listener.maxConnections = 8
listener.on('error', err => {
  console.error('Link failed', err.code)
  process.exitCode = 1
})
listener.listen(localPort, mode === 'listen' ? address : loopback, () => console.log('ready'))
function stop() {
  listener.close()
  for (const s of sockets) s.destroy()
}
process.once('SIGTERM', stop)
process.once('SIGINT', stop)
